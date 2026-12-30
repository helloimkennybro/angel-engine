"""Lab: how much does Irodori's output change when its latent self-attention is made block-causal (training-free)?

Runs ONLY on the copy in lab_stream/model (the app's model is never touched). Same text + seed => same frame count, so each
masked variant is compared to the unmasked baseline frame by frame (log-mel L1, dB). Run via run1.sh. Audio goes to
audio_samples/stream_lab/ for listening.
    python3 engine/voice/lab_stream/mask_probe.py
"""
import os, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(GAME, 'engine', 'voice')); sys.path.insert(0, os.path.join(GAME, 'engine', 'voice', 'tts'))
sys.path.insert(0, os.path.join(GAME, 'engine', 'voice', 'vendor'))
os.chdir(GAME); os.environ.setdefault('CHARACTER', 'yuuka')
import numpy as np, torch, torch.nn.functional as F
from irodori_tts import model as M
from irodori_tts.attention import masked_sdpa

CFG = {'block': 0, 'ahead': 0, 'local': 0, 'seen': {}}      # block=0: off (the original attention)
_orig_forward = M.JointAttention.forward


def _self_allowed(S, device):
    """(S, S) bool: which latent frames a frame may look at."""
    i = torch.arange(S, device=device)
    if CFG['local']:
        return (i[:, None] - i[None, :]).abs() <= CFG['local']
    b = i // CFG['block']
    return b[None, :] <= b[:, None] + CFG['ahead']


def patched(self, x, text_context, text_mask, speaker_context, speaker_mask, caption_context, caption_mask, freqs_cis,
            self_mask=None, context_kv=None, context_plan=None):
    if not (CFG['block'] or CFG['local']):
        return _orig_forward(self, x, text_context, text_mask, speaker_context, speaker_mask, caption_context, caption_mask,
                             freqs_cis, self_mask, context_kv, context_plan)
    bsz, S, _ = x.shape
    q = self.wq(x).reshape(bsz, S, self.heads, self.head_dim)
    ks = self.wk(x).reshape(bsz, S, self.heads, self.head_dim)
    vs = self.wv(x).reshape(bsz, S, self.heads, self.head_dim)
    proj = context_kv if context_kv is not None else self.project_context_kv(text_context, speaker_context, caption_context)
    k_text, v_text = proj[0], proj[1]
    o = 2
    segs_k, segs_v = [ks, k_text], [vs, v_text]
    if self.has_speaker_condition:
        segs_k.append(proj[o]); segs_v.append(proj[o + 1]); o += 2
    if self.has_caption_condition:
        segs_k.append(proj[o]); segs_v.append(proj[o + 1])
    q = self.q_norm(q); ks = self.k_norm(ks)
    q = self._apply_rotary_half(q, freqs_cis[:S]); ks = self._apply_rotary_half(ks, freqs_cis[:S])
    segs_k[0] = ks
    k, v = torch.cat(segs_k, dim=1), torch.cat(segs_v, dim=1)
    masks = self.build_context_masks(batch=bsz, query_len=S, device=x.device, self_mask=self_mask, text_len=k_text.shape[1],
                                     text_mask=text_mask,
                                     speaker_len=segs_k[2].shape[1] if self.has_speaker_condition else None,
                                     speaker_mask=speaker_mask if self.has_speaker_condition else None,
                                     caption_len=segs_k[-1].shape[1] if self.has_caption_condition else None,
                                     caption_mask=caption_mask if self.has_caption_condition else None)
    key_mask = torch.cat(masks, dim=1)                                  # (B, K) padding
    allow = key_mask[:, None, None, :].expand(bsz, 1, S, key_mask.shape[1]).clone()
    allow[:, 0, :, :S] &= _self_allowed(S, x.device)[None]
    y = masked_sdpa(q, k, v, allow).reshape(bsz, S, self.dim)
    g = torch.sigmoid(self.gate(x))
    y = y * g
    cap = CFG.get('capture')
    if cap is not None:                                             # the same q/k/v with the self mask off: the target
        yf = masked_sdpa(q, k, v, key_mask[:, None, None, :]).reshape(bsz, S, self.dim) * g
        cap.setdefault(id(self), []).append((y.detach().float().reshape(-1, self.dim).cpu(),
                                             yf.detach().float().reshape(-1, self.dim).cpu()))
    return self.wo(y)


M.JointAttention.forward = patched

from tts_engine import TTSEngine
from emotion import EmotionVoice
LAB_MODEL = os.path.join(GAME, 'engine', 'voice', 'lab_stream', 'model', 'model.safetensors')
OUT = os.path.join(GAME, 'audio_samples', 'stream_lab'); os.makedirs(OUT, exist_ok=True)


def logmel(a, sr, n_mels=80):
    x = torch.from_numpy(np.asarray(a, dtype=np.float32))
    n_fft, hop = 1024, 256
    spec = torch.stft(x, n_fft, hop, window=torch.hann_window(n_fft), return_complex=True).abs() ** 2
    f = torch.linspace(0, sr / 2, spec.shape[0])
    mel_pts = torch.linspace(2595 * np.log10(1 + 50 / 700), 2595 * np.log10(1 + (sr / 2) / 700), n_mels + 2)
    hz = 700 * (10 ** (mel_pts / 2595) - 1)
    fb = torch.zeros(n_mels, spec.shape[0])
    for m in range(n_mels):
        lo, c, hi = hz[m], hz[m + 1], hz[m + 2]
        fb[m] = torch.clamp(torch.minimum((f - lo) / (c - lo), (hi - f) / (hi - c)), min=0)
    return 10 * torch.log10(fb @ spec + 1e-10)


LINES = [('先生、今日もお疲れさまです。少し休憩しませんか？', 'warm', 0.4, 1234),
         ('もう、また無駄遣いですか？ちゃんと領収書を見せてください。', 'stern', 0.5, 99)]
# (name, block, ahead, local) in latent frames
CONFIGS = [('base', 0, 0, 0), ('b16_la0', 16, 0, 0), ('b16_la1', 16, 1, 0), ('b16_la2', 16, 2, 0), ('b32_la0', 32, 0, 0),
           ('b32_la1', 32, 1, 0), ('local32', 0, 0, 32), ('local64', 0, 0, 64)]


def main():
    t0 = time.perf_counter()
    eng = TTSEngine(model=LAB_MODEL); voice = EmotionVoice(eng)
    print('lab engine loaded %.1fs  device=%s' % (time.perf_counter() - t0, eng.device), flush=True)
    from scipy.io import wavfile
    sr = 48000
    rows = {}
    for li, (text, emo, k, seed) in enumerate(LINES):
        base_mel = None
        for name, block, ahead, local in CONFIGS:
            CFG.update(block=block, ahead=ahead, local=local)
            t1 = time.perf_counter()
            r = voice.say(text, emo, k, seed=seed)
            dt = time.perf_counter() - t1
            a = np.asarray(r.audio, dtype=np.float32); sr = r.sample_rate
            wavfile.write(os.path.join(OUT, 'line%d_%s.wav' % (li + 1, name)), sr, (np.clip(a, -1, 1) * 32767).astype(np.int16))
            mel = logmel(a, sr)
            if name == 'base':
                base_mel = mel
                print('line%d: %.2f s of audio, %d mel frames' % (li + 1, len(a) / sr, mel.shape[1]), flush=True)
                continue
            n = min(mel.shape[1], base_mel.shape[1])
            d = (mel[:, :n] - base_mel[:, :n]).abs()
            loud = base_mel[:, :n].max(0).values > base_mel.max() - 40               # only frames with real sound
            rows.setdefault(name, []).append((float(d[:, loud].mean()), float(d.mean()), len(a), dt))
            print('  line%d %-8s mel L1 vs base: %.2f dB (speech frames) %.2f dB (all)   samples %d   %.1fs' %
                  (li + 1, name, rows[name][-1][0], rows[name][-1][1], len(a), dt), flush=True)
    CFG.update(block=0, ahead=0, local=0)
    print('\nsummary (mean over lines):')
    for name, v in rows.items():
        print('  %-8s speech-frame L1 %.2f dB   all-frame L1 %.2f dB' % (name, np.mean([x[0] for x in v]), np.mean([x[1] for x in v])))


if __name__ == '__main__':
    main()
