"""Lab: a closed-form (ridge regression, no gradients) edit of each attention output projection so a block-masked model
imitates full attention. Fit on CALIB lines, tested on held-out LINES (mask_probe.LINES). Edits live in memory and in
lab_stream/edits_<config>.pt; the app's model and the lab model file are never changed.
    python3 engine/voice/lab_stream/calibrate_edit.py b32_la0 [lambda]
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
import mask_probe as P
import numpy as np, torch
from emotion import EmotionVoice
from tts_engine import TTSEngine
from verify import Verifier, cer

CALIB = ['先生、おはようございます。今日の予定を確認しますね。', 'この書類、また間違っていますよ。ちゃんと見直してください。',
         'お昼ご飯はもう食べましたか？無理はしないでくださいね。', '予算の計算は、私に任せてください。',
         'ふふ、そんなに慌てなくても大丈夫ですよ。', '今月の経費が、少し多すぎる気がします。',
         '先生はいつも頑張りすぎです。たまには休んでください。', '会議の資料は、もう準備できています。']
name = sys.argv[1] if len(sys.argv) > 1 else 'b32_la0'
lam = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
cfg = {n: (b, a, l) for n, b, a, l in P.CONFIGS}[name]
eng = TTSEngine(model=P.LAB_MODEL); voice = EmotionVoice(eng)
mods = [m for m in eng.rt.model.modules() if isinstance(m, P.M.JointAttention)]
print('engine ready; %d attention layers; config %s %s' % (len(mods), name, cfg), flush=True)

# 1) collect (masked output, full output) pairs on the calibration lines, through the masked model
P.CFG.update(block=cfg[0], ahead=cfg[1], local=cfg[2], capture={})
t0 = time.perf_counter()
for i, text in enumerate(CALIB):
    voice.say(text, 'warm', 0.4, seed=7 + i)
cap = P.CFG['capture']; P.CFG['capture'] = None
print('captured in %.0fs, %d rows per layer' % (time.perf_counter() - t0, sum(x[0].shape[0] for x in cap[id(mods[0])])), flush=True)

# 2) per layer: Wo' = Wo + D with  Ym D^T ~= Yf Wo^T - Ym Wo^T   (ridge)
deltas, errs = [], []
for m in mods:
    Ym = torch.cat([x[0] for x in cap[id(m)]]); Yf = torch.cat([x[1] for x in cap[id(m)]])
    W = m.wo.weight.detach().float().cpu()
    R = Yf @ W.T - Ym @ W.T
    G = Ym.T @ Ym; G += lam * G.diagonal().mean() * torch.eye(G.shape[0])
    Dt = torch.linalg.solve(G, Ym.T @ R)
    before = float((R ** 2).mean()); after = float(((R - Ym @ Dt) ** 2).mean())
    errs.append((before, after)); deltas.append(Dt.T.contiguous())
print('layer output error before -> after (mean over layers): %.4g -> %.4g  (%.0f%% removed)' % (
    np.mean([e[0] for e in errs]), np.mean([e[1] for e in errs]), 100 * (1 - np.mean([e[1] for e in errs]) / np.mean([e[0] for e in errs]))), flush=True)
torch.save({'config': name, 'lambda': lam, 'deltas': deltas}, os.path.join(os.path.dirname(__file__), 'edits_%s.pt' % name))

# 3) test on the held-out lines: baseline, masked, masked + edit
ver = Verifier()
from scipy.io import wavfile
orig = [m.wo.weight.data.clone() for m in mods]
for li, (text, emo, k, seed) in enumerate(P.LINES):
    P.CFG.update(block=0, ahead=0, local=0)
    base = np.asarray(voice.say(text, emo, k, seed=seed).audio, dtype=np.float32); bmel = P.logmel(base, 48000)
    for tag in ('masked', 'edited'):
        P.CFG.update(block=cfg[0], ahead=cfg[1], local=cfg[2])
        for m, o, d in zip(mods, orig, deltas):
            m.wo.weight.data = (o.float() + (d.to(o.device) if tag == 'edited' else 0)).to(o.dtype)
        r = voice.say(text, emo, k, seed=seed); a = np.asarray(r.audio, dtype=np.float32)
        mel = P.logmel(a, 48000); n = min(mel.shape[1], bmel.shape[1])
        loud = bmel[:, :n].max(0).values > bmel.max() - 40
        l1 = float((mel[:, :n] - bmel[:, :n]).abs()[:, loud].mean())
        ok, e, heard = ver.check(a, 48000, text)
        wavfile.write(os.path.join(P.OUT, 'edit_line%d_%s_%s.wav' % (li + 1, name, tag)), 48000, (np.clip(a, -1, 1) * 32767).astype(np.int16))
        print('line%d %-7s mel L1 vs base %.2f dB   CER %.3f   heard: %s' % (li + 1, tag, l1, e, heard), flush=True)
    for m, o in zip(mods, orig):
        m.wo.weight.data = o
