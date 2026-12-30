"""Lab v2: iterated closed-form edit. Round r: run the CURRENT (masked + edited) model on the calibration lines, collect per layer the
masked attention output Ym and the full-attention output Yf on those same inputs, ridge-fit a further change to the output projection
(weights + a bias), add it, evaluate on held-out lines. No gradients. Edits saved to lab_stream/edits2_<config>.pt.
    python3 engine/voice/lab_stream/calibrate_edit2.py b32_la0 [rounds] [lambda]
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
import mask_probe as P
import numpy as np, torch
from emotion import EmotionVoice
from tts_engine import TTSEngine
from verify import Verifier
from scipy.io import wavfile

CALIB = ['先生、おはようございます。今日の予定を確認しますね。', 'この書類、また間違っていますよ。ちゃんと見直してください。',
         'お昼ご飯はもう食べましたか？無理はしないでくださいね。', '予算の計算は、私に任せてください。',
         'ふふ、そんなに慌てなくても大丈夫ですよ。', '今月の経費が、少し多すぎる気がします。',
         '先生はいつも頑張りすぎです。たまには休んでください。', '会議の資料は、もう準備できています。',
         'ええと、これは領収書ではなくて、ただのメモですね。', '先生、少しだけ手を貸してもらえませんか？',
         'ちょっと、近すぎます。もう少し離れてください。', '報告書は明日までに仕上げておきます。',
         'ありがとうございます。先生がいてくれて助かります。', '無駄遣いは、絶対に許しませんからね。',
         '今日はいい天気ですね。散歩でもしましょうか。', 'この計算、どこかで間違えている気がします。']
TEST = P.LINES + [('お疲れさまです、先生。コーヒーでも淹れましょうか？', 'warm', 0.4, 5), ('今日の売上は、先月より少し良くなっていますよ。', 'warm', 0.4, 17)]
name = sys.argv[1] if len(sys.argv) > 1 else 'b32_la0'
rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 3
lam = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
cfg = {n: (b, a, l) for n, b, a, l in P.CONFIGS}[name]
eng = TTSEngine(model=P.LAB_MODEL); voice = EmotionVoice(eng); ver = Verifier()
mods = [m for m in eng.rt.model.modules() if isinstance(m, P.M.JointAttention)]
dev, dt = mods[0].wo.weight.device, mods[0].wo.weight.dtype
W = [m.wo.weight.detach().float().cpu().clone() for m in mods]; B = [torch.zeros(W[0].shape[0]) for _ in mods]
for m in mods:
    m.wo.bias = torch.nn.Parameter(torch.zeros(W[0].shape[0], dtype=dt, device=dev), requires_grad=False)


def install():
    for m, w, b in zip(mods, W, B):
        m.wo.weight.data = w.to(dev).to(dt); m.wo.bias.data = b.to(dev).to(dt)


def evaluate(tag, save=False):
    P.CFG.update(block=0, ahead=0, local=0)
    bases = [np.asarray(voice.say(t, e, k, seed=s).audio, dtype=np.float32) for t, e, k, s in TEST] if not hasattr(evaluate, 'b') else evaluate.b
    evaluate.b = bases
    P.CFG.update(block=cfg[0], ahead=cfg[1], local=cfg[2]); install()
    cers, l1s = [], []
    for i, (t, e, k, s) in enumerate(TEST):
        a = np.asarray(voice.say(t, e, k, seed=s).audio, dtype=np.float32)
        bm, mel = P.logmel(bases[i], 48000), P.logmel(a, 48000); n = min(mel.shape[1], bm.shape[1])
        loud = bm[:, :n].max(0).values > bm.max() - 40
        l1s.append(float((mel[:, :n] - bm[:, :n]).abs()[:, loud].mean()))
        ok, c, heard = ver.check(a, 48000, t); cb = ver.check(bases[i], 48000, t)[1]
        cers.append(c)
        print('   test%d %-8s CER %.3f (base %.3f)  mel L1 %.1f dB  heard: %s' % (i + 1, tag, c, cb, l1s[-1], heard), flush=True)
        if save:
            wavfile.write(os.path.join(P.OUT, 'edit2_line%d_%s.wav' % (i + 1, name)), 48000, (np.clip(a, -1, 1) * 32767).astype(np.int16))
    print('%s: mean CER %.3f   mean mel L1 %.1f dB' % (tag, np.mean(cers), np.mean(l1s)), flush=True)
    P.CFG.update(block=0, ahead=0, local=0)


print('config %s %s, %d rounds, lambda %g, %d calibration lines, %d test lines' % (name, cfg, rounds, lam, len(CALIB), len(TEST)), flush=True)
evaluate('no edit')
for r in range(1, rounds + 1):
    t0 = time.perf_counter()
    P.CFG.update(block=cfg[0], ahead=cfg[1], local=cfg[2], capture={}); install()
    for i, text in enumerate(CALIB):
        voice.say(text, 'warm' if i % 2 == 0 else 'stern', 0.4 if i % 3 else 0.6, seed=100 * r + i)
    cap = P.CFG['capture']; P.CFG['capture'] = None
    removed = []
    for li, m in enumerate(mods):
        Ym = torch.cat([x[0] for x in cap[id(m)]]); Yf = torch.cat([x[1] for x in cap[id(m)]])
        R = Yf @ W[li].T - (Ym @ W[li].T + B[li])                        # what the current edited layer still gets wrong
        X = torch.cat([Ym, torch.ones(Ym.shape[0], 1)], dim=1)            # + constant column: the bias
        G = X.T @ X; G += lam * G.diagonal().mean() * torch.eye(G.shape[0])
        S = torch.linalg.solve(G, X.T @ R)
        removed.append(1 - float(((R - X @ S) ** 2).mean()) / float((R ** 2).mean()))
        W[li] = W[li] + S[:-1].T; B[li] = B[li] + S[-1]
    print('round %d: captured+fit in %.0fs, mean layer error removed %.0f%%' % (r, time.perf_counter() - t0, 100 * np.mean(removed)), flush=True)
    evaluate('round %d' % r, save=(r == rounds))
    torch.save({'config': name, 'lambda': lam, 'W': W, 'B': B, 'rounds': r}, os.path.join(os.path.dirname(__file__), 'edits2_%s.pt' % name))
