"""speech.cpp voice files for Irodori-TTS: each of her clips encoded once, joined per emotion without encoding again.

A voice file (`speech voice MODEL a.wav b.wav ... OUT.gguf`) is a small GGUF: the codec latent of every recording,
each encoded on its own and joined in order along time (one tensor `latent`, 32 x frames, f32), plus the seconds and
sample rate of each recording. speech.cpp's command line will not join voice files for Irodori, so this does it:
join() of the one-clip files gives the same bytes as speech.cpp making the file from those clips at once
(tools/check_speech_voice.py checks it), and a set of her clips costs a file write instead of seconds of encoding.
"""
import struct

import numpy as np

_FMT = {0: '<B', 1: '<b', 2: '<H', 3: '<h', 4: '<I', 5: '<i', 6: '<f', 7: '<?', 10: '<Q', 11: '<q', 12: '<d'}
_ALIGN = 32
_STR, _ARR, _F32, _BOOL, _U32 = 8, 9, 6, 7, 4


def _rstr(b, o):
    n, = struct.unpack_from('<Q', b, o)
    return b[o + 8:o + 8 + n].decode('utf-8'), o + 8 + n


def _rval(b, t, o):
    if t == _STR:
        return _rstr(b, o)
    if t == _ARR:
        et, n = struct.unpack_from('<IQ', b, o)
        o += 12
        out = []
        for _ in range(n):
            v, o = _rval(b, et, o)
            out.append(v)
        return (et, out), o
    f = _FMT[t]
    return struct.unpack_from(f, b, o)[0], o + struct.calcsize(f)


def read(path):
    """-> (kv: list of (key, type, value), latent float32 array (frames, 32))."""
    b = open(path, 'rb').read()
    if b[:4] != b'GGUF':
        raise ValueError(f'{path}: not a GGUF file')
    version, n_tensors, n_kv = struct.unpack_from('<IQQ', b, 4)
    if version != 3 or n_tensors != 1:
        raise ValueError(f'{path}: unexpected voice file (GGUF v{version}, {n_tensors} tensors)')
    o, kv = 24, []
    for _ in range(n_kv):
        k, o = _rstr(b, o)
        t, = struct.unpack_from('<I', b, o)
        v, o = _rval(b, t, o + 4)
        kv.append((k, t, v))
    name, o = _rstr(b, o)
    nd, = struct.unpack_from('<I', b, o)
    dims = struct.unpack_from('<%dQ' % nd, b, o + 4)
    o += 4 + 8 * nd
    ttype, toff = struct.unpack_from('<IQ', b, o)
    o += 12
    if name != 'latent' or ttype != 0 or nd != 2:
        raise ValueError(f'{path}: unexpected tensor {name} {dims} type {ttype}')
    start = (o + _ALIGN - 1) // _ALIGN * _ALIGN + toff
    lat = np.frombuffer(b, '<f4', count=dims[0] * dims[1], offset=start).reshape(dims[1], dims[0])
    return kv, lat.copy()


def _wstr(s):
    s = s.encode('utf-8')
    return struct.pack('<Q', len(s)) + s


def _wval(t, v):
    if t == _STR:
        return _wstr(v)
    if t == _ARR:
        et, items = v
        return struct.pack('<IQ', et, len(items)) + b''.join(_wval(et, x) for x in items)
    return struct.pack(_FMT[t], v)


def write(path, kv, latent):
    latent = np.ascontiguousarray(latent, dtype='<f4')
    frames, dim = latent.shape
    head = b'GGUF' + struct.pack('<IQQ', 3, 1, len(kv))
    for k, t, v in kv:
        head += _wstr(k) + struct.pack('<I', t) + _wval(t, v)
    head += _wstr('latent') + struct.pack('<I', 2) + struct.pack('<2Q', dim, frames) + struct.pack('<IQ', 0, 0)
    pad = (-len(head)) % _ALIGN
    with open(path, 'wb') as f:
        f.write(head + b'\0' * pad + latent.tobytes())


_JOINED = ('irodori-tts-voice.references.seconds', 'irodori-tts-voice.references.sample_rates')
_SAME = ('general.architecture', 'irodori-tts-voice.codec_sha256', 'irodori-tts-voice.normalized',
         'irodori-tts-voice.lufs', 'irodori-tts-voice.device_kind')


def join(paths, out):
    """One-clip (or any) voice files -> one voice file of all their recordings in order."""
    parts = [read(p) for p in paths]
    kv0 = parts[0][0]
    vals = [{k: v for k, _, v in kv} for kv, _ in parts]
    for key in _SAME:
        if len({repr(v.get(key)) for v in vals}) != 1:
            raise ValueError(f'voice files differ in {key}: cannot join them')
    kv = []
    for k, t, v in kv0:
        if k in _JOINED:
            et = v[0]
            v = (et, [x for d in vals for x in d[k][1]])
        kv.append((k, t, v))
    write(out, kv, np.concatenate([lat for _, lat in parts], axis=0))
