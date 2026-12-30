"""Lossless in-memory repacking of PrismML 1-bit affine MLX safetensors."""

import json
import os
import time
import hashlib


def source_hash(source_dir):
    path = os.path.join(source_dir, 'model.safetensors')
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def source_fingerprint(source_dir):
    path = os.path.join(source_dir, 'model.safetensors')
    stat = os.stat(path)
    digest = hashlib.sha256()
    digest.update(str(stat.st_size).encode('ascii'))       # no mtime: copying or re-downloading the file must not force a repack
    with open(path, 'rb') as f:
        digest.update(f.read(1024 * 1024))
        f.seek(max(0, stat.st_size - 1024 * 1024))
        digest.update(f.read(1024 * 1024))
    return digest.hexdigest()


def repack_cache(source_dir, cache_dir, group_size=128, progress=None, fingerprint=None):
    version = 'angel-lowbit-affine-v2'
    fingerprint = fingerprint or source_fingerprint(source_dir)
    marker = os.path.join(cache_dir, 'repack.json')

    def usable(candidate, marker_path):
        try:
            with open(marker_path, encoding='utf-8') as f:
                state = json.load(f)
        except (OSError, ValueError):
            return None
        if not (state.get('format') == 'mlx-affine-2bit'
                and state.get('group_size') == group_size
                and state.get('repack_version') == version):
            return None
        if state.get('source_fingerprint') == fingerprint:
            return marker_path, state
        old_sha = state.get('source_sha256', '')
        repo = os.path.basename(os.path.normpath(source_dir))
        # Legacy marker only stored the full sha256; adopt its already-repacked directory by fingerprint.
        if (not state.get('source_fingerprint') and old_sha
                and os.path.basename(os.path.normpath(candidate)) == f'{repo}-{old_sha[:12]}-v2'):
            state['source_fingerprint'] = fingerprint
            try:
                with open(marker_path, 'w', encoding='utf-8') as f:
                    json.dump(state, f, ensure_ascii=False, indent=2)
            except OSError:
                pass
            return marker_path, state
        return None

    found = usable(cache_dir, marker)
    if found:
        return found
    parent = os.path.dirname(os.path.normpath(cache_dir))
    repo = os.path.basename(os.path.normpath(source_dir))
    if os.path.isdir(parent):
        for name in sorted(os.listdir(parent)):
            if not (name.startswith(repo + '-') and name.endswith('-v2')):
                continue
            candidate = os.path.join(parent, name)
            if os.path.normpath(candidate) == os.path.normpath(cache_dir):
                continue
            found = usable(candidate, os.path.join(candidate, 'repack.json'))
            if found:
                return found

    os.makedirs(cache_dir, exist_ok=True)
    import torch
    from safetensors import safe_open
    from safetensors.torch import save_file

    source = os.path.join(source_dir, 'model.safetensors')
    if not os.path.isfile(source):
        raise RuntimeError('Bonsai model.safetensors is missing.')

    weight_map = {}
    shard_size = 48
    shard_names = []
    shard = {}
    checked = []
    started = time.monotonic()

    def flush():
        if not shard:
            return
        index = len(shard_names)
        name = f'model-{index + 1:05d}-of-repack.safetensors'
        path = os.path.join(cache_dir, name)
        save_file(shard, path)
        shard_names.append(name)
        for key in shard:
            weight_map[key] = name
        shard.clear()

    with safe_open(source, framework='pt', device='cpu') as reader:
        keys = reader.keys()
        total = sum(1 for key in keys if key.endswith('.weight'))
        done = 0
        for key in keys:
            tensor = reader.get_tensor(key)
            if key.endswith('.weight') and tensor.dtype == torch.uint32:
                scale_key = key[:-len('weight')] + 'scales'
                bias_key = key[:-len('weight')] + 'biases'
                if scale_key not in keys or bias_key not in keys:
                    shard[key] = tensor
                else:
                    scales = reader.get_tensor(scale_key)
                    biases = reader.get_tensor(bias_key)
                    repacked, rep_scales, rep_biases = _repack_affine_1bit(
                        tensor, scales, biases, group_size)
                    shard[key] = repacked
                    shard[scale_key] = rep_scales
                    shard[bias_key] = rep_biases
                    if len(checked) < 3:
                        diff = _lossless_diff(tensor, scales, biases, repacked,
                                              rep_scales, rep_biases, group_size)
                        checked.append((key, diff))
            else:
                shard[key] = tensor
            if key.endswith('.weight'):
                done += 1
                if progress:
                    progress(done, total)
            if len(shard) >= shard_size:
                flush()
    flush()

    index = {'metadata': {'total_size': sum(os.path.getsize(os.path.join(cache_dir, n))
                                           for n in shard_names)},
             'weight_map': weight_map}
    with open(os.path.join(cache_dir, 'model.safetensors.index.json'), 'w', encoding='utf-8') as f:
        json.dump(index, f, ensure_ascii=False)

    max_diff = max((diff for _key, diff in checked), default=None)
    state = {
        'format': 'mlx-affine-2bit',
        'repack_version': version,
        'source_fingerprint': fingerprint,
        'group_size': group_size,
        'source_bits': 1,
        'target_bits': 2,
        'lossless_samples': checked,
        'max_abs_diff': max_diff,
        'load_seconds': round(time.monotonic() - started, 3),
    }
    with open(marker, 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    return marker, state


def _repack_affine_1bit(packed, scales, biases, group_size):
    import torch
    out_dims, packed_cols = packed.shape
    in_dims = packed_cols * 32
    if in_dims % group_size:
        raise RuntimeError('Bonsai packed width is not divisible by its quantization group size.')
    if scales.shape != (out_dims, in_dims // group_size):
        raise RuntimeError(
            f'Unexpected Bonsai scale shape {tuple(scales.shape)} for weight shape {tuple(packed.shape)}.')
    if biases.shape != scales.shape:
        raise RuntimeError(
            f'Unexpected Bonsai bias shape {tuple(biases.shape)} for scale shape {tuple(scales.shape)}.')

    shifts = torch.arange(32, dtype=torch.int64)
    groups = in_dims // group_size
    codes = ((packed.unsqueeze(-1).to(torch.int64) >> shifts) & 1).to(torch.uint8)
    codes = codes.reshape(out_dims, groups, group_size)
    packed2 = torch.zeros((out_dims, in_dims // 16), dtype=torch.uint32)
    code_groups = codes.reshape(out_dims, -1, 16)
    offsets = torch.arange(16, dtype=torch.int64) * 2
    packed2[:] = (code_groups.to(torch.int64) << offsets).sum(dim=-1).to(torch.uint32)
    return packed2, scales.contiguous(), biases.contiguous()


def _lossless_diff(packed1, scales1, biases1, packed2, scales2, biases2, group_size):
    import torch
    out_dims, packed_cols = packed1.shape
    in_dims = packed_cols * 32
    shifts = torch.arange(32, dtype=torch.int64)
    c1 = ((packed1.unsqueeze(-1).to(torch.int64) >> shifts) & 1).reshape(out_dims, -1)

    c2 = torch.zeros((out_dims, in_dims), dtype=torch.uint32)
    word_count = in_dims // 16
    offsets = torch.arange(16, dtype=torch.int64) * 2
    for word in range(word_count):
        word_value = packed2[:, word]
        c2[:, word * 16:(word + 1) * 16] = (
            (word_value.unsqueeze(-1).to(torch.int64) >> offsets) & 3).to(torch.uint32)
    if not torch.equal(c1.to(torch.int64), c2.to(torch.int64)):
        raise RuntimeError('Repacked 2-bit codes differ from the original 1-bit codes.')

    groups = in_dims // group_size
    c1 = c1.reshape(out_dims, groups, group_size)
    original = torch.empty_like(c1, dtype=torch.float32)
    repacked = torch.empty_like(original)
    for group in range(groups):
        original[:, group, :] = (
            scales1[:, group].float().unsqueeze(-1) * c1[:, group, :].float()
            + biases1[:, group].float().unsqueeze(-1))
        repacked[:, group, :] = (
            scales2[:, group].float().unsqueeze(-1) * c2[:, group * group_size:
                                                       (group + 1) * group_size].float()
            + biases2[:, group].float().unsqueeze(-1))
    return float((original - repacked).abs().max().item())
