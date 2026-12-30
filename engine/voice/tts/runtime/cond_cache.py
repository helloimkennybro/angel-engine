"""Memoize Irodori-TTS condition encoders by input content.

Each synthesis calls model.encode_conditions twice (duration prediction, then sampling), and every call
re-encodes the caption, the text and the reference. Captions and references repeat across utterances (one
per emotion), so caching them by content removes ~40% of a short sentence's cost (0.6 s -> ~0.4 s on MPS).
Outputs are identical: same module, same inputs, computed once.
"""
import hashlib
from collections import OrderedDict

import torch


def _key(x):
    if isinstance(x, torch.Tensor):
        head = (tuple(x.shape), str(x.dtype), str(x.device))
        if x.numel() <= 1 << 16:                     # token ids / masks: hash the content
            data = x.detach().contiguous().cpu()
            if data.dtype in (torch.bfloat16, torch.float16):
                data = data.float()
            return head + (hashlib.blake2b(data.numpy().tobytes(), digest_size=16).hexdigest(),)
        return head + (x.data_ptr(), x._version)     # big latents: same storage, unmodified
    if isinstance(x, torch.nn.Module):
        return ('module', id(x))
    if isinstance(x, (list, tuple)):
        return tuple(_key(v) for v in x)
    return ('v', repr(x))


def memoize(module, size=16):
    """Wrap module.forward with an LRU keyed by argument content. Returns the cache (for stats/clearing)."""
    cache, forward = OrderedDict(), module.forward
    stats = {'hits': 0, 'misses': 0}

    def cached(*args, **kwargs):
        k = (_key(args), _key(tuple(sorted(kwargs.items()))))
        if k in cache:
            cache.move_to_end(k)
            stats['hits'] += 1
            return cache[k]
        out = forward(*args, **kwargs)
        cache[k] = out
        stats['misses'] += 1
        if len(cache) > size:
            cache.popitem(last=False)
        return out

    module.forward = cached
    cached.cache, cached.stats = cache, stats
    return cached
