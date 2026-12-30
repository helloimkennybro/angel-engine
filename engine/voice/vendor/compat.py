"""Stand-ins for the packages the vendored Irodori-TTS / DACVAE code imports but this project doesn't have
(torchaudio, audiotools, einops). Only the calls those files make are provided; anything else raises."""
import os
import sys
import types

import numpy as np
import torch
from torch import nn

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from runtime import audio_io  # noqa: E402


# ---- torchaudio: load / save / functional.resample
def _load(path):
    y = audio_io.load(path, audio_io.SR)
    return torch.from_numpy(y)[None], audio_io.SR


def _save(path, audio, sample_rate):
    audio_io.write_wav(path, audio.detach().float().cpu().numpy().reshape(-1), sample_rate)


def _resample(waveform, orig_freq, new_freq):
    y = audio_io.resample(waveform.detach().float().cpu().numpy(), orig_freq, new_freq)
    return torch.from_numpy(np.ascontiguousarray(y)).to(waveform.device, waveform.dtype)


torchaudio = types.SimpleNamespace(load=_load, save=_save, functional=types.SimpleNamespace(resample=_resample))


# ---- audiotools
def normalize_loudness(wav, sample_rate, target_db):
    """AudioSignal(wav).normalize(target_db).ensure_max_of_audio() for a mono (T,) tensor."""
    y = audio_io.normalize(wav.detach().float().cpu().numpy(), sample_rate, target_db)
    return torch.from_numpy(y).to(wav.device)


class BaseModel(nn.Module):
    """audiotools.ml.BaseModel.load for checkpoints saved as {'state_dict', 'metadata': {'kwargs'}}."""

    @classmethod
    def load(cls, path, strict=True, dtype=None, device=None):
        """mmap: the 430 MB checkpoint is paged in per tensor, not read into one anonymous dict. The model is
        built on the meta device (no random init that the checkpoint overwrites) and the tensors are assigned,
        cast to `dtype` on the CPU first when one is given: the same IEEE fp32 -> fp16 rounding as on the device,
        but only half the bytes are copied to it and the peak GPU footprint has no fp32 copy."""
        try:
            ckpt = torch.load(path, map_location='cpu', weights_only=True, mmap=True)
        except (RuntimeError, TypeError, ValueError):        # not a zip checkpoint: the plain read still works
            ckpt = torch.load(path, map_location='cpu', weights_only=True)
        state = ckpt['state_dict']
        if dtype is not None:
            state = {k: (v.to(dtype) if v.is_floating_point() else v) for k, v in state.items()}
        with torch.device('meta'):
            model = cls(**ckpt['metadata']['kwargs'])
        model.load_state_dict(state, strict=strict, assign=True)
        if device is not None:
            model = model.to(device)
        return model


class AudioSignal:                       # referenced only in type hints of code paths we never call
    def __init__(self, *a, **k):
        raise NotImplementedError('audiotools.AudioSignal is not available in this runtime')


# ---- einops.rearrange: the two patterns dacvae/nn/quantize.py uses
def rearrange(x, pattern, **sizes):
    if pattern == 'b d t -> (b t) d':
        return x.permute(0, 2, 1).reshape(-1, x.shape[1])
    if pattern == '(b t) -> b t':
        return x.reshape(sizes['b'], -1)
    raise NotImplementedError(f'rearrange pattern {pattern!r}')
