import io, json, os, sys, time, zipfile, base64, re
t_all = time.time()
ROOT = '/kaggle/working/app'
zipfile.ZipFile(io.BytesIO(base64.b64decode(BLOB))).extractall(ROOT)
sys.path[:0] = [ROOT + '/voice/vendor', ROOT + '/voice/tts']
import numpy as np, torch
from scipy.signal import resample_poly
from huggingface_hub import snapshot_download
torch.set_num_threads(os.cpu_count() or 4)
ROUNDS, LAM, BLOCK, AHEAD = int(os.environ.get('ROUNDS', 3)), float(os.environ.get('LAM', 1.0)), 32, 0
OUTD = '/kaggle/working'
mdir = snapshot_download('Aratako/Irodori-TTS-v4.1-Small-MF'); cdir = snapshot_download('Aratako/Semantic-DACVAE-Japanese-32dim')
adir = snapshot_download('kotoba-tech/kotoba-whisper-v2.0')
print('downloaded %.0fs' % (time.time() - t_all), flush=True)
from irodori_tts import model as M
from irodori_tts.attention import masked_sdpa
from irodori_tts.inference_runtime import InferenceRuntime, RuntimeKey, SamplingRequest

CFG = {'on': False, 'capture': None}


def _allowed(S, dev):
    b = torch.arange(S, device=dev) // BLOCK
    return b[None, :] <= b[:, None] + AHEAD


_orig = M.JointAttention.forward


def patched(self, x, text_context, text_mask, speaker_context, speaker_mask, caption_context, caption_mask, freqs_cis,
            self_mask=None, context_kv=None, context_plan=None):
    if not CFG['on']:
        return _orig(self, x, text_context, text_mask, speaker_context, speaker_mask, caption_context, caption_mask, freqs_cis,
                     self_mask, context_kv, context_plan)
    bsz, S, _ = x.shape
    q = self.wq(x).reshape(bsz, S, self.heads, self.head_dim)
    ks = self.wk(x).reshape(bsz, S, self.heads, self.head_dim)
    vs = self.wv(x).reshape(bsz, S, self.heads, self.head_dim)
    proj = context_kv if context_kv is not None else self.project_context_kv(text_context, speaker_context, caption_context)
    o = 2
    segs_k, segs_v = [ks, proj[0]], [vs, proj[1]]
    if self.has_speaker_condition:
        segs_k.append(proj[o]); segs_v.append(proj[o + 1]); o += 2
    if self.has_caption_condition:
        segs_k.append(proj[o]); segs_v.append(proj[o + 1])
    q = self.q_norm(q); ks = self.k_norm(ks)
    q = self._apply_rotary_half(q, freqs_cis[:S]); ks = self._apply_rotary_half(ks, freqs_cis[:S])
    segs_k[0] = ks
    k, v = torch.cat(segs_k, dim=1), torch.cat(segs_v, dim=1)
    masks = self.build_context_masks(batch=bsz, query_len=S, device=x.device, self_mask=self_mask, text_len=proj[0].shape[1],
                                     text_mask=text_mask,
                                     speaker_len=segs_k[2].shape[1] if self.has_speaker_condition else None,
                                     speaker_mask=speaker_mask if self.has_speaker_condition else None,
                                     caption_len=segs_k[-1].shape[1] if self.has_caption_condition else None,
                                     caption_mask=caption_mask if self.has_caption_condition else None)
    key_mask = torch.cat(masks, dim=1)
    allow = key_mask[:, None, None, :].expand(bsz, 1, S, key_mask.shape[1]).clone()
    allow[:, 0, :, :S] &= _allowed(S, x.device)[None]
    y = masked_sdpa(q, k, v, allow).reshape(bsz, S, self.dim)
    g = torch.sigmoid(self.gate(x)); y = y * g
    if CFG['capture'] is not None:
        yf = masked_sdpa(q, k, v, key_mask[:, None, None, :]).reshape(bsz, S, self.dim) * g
        CFG['capture'].setdefault(id(self), []).append((y.detach().float().reshape(-1, self.dim).cpu(),
                                                        yf.detach().float().reshape(-1, self.dim).cpu()))
    return self.wo(y)


M.JointAttention.forward = patched
rt = InferenceRuntime.from_key(RuntimeKey(checkpoint=os.path.join(mdir, 'model.safetensors'), model_device='cpu', model_precision='fp32',
                                          codec_repo=os.path.join(cdir, 'weights.pth'), codec_device='cpu', codec_precision='fp32'))
print('runtime ready %.0fs' % (time.time() - t_all), flush=True)
mods = [m for m in rt.model.modules() if isinstance(m, M.JointAttention)]
D = mods[0].wo.weight.shape[0]
W = [m.wo.weight.detach().float().cpu().clone() for m in mods]; B = [torch.zeros(D) for _ in mods]
for m in mods:
    m.wo.bias = torch.nn.Parameter(torch.zeros(D), requires_grad=False)


def install():
    for m, w, b in zip(mods, W, B):
        m.wo.weight.data = w.clone(); m.wo.bias.data = b.clone()


def say(text, seed):
    r = rt.synthesize(SamplingRequest(text=text, caption=None, ref_wavs=None, no_ref=True, ref_embed=None, seed=seed,
                                      num_steps=8, duration_scale=1.0))
    return r.audio.detach().float().reshape(-1).cpu().numpy(), int(r.sample_rate)


from transformers import pipeline
asr = pipeline('automatic-speech-recognition', model=adir, device=-1, torch_dtype=torch.float32)


def heard(a, sr):
    y = resample_poly(a, 16000, sr).astype(np.float32)
    return asr({'raw': y, 'sampling_rate': 16000}, generate_kwargs={'language': 'ja', 'task': 'transcribe'})['text']


def norm(s):
    return re.sub(r'[\s、。，．,.!?！？「」『』…\-ー〜~]', '', s)


def cer(h, t):
    h, t = norm(h), norm(t)
    d = list(range(len(t) + 1))
    for i, ch in enumerate(h, 1):
        p, d[0] = d[0], i
        for j, c in enumerate(t, 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (ch != c))
    return d[len(t)] / max(len(t), 1)


CALIB = ['先生、おはようございます。今日の予定を確認しますね。', 'この書類、また間違っていますよ。ちゃんと見直してください。',
         'お昼ご飯はもう食べましたか？無理はしないでくださいね。', '予算の計算は、私に任せてください。',
         'ふふ、そんなに慌てなくても大丈夫ですよ。', '今月の経費が、少し多すぎる気がします。',
         '先生はいつも頑張りすぎです。たまには休んでください。', '会議の資料は、もう準備できています。',
         'ええと、これは領収書ではなくて、ただのメモですね。', '先生、少しだけ手を貸してもらえませんか？',
         'ちょっと、近すぎます。もう少し離れてください。', '報告書は明日までに仕上げておきます。']
TEST = [('先生、今日もお疲れさまです。少し休憩しませんか？', 1234), ('もう、また無駄遣いですか？ちゃんと領収書を見せてください。', 99),
        ('お疲れさまです、先生。コーヒーでも淹れましょうか？', 5), ('今日の売上は、先月より少し良くなっていますよ。', 17),
        ('明日の天気は晴れのち曇りです。傘は要らないでしょう。', 3), ('この数字、どう見ても合いませんね。もう一度確認します。', 8)]
LOG = []


def evaluate(tag):
    cers = []
    for text, seed in TEST:
        CFG['on'] = False
        if text not in evaluate.base:
            a, sr = say(text, seed); evaluate.base[text] = cer(heard(a, sr), text)
        CFG['on'] = True; install()
        a, sr = say(text, seed); h = heard(a, sr); c = cer(h, text); cers.append(c)
        print('   %-8s CER %.3f (base %.3f) heard: %s' % (tag, c, evaluate.base[text], h), flush=True)
    CFG['on'] = False
    LOG.append({'tag': tag, 'mean_cer': float(np.mean(cers)), 'base_mean_cer': float(np.mean(list(evaluate.base.values()))), 'cers': cers})
    print('%s: mean CER %.3f (base %.3f)  elapsed %.0f min' % (tag, np.mean(cers), np.mean(list(evaluate.base.values())), (time.time() - t_all) / 60), flush=True)
    json.dump(LOG, open(OUTD + '/log.json', 'w'), indent=1)


evaluate.base = {}
evaluate('no edit')
for r in range(1, ROUNDS + 1):
    CFG['on'] = True; CFG['capture'] = {}; install()
    for i, text in enumerate(CALIB):
        say(text, 100 * r + i)
    cap = CFG['capture']; CFG['capture'] = None; removed = []
    for li, m in enumerate(mods):
        Ym = torch.cat([x[0] for x in cap[id(m)]]); Yf = torch.cat([x[1] for x in cap[id(m)]])
        R = Yf @ W[li].T - (Ym @ W[li].T + B[li])
        X = torch.cat([Ym, torch.ones(Ym.shape[0], 1)], dim=1)
        G = X.T @ X; G += LAM * G.diagonal().mean() * torch.eye(G.shape[0])
        S = torch.linalg.solve(G, X.T @ R)
        removed.append(1 - float(((R - X @ S) ** 2).mean()) / float((R ** 2).mean()))
        W[li] = W[li] + S[:-1].T; B[li] = B[li] + S[-1]
    print('round %d: mean layer error removed %.0f%%' % (r, 100 * np.mean(removed)), flush=True)
    torch.save({'config': 'b32_la0', 'lambda': LAM, 'W': W, 'B': B, 'rounds': r, 'no_ref': True}, OUTD + '/edits_kaggle_b32_la0_r%d.pt' % r)
    evaluate('round %d' % r)
print('done in %.0f min' % ((time.time() - t_all) / 60))
