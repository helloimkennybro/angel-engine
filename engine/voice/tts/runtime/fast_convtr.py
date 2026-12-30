"""ConvTranspose1d as a polyphase Conv1d: identical output, faster on Apple MPS.

For kernel k = r * stride, output sample t*stride + p only sees taps p, p+stride, ... of the kernel, so the
transposed conv is one ordinary conv with stride * C_out output channels (one group per phase) followed by
interleaving. MPS runs ConvTranspose1d far slower than Conv1d (the DACVAE decoder spent >50% of its time
there).
"""
import torch
import torch.nn.functional as F
from torch import nn


class PolyphaseConvTranspose1d(nn.Module):
    def __init__(self, convtr: nn.ConvTranspose1d):
        super().__init__()
        s, k = convtr.stride[0], convtr.kernel_size[0]
        if (k % s or convtr.groups != 1 or convtr.dilation[0] != 1 or convtr.output_padding[0]
                or convtr.padding_mode != 'zeros'):
            raise ValueError(f'unsupported ConvTranspose1d for polyphase form: {convtr}')
        w = convtr.weight.detach()                                   # (C_in, C_out, k)
        c_in, c_out, _ = w.shape
        r = k // s
        # phase p, tap j  <-  w[:, :, j*s + p]; conv1d correlates, so taps are reversed
        w = w.view(c_in, c_out, r, s).permute(3, 1, 0, 2).flip(-1)      # (s, C_out, C_in, r)
        self.register_buffer('weight', w.reshape(s * c_out, c_in, r).contiguous())
        bias = convtr.bias.detach() if convtr.bias is not None else None
        self.register_buffer('bias', bias.repeat(s) if bias is not None else None)   # phase-major order
        self.s, self.r, self.c_out, self.pad = s, r, c_out, convtr.padding[0]

    def forward(self, x):
        y = F.conv1d(x, self.weight, self.bias, padding=self.r - 1)  # (B, s*C_out, L + r - 1)
        b, _, n = y.shape
        y = y.view(b, self.s, self.c_out, n).permute(0, 2, 3, 1).reshape(b, self.c_out, n * self.s)
        return y[..., self.pad:y.shape[-1] - self.pad] if self.pad else y


def convert(module):
    """Replace every eligible ConvTranspose1d inside module (weight norm must already be folded). Returns count."""
    n = 0
    for name, child in module.named_children():
        if isinstance(child, nn.ConvTranspose1d):
            setattr(module, name, PolyphaseConvTranspose1d(child).to(child.weight.device, child.weight.dtype))
            n += 1
        else:
            n += convert(child)
    return n


def fold_weight_norm(module):
    """Remove (old-style) weight_norm hooks so weights are plain tensors. Returns count."""
    n = 0
    for m in module.modules():
        if 'weight_g' in m._parameters:
            torch.nn.utils.remove_weight_norm(m)
            n += 1
    return n
