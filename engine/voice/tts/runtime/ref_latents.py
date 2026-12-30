"""Pre-encoded reference clips: the voice reference is cloned once, offline, not on every process start.

Irodori turns each reference clip into a DACVAE latent (load the .ogg, resample, loudness-normalise, codec encode)
and concatenates the pieces in order. The runtime keeps that in memory, but a fresh process re-encodes ~30 s of
audio the first time each emotion is used (+0.6-0.9 s on that sentence). Here every clip is encoded once with
exactly the runtime's own call and settings and stored in models/ref_latents.safetensors; at startup the runtime's
per-clip encoder is replaced by a table lookup. Same codec, same inputs, same order -> the same latent.

Safety: each entry carries the clip's sha256, and the file records the device type and precision it was encoded
with. A changed clip, a clip not in the file, other loudness settings, a single-clip reference (the runtime trims
those differently) or a different device/precision falls back to the runtime's own encoding, with a log line -
never a silently different voice.
Build: python3 engine/voice/tts/runtime/ref_latents.py   (rebuild whenever a recording in the character's voices/ changes)"""
import hashlib, logging, os, sys

import torch
from safetensors.torch import load_file, save_file

log = logging.getLogger(__name__)
ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))          # engine/voice/tts
sys.path.insert(0, ENGINE)
from character_files import voice_file  # noqa: E402
PATH = voice_file('latents')                                                    # the character's
CLIPS = voice_file('recordings')


def _sha(path):
    return hashlib.sha256(open(path, 'rb').read()).hexdigest()


def _settings():
    from irodori_tts.inference_runtime import SamplingRequest
    req = SamplingRequest(text='-')
    return req.ref_normalize_db, bool(req.ref_ensure_max)


def _precision(rt):
    return str(next(rt.codec.model.parameters()).dtype)


def encode_clip(rt, path, normalize_db, ensure_max):
    """Exactly InferenceRuntime._encode_reference_wavs' per-clip step."""
    from irodori_tts.inference_runtime import _load_audio
    wav, sr = _load_audio(path)
    return rt.codec.encode_waveform(wav.unsqueeze(0), sample_rate=int(sr), normalize_db=normalize_db,
                                    ensure_max=ensure_max).cpu()


def build(rt, clips=CLIPS, out=PATH):
    norm, ensure = _settings()
    tensors, meta = {}, {'normalize_db': repr(norm), 'ensure_max': repr(ensure),
                         'device': rt.codec.device.type if hasattr(rt.codec, 'device') else str(next(rt.codec.model.parameters()).device.type),
                         'precision': _precision(rt)}
    for f in sorted(os.listdir(clips)):
        if not f.endswith('.ogg'):
            continue
        p = os.path.join(clips, f)
        with torch.no_grad():
            tensors[f] = encode_clip(rt, p, norm, ensure)[0].contiguous()
        meta['sha256:' + f] = _sha(p)
    tmp = out + '.tmp'
    save_file(tensors, tmp, metadata=meta)
    os.replace(tmp, out)
    return len(tensors)


def install(rt, path=PATH, clips=CLIPS):
    """Swap the runtime's reference encoder for the table. Returns the number of usable clips (0 = not installed)."""
    from safetensors import safe_open
    if not os.path.exists(path):
        log.warning('no %s: references are encoded at first use (run runtime/ref_latents.py)', path)
        return 0
    with safe_open(path, 'pt') as f:
        meta = f.metadata()
    dev = str(next(rt.codec.model.parameters()).device.type)
    if meta.get('device') != dev or meta.get('precision') != _precision(rt):
        log.warning('%s was encoded on %s/%s, this runtime is %s/%s: not used', path, meta.get('device'),
                    meta.get('precision'), dev, _precision(rt))
        return 0
    norm, ensure = _settings()
    table = {}
    for name, t in load_file(path).items():
        p = os.path.realpath(os.path.join(clips, name))
        if not os.path.exists(p) or _sha(p) != meta.get('sha256:' + name):
            log.warning('reference %s changed since %s was built: encoded at first use instead', name, path)
            continue
        table[p] = t.unsqueeze(0)
    original = rt._encode_reference_wavs

    def lookup(*, req, wav_paths, max_ref_seconds, max_ref_latent_steps):
        keys = [os.path.realpath(p) for p in wav_paths]
        if (len(wav_paths) == 1 or req.ref_normalize_db != norm or bool(req.ref_ensure_max) != ensure
                or any(k not in table for k in keys)):
            return original(req=req, wav_paths=wav_paths, max_ref_seconds=max_ref_seconds,
                            max_ref_latent_steps=max_ref_latent_steps)
        pieces = []
        for k in keys:
            pieces.append(table[k])
            if max_ref_latent_steps is not None and sum(int(x.shape[1]) for x in pieces) >= max_ref_latent_steps:
                break
        messages = ['info: reference loudness normalize enabled per clip (target_db=%.2f, includes peak safety '
                    'scaling).' % float(norm)] if norm is not None else []
        messages.append('info: encoded and concatenated %d/%d reference waveforms in input order (%d latent steps '
                        'before max-length trimming); pre-encoded.' % (len(pieces), len(wav_paths),
                                                                       sum(int(x.shape[1]) for x in pieces)))
        return torch.cat(pieces, dim=1), messages

    rt._encode_reference_wavs = lookup
    lookup.original = original
    return len(table)


if __name__ == '__main__':
    import sys
    sys.path.insert(0, ENGINE)
    from tts_engine import TTSEngine
    eng = TTSEngine()
    n = build(eng.rt)
    print('encoded %d clips -> %s (%.1f KB)' % (n, PATH, os.path.getsize(PATH) / 1024))
