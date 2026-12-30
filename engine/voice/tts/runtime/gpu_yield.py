"""Let the window have the GPU between slices of the voice's work (Apple MPS).

PyTorch batches many ops into one command buffer and only commits it at a sync, so one DiT step or one decoder pass is
a single GPU job of 100-300 ms. The window shares that GPU: while such a job runs, its frame waits, and the animation
visibly hitches (frames of 100-250 ms measured while she is being synthesized, vs ~20 ms while she only plays). The voice
is far faster than speech (about 0.25 s of work per second of speech), so after every transformer block / decoder block
it commits what it has and sleeps a moment: the jobs the window sees are ~10 ms slices. Same ops, same order, same
numbers; only when the GPU is handed over changes.
On by default (3 ms); ANGEL_VOICE_YIELD_MS=0 turns it off. Measured in the real app (lecture-length reply, 8 chunks):
frames over 100 ms while she is synthesized 25 -> 2, p95 frame 139 ms -> 34 ms (playing only: 31 ms); synthesis 11.9 s -> 14.4 s
for 48 s of speech (she still renders four times faster than she speaks)."""
import time

import torch
from torch import nn


def install(rt, pause_s):
    def hook(_module, _inputs, _output):
        torch.mps.synchronize()
        if pause_s > 0:
            time.sleep(pause_s)
    n = 0
    for module in rt.model.modules():
        if isinstance(module, nn.ModuleList) and len(module) and type(module[0]).__name__.endswith('Block'):
            for block in module:
                block.register_forward_hook(hook)
                n += 1
    for module in rt.codec.model.decoder.modules():       # the decoder's last blocks run at 48 kHz: the biggest jobs
        if type(module).__name__ in ('DecoderBlock', 'ResidualUnit', 'PolyphaseConvTranspose1d'):
            module.register_forward_hook(hook)
            n += 1
    return n
