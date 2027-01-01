"""Japanese TTS engine: Irodori-TTS v4.1-Small-MF (MIT) + Semantic-DACVAE-Japanese codec, 48 kHz.

    engine = TTSEngine()                                  # loads once (~7 s); reuse it
    r = engine.synthesize('先生、この領収書は何ですか？', refs=[clip, clip, ...], caption='怒った様子で話している。')
    r.audio (float32, 48 kHz), r.timings

Conditioning (what each input does):
  text     Japanese, kanji allowed. Emoji inside it steer delivery (😊 cheerful, 😠 angry, 🫣 shy ...;
           repeating one strengthens it; table: models/Irodori-TTS-v4.1-Small-MF/docs/EMOJI_ANNOTATIONS.md).
  refs     her voice clips. Each is encoded separately and concatenated; ~30 s total clones the voice
           far better than one clip (model card: speaker similarity 0.66 -> 0.74). Latents are cached.
  caption  free Japanese text for emotion / style. Keep it about delivery, not about the voice itself
           (the model card warns that a caption contradicting the reference destabilizes the audio).
Inference: 8 MeanFlow steps (STEPS; guidance distilled in, no CFG passes). On MPS the DiT and codec run in fp16,
the codec decoder's transposed convolutions run in polyphase form (runtime/fast_convtr.py), and the
caption / reference / text encoders are memoized (runtime/cond_cache.py).
Everything here is blocking and heavy: call it from a worker process, never the render thread.
"""
import os
import sys
import time
from dataclasses import dataclass, field

import numpy as np
import torch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # voice/
sys.path.insert(0, os.path.join(ROOT, 'vendor'))
from irodori_tts.inference_runtime import InferenceRuntime, RuntimeKey, SamplingRequest  # noqa: E402

from runtime import breath, cond_cache, fast_convtr, gpu_yield, ref_latents  # noqa: E402

from character_files import MODELS  # noqa: E402
MODEL = os.environ.get('ANGEL_VOICE_MODEL') or os.path.join(MODELS, 'Irodori-TTS-v4.1-Small-MF', 'model.safetensors')
CODEC = os.path.join(MODELS, 'Semantic-DACVAE-Japanese-32dim', 'weights.pth')
SR = 48000


def _timeline(event):
    """Launch-timeline hook (engine/app/timeline.py): silent unless ANGEL_TIMELINE=1, and harmless if the app
    package is not on the path (the tools run this module on its own)."""
    if os.environ.get('ANGEL_TIMELINE') != '1':
        return
    try:
        from engine.app import timeline
        timeline.mark(event)
    except Exception:
        pass

# MeanFlow sampling steps. 8 instead of the checkpoint's 4 (Phase 4 benchmark, 28 sentences x emotions): ASR
# read-back errors 1.7% -> 0.4%, identity proxy -0.192 -> -0.184, no artifact change, +0.1 s per sentence.
STEPS = 8


@dataclass
class Result:
    audio: np.ndarray
    sample_rate: int
    seed: int
    timings: dict = field(default_factory=dict)

    @property
    def duration(self):
        return len(self.audio) / self.sample_rate


def pick_device(name='auto'):
    if name != 'auto':
        return name
    if torch.cuda.is_available():                             # the Colab data/training runs; never on the Mac
        return 'cuda'
    return 'mps' if torch.backends.mps.is_available() else 'cpu'


class TTSEngine:
    def __init__(self, device='auto', model=MODEL, codec=CODEC):
        for p in (model, codec):
            if not os.path.exists(p):
                raise FileNotFoundError(f'missing model file {p}')
        t0 = time.perf_counter()
        self.device = pick_device(device)
        half = 'fp16' if self.device in ('mps', 'cuda') else 'fp32'     # fp16 on MPS: RTF 0.28 -> 0.17, same ASR read-back
        os.environ.setdefault('HF_HUB_OFFLINE', '1')          # everything is local; never reach the network
        self.rt = InferenceRuntime.from_key(RuntimeKey(
            checkpoint=model, model_device=self.device, model_precision=half,
            codec_repo=codec, codec_device=self.device, codec_precision=half))
        _timeline('voice: runtime loaded (%.2f s)' % (time.perf_counter() - t0))
        self.int8 = self.device == 'cpu' and os.environ.get('ANGEL_VOICE_RUNTIME', '') == 'int8'
        if self.int8:                                     # the user's "Faster (int8)" pick on a processor: her generator's Linear
            self._quantize()                              # layers in int8 (dynamic), the codec as it is; not the default sound
            _timeline('voice: int8 generator (%.2f s)' % (time.perf_counter() - t0))
        dec = self.rt.codec.model.decoder
        fast_convtr.fold_weight_norm(dec)
        fast_convtr.convert(dec)
        _timeline('voice: convtr folded (%.2f s)' % (time.perf_counter() - t0))
        m = self.rt.model                                 # captions / references repeat across sentences, and each
        cond_cache.memoize(m.caption_encoder, size=64)    # sentence encodes them twice: cache by content (same output,
        cond_cache.memoize(m.speaker_encoder, size=32)    # 0.5 s -> 0.25 s per short sentence)
        cond_cache.memoize(m.text_encoder, size=8)
        yield_ms = float(os.environ.get('ANGEL_VOICE_YIELD_MS', '3') or 0)    # 0 = off (runtime/gpu_yield.py)
        self.yield_hooks = gpu_yield.install(self.rt, yield_ms / 1000) if yield_ms > 0 and self.device == 'mps' else 0
        self.ref_clips = ref_latents.install(self.rt)        # pre-encoded references (0 = encoded at first use)
        _timeline('voice: ref latents installed (%.2f s)' % (time.perf_counter() - t0))
        self.breath = breath.Breath()                        # the vocoder's missing breath (runtime/breath.py)
        self.load_seconds = time.perf_counter() - t0

    def _quantize(self):
        """torch's dynamic int8 quantization of the nn.Linear layers in the generator's diffusion blocks (the part that runs 8
        times per sentence): weights stored in int8, activations quantized per call. The encoders stay as they are (they run
        once per sentence, and one of them reads its layer's weight directly). Processor only (fbgemm / x86 on a PC, qnnpack
        on ARM)."""
        import torch.nn as nn
        engines = torch.backends.quantized.supported_engines
        for name in ('x86', 'fbgemm', 'qnnpack'):
            if name in engines:
                torch.backends.quantized.engine = name
                break
        torch.ao.quantization.quantize_dynamic(self.rt.model.blocks, {nn.Linear}, dtype=torch.qint8, inplace=True)

    def synthesize(self, text, refs=None, caption=None, *, seed=None, num_steps=STEPS, duration_scale=1.0,
                   ref_embed=None):
        """One utterance. refs: clip paths (None = no voice cloning). ref_embed: a learned speaker embedding
        (*.speaker.safetensors, finetune/) used instead of refs. Raises on empty text or bad refs."""
        if not text or not text.strip():
            raise ValueError('nothing to say')
        if ref_embed is not None and refs:
            raise ValueError('ref_embed replaces refs; pass one of them')
        if ref_embed is not None and not os.path.exists(ref_embed):
            raise FileNotFoundError(f'missing speaker embedding {ref_embed}')
        if refs:
            missing = [r for r in refs if not os.path.exists(r)]
            if missing:
                raise FileNotFoundError(f'missing reference clips {missing}')
        t0 = time.perf_counter()
        r = self.rt.synthesize(SamplingRequest(
            text=text, caption=caption or None, ref_wavs=list(refs) if refs else None, no_ref=not refs and ref_embed is None, ref_embed=ref_embed,
            seed=seed, num_steps=STEPS if num_steps is None else num_steps, duration_scale=duration_scale))
        audio = r.audio.detach().float().reshape(-1).cpu().numpy()
        timings = {k: v for k, v in r.stage_timings}
        tb = time.perf_counter()
        audio = self.breath(audio, r.sample_rate, seed=r.used_seed)
        timings['breath'] = time.perf_counter() - tb
        timings['total'] = time.perf_counter() - t0
        timings['rtf'] = timings['total'] / max(len(audio) / r.sample_rate, 1e-6)
        if not np.isfinite(audio).all():
            raise RuntimeError('synthesis produced non-finite samples')
        return Result(audio, r.sample_rate, r.used_seed, timings)
