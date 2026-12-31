"""Audio in/out without librosa/torchaudio: ffmpeg decode (the binary bundled with imageio-ffmpeg),
silence trim, BS.1770 loudness, resampling, and 16-bit WAV writing."""
import subprocess
import wave

import numpy as np

SR = 48000                          # the DACVAE codec rate (Irodori-TTS input and output)


def ffmpeg_exe():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def load(path, sr=SR):
    """Any format ffmpeg reads -> mono float32 at `sr`. Raises with ffmpeg's message on failure."""
    p = subprocess.run([ffmpeg_exe(), '-nostdin', '-v', 'error', '-i', str(path), '-f', 'f32le', '-ac', '1', '-ar', str(sr), '-'],
                       capture_output=True, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        raise RuntimeError(f'ffmpeg could not decode {path}: {p.stderr.decode(errors="replace").strip()}')
    return np.frombuffer(p.stdout, dtype=np.float32).copy()


def trim(y, top_db=30, frame=2048, hop=512):
    """Cut leading/trailing parts quieter than top_db below the loudest frame (like librosa.effects.trim)."""
    if len(y) < frame:
        return y
    n = 1 + (len(y) - frame) // hop
    idx = np.arange(frame)[None] + hop * np.arange(n)[:, None]
    rms = np.sqrt((y[idx] ** 2).mean(axis=1))
    db = 20 * np.log10(np.maximum(rms, 1e-10) / max(rms.max(), 1e-10))
    loud = np.nonzero(db > -top_db)[0]
    if not len(loud):
        return y[:0]
    return y[loud[0] * hop: min(len(y), loud[-1] * hop + frame)]


def loudness(y, sr):
    """Integrated loudness (ITU-R BS.1770-4, LUFS): K-weighting, 400 ms blocks, -70 / -10 LU gating.
    The measure audiotools' AudioSignal.loudness() implements (it uses the same filter design as pyloudnorm)."""
    from scipy.signal import lfilter

    def biquad(kind, g, q, fc):
        a_ = 10 ** (g / 40)
        w0 = 2 * np.pi * fc / sr
        al, c = np.sin(w0) / (2 * q), np.cos(w0)
        if kind == 'shelf':
            sa = 2 * np.sqrt(a_) * al
            b = [a_ * ((a_ + 1) + (a_ - 1) * c + sa), -2 * a_ * ((a_ - 1) + (a_ + 1) * c), a_ * ((a_ + 1) + (a_ - 1) * c - sa)]
            a = [(a_ + 1) - (a_ - 1) * c + sa, 2 * ((a_ - 1) - (a_ + 1) * c), (a_ + 1) - (a_ - 1) * c - sa]
        else:
            b = [(1 + c) / 2, -(1 + c), (1 + c) / 2]
            a = [1 + al, -2 * c, 1 - al]
        return np.array(b) / a[0], np.array(a) / a[0]

    x = np.asarray(y, np.float64)
    for f in (biquad('shelf', 4.0, 1 / np.sqrt(2), 1500.0), biquad('pass', 0.0, 0.5, 38.0)):
        x = lfilter(f[0], f[1], x)
    block, step = int(0.4 * sr), int(0.1 * sr)
    if len(x) < block:
        return -70.0 if not np.any(x) else float(-0.691 + 10 * np.log10(np.mean(x ** 2) + 1e-20))
    z = np.array([np.mean(x[i:i + block] ** 2) for i in range(0, len(x) - block + 1, step)])
    lk = -0.691 + 10 * np.log10(z + 1e-20)
    z = z[lk > -70]
    if not len(z):
        return -70.0
    rel = -0.691 + 10 * np.log10(z.mean()) - 10
    z2 = z[-0.691 + 10 * np.log10(z) > rel]
    return float(-0.691 + 10 * np.log10((z2 if len(z2) else z).mean()))


def normalize(y, sr, target_db):
    """Scale to target_db LUFS, then down to a peak of 1.0 if needed (audiotools normalize + ensure_max_of_audio)."""
    y = y * 10 ** ((target_db - loudness(y, sr)) / 20)
    peak = np.abs(y).max() if len(y) else 0.0
    return (y / peak if peak > 1.0 else y).astype(np.float32)


def resample(y, sr_in, sr_out):
    from math import gcd
    from scipy.signal import resample_poly
    if sr_in == sr_out:
        return y
    g = gcd(int(sr_in), int(sr_out))
    return resample_poly(y, int(sr_out) // g, int(sr_in) // g, axis=-1).astype(np.float32)


def write_wav(path, y, sr=SR):
    """16-bit mono PCM, the format lipsync.envelope() reads."""
    pcm = (np.clip(y, -1.0, 1.0) * 32767).astype('<i2')
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
