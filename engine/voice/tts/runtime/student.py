"""Student verifier encoder (Step 2): kotoba-whisper's encoder shrunk for short clips.

kotoba always encodes a padded 30 s window: 32 layers x 1500 positions, ~0.41 s on MPS. The decoder only needs
encoder states that match the full-context ones over the speech (+2 s), followed by a silent tail; with the
teacher's own speech states and a FIXED tail it reproduced 146/147 full verdicts (Exp 1). The student computes
those speech states from the speech frames alone:

  mel (128, 2N) -> teacher conv1/conv2 -> + teacher positions[:N] -> K teacher-initialised layers -> layer norm
  -> (N, 1280), then the fixed tail (positions N..1499) is appended and kotoba's own decoder reads it.

Trained to match the teacher's full-context states (MSE) and the decoder's token distribution (KL)
(experiments/04_fast_check_student/student/train.py). Same tokenizer, decoder and comparison as the kotoba check."""
import copy

import torch
from torch import nn


def pick_layers(n_teacher, k):
    """k evenly spaced teacher layer indices, always including the last."""
    return sorted({round(i * (n_teacher - 1) / (k - 1)) for i in range(k)})


class StudentEncoder(nn.Module):
    def __init__(self, teacher_encoder, k=8, layers=None):
        super().__init__()
        t = teacher_encoder
        self.layer_ids = layers or pick_layers(len(t.layers), k)
        self.conv1, self.conv2 = copy.deepcopy(t.conv1), copy.deepcopy(t.conv2)
        self.pos = nn.Parameter(t.embed_positions.weight.detach().clone())
        self.layers = nn.ModuleList(copy.deepcopy(t.layers[i]) for i in self.layer_ids)
        self.layer_norm = copy.deepcopy(t.layer_norm)

    def forward(self, feats):
        """feats: (B, 128, 2N) kotoba log-mel -> (B, N, 1280) encoder states for the first N positions."""
        x = nn.functional.gelu(self.conv1(feats))
        x = nn.functional.gelu(self.conv2(x)).permute(0, 2, 1)
        h = x + self.pos[:x.shape[1]]
        for layer in self.layers:
            h = layer(h, None)
        return self.layer_norm(h)
