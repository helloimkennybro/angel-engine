"""Vocoder breath restoration: the DACVAE decoder rebuilds her high-band harmonics but drops the breath (her real
clips come back with ~58% of their >4 kHz energy, and too periodic: a metallic edge). This adds the aperiodic part
back, the source-filter way, with gains measured from her real recordings (finetune/vocoder_breath.py):

    out = audio + lowpass16k( sum_b  g_b * gate(t) * env_b(t) * noise_b(t) )
      noise_b  band-limited white noise (3-16 kHz in 6 bands), seeded: the same seed gives the same take
      env_b    RMS envelope (5 ms) of the band in the audio itself: the breath follows her speech
      gate     where she speaks (10 ms level within 30 dB of the loudest): pauses stay silent
      g_b      config/vocoder_breath.json
No training, no model: numpy, ~22 ms per second of audio (80-160 ms per sentence on the Air)."""
import json
import sys
import os

import numpy as np
from scipy.signal import butter, sosfiltfilt

SR = 48000
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # engine/voice/tts
from character_files import voice_file_opt  # noqa: E402
CONFIG = voice_file_opt('breath')    # None: the character has no measured gains yet and the audio is left as the codec made it
#                        # gains measured from the character's recordings
TOP = butter(12, 16000, 'lowpass', fs=SR, output='sos')       # her recordings end at ~16.5 kHz: no breath above
ENV = int(0.005 * SR)


class Breath:
    def __init__(self, config=CONFIG):
        self.off = config is None
        if self.off:
            self.gains, self.sos = [], []
            return
        cfg = json.load(open(config, encoding='utf-8'))
        self.gains = [float(g) for g in cfg['gains']]
        self.sos = [butter(4, b, 'bandpass', fs=SR, output='sos') for b in cfg['bands']]
        if len(self.sos) != len(self.gains):
            raise ValueError(f'{config}: {len(cfg["bands"])} bands but {len(self.gains)} gains')

    @staticmethod
    def _gate(x, floor_db=-30.0):
        win = int(0.01 * SR)
        rms = np.sqrt(np.convolve(x * x, np.ones(win) / win, mode='same'))
        db = 20 * np.log10(rms + 1e-9) - 20 * np.log10(rms.max() + 1e-9)
        g = np.clip((db - floor_db) / 10.0, 0.0, 1.0)
        k = int(0.02 * SR)
        return np.convolve(g, np.ones(k) / k, mode='same')

    def __call__(self, audio, sample_rate, seed=0):
        """audio: mono float array at 48 kHz -> float32 with the breath added (other rates: returned unchanged)."""
        if self.off or sample_rate != SR or len(audio) < 4 * ENV:
            return audio
        x = np.asarray(audio, np.float64)
        rng = np.random.default_rng(seed)
        gate, add = self._gate(x), np.zeros(len(x))
        k = np.ones(ENV) / ENV
        for sos, g in zip(self.sos, self.gains):
            if g <= 0:
                continue
            xb = sosfiltfilt(sos, x)
            n = sosfiltfilt(sos, rng.standard_normal(len(x)))
            n /= np.sqrt(np.mean(n * n)) + 1e-12
            add += g * gate * np.sqrt(np.convolve(xb * xb, k, mode='same')) * n
        return np.clip(x + sosfiltfilt(TOP, add), -1.0, 1.0).astype(np.float32)
