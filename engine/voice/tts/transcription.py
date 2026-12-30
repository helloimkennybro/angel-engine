"""Japanese ASR with kotoba-whisper-v2.0 (Whisper large-v3 distilled for Japanese) through transformers.

    asr = Transcriber()
    asr('clip.ogg')  -> {'text': ..., 'confidence': mean token probability 0..1, 'avg_logprob': ...}

Used for two things: transcribing the voice collection (dataset_inspector.py writes the results as
*unverified* drafts for manual correction) and checking that synthesized speech says what it should.
Whisper writes kanji; kana for lipsync / TTS still has to come from a person (or the LLM writing kana).
"""
import os

import numpy as np
import torch
from transformers import WhisperForConditionalGeneration, WhisperProcessor

from runtime import audio_io

from character_files import MODELS
ASR_DIR = os.path.join(MODELS, 'asr', 'kotoba-whisper-v2.0')


class Transcriber:
    def __init__(self, path=ASR_DIR, device='auto'):
        if device == 'auto':
            device = 'cuda' if torch.cuda.is_available() else 'mps' if torch.backends.mps.is_available() else 'cpu'
        self.device = torch.device(device)
        self.processor = WhisperProcessor.from_pretrained(path)
        dtype = torch.float16 if self.device.type in ('mps', 'cuda') else torch.float32
        # Eager attention (plain matmul + softmax): MPS's fused SDPA in fp16 is ~3x slower for the encoder's
        # 1500-frame attention. Read-back 1.14 s -> 0.55 s, identical text on all 147 Step 1 takes (Step 2).
        self.model = WhisperForConditionalGeneration.from_pretrained(
            path, torch_dtype=dtype, attn_implementation='eager').to(self.device).eval()
        self.dtype = dtype

    @torch.no_grad()
    def __call__(self, audio, sr=None):
        """audio: a path (any format ffmpeg reads) or a float32 array at `sr`. Clips over 30 s are cut."""
        if isinstance(audio, (str, os.PathLike)):
            y = audio_io.load(audio, 16000)
        else:
            y = np.asarray(audio, np.float32)
            if sr != 16000:
                idx = np.arange(0, len(y), sr / 16000)
                y = np.interp(idx, np.arange(len(y)), y).astype(np.float32)
        feats = self.processor(y[:16000 * 30], sampling_rate=16000, return_tensors='pt').input_features
        out = self.model.generate(feats.to(self.device, self.dtype), language='ja', task='transcribe',
                                  return_dict_in_generate=True, output_scores=True, max_new_tokens=220)
        scores = self.model.compute_transition_scores(out.sequences, out.scores, normalize_logits=True)
        lp = scores[0].float().cpu().numpy()
        lp = lp[np.isfinite(lp)]
        text = self.processor.batch_decode(out.sequences, skip_special_tokens=True)[0].strip()
        avg = float(lp.mean()) if len(lp) else float('nan')
        return {'text': text, 'avg_logprob': avg, 'confidence': float(np.exp(avg)) if len(lp) else 0.0,
                'seconds': len(y) / 16000, 'truncated': len(y) > 16000 * 30}
