import io, json, os, sys, time, zipfile, base64, re, glob
t_all = time.time()
ROOT = '/kaggle/working/app'
zipfile.ZipFile(io.BytesIO(base64.b64decode(BLOB))).extractall(ROOT)
sys.path[:0] = [ROOT + '/voice/vendor', ROOT + '/voice/tts']
import numpy as np, torch
from scipy.signal import resample_poly
from scipy.io import wavfile
from huggingface_hub import snapshot_download
torch.set_num_threads(os.cpu_count() or 4)
BLOCK, AHEAD = 32, int(os.environ.get('LOOKAHEAD', 1))
OUTD = '/kaggle/working'; os.makedirs(OUTD + '/wavs', exist_ok=True)
mdir = snapshot_download('Aratako/Irodori-TTS-v4.1-Small-MF'); cdir = snapshot_download('Aratako/Semantic-DACVAE-Japanese-32dim')
adir = snapshot_download('kotoba-tech/kotoba-whisper-v2.0')
from irodori_tts import model as M
from irodori_tts import inference_runtime as R
from irodori_tts.attention import masked_sdpa
from irodori_tts.inference_runtime import InferenceRuntime, RuntimeKey, SamplingRequest
from irodori_tts.meanflow import EncodedConditions
CFG = {'on': False}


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
    y = y * torch.sigmoid(self.gate(x))
    return self.wo(y)


M.JointAttention.forward = patched
rt = InferenceRuntime.from_key(RuntimeKey(checkpoint=os.path.join(mdir, 'model.safetensors'), model_device='cpu', model_precision='fp32',
                                          codec_repo=os.path.join(cdir, 'weights.pth'), codec_device='cpu', codec_precision='fp32'))
mods = [m for m in rt.model.modules() if isinstance(m, M.JointAttention)]
D = mods[0].wo.weight.shape[0]
for m in mods:
    m.wo.bias = torch.nn.Parameter(torch.zeros(D), requires_grad=False)
ORIG_W = [m.wo.weight.detach().clone() for m in mods]


def install(edited):
    for i, m in enumerate(mods):
        m.wo.weight.data = ORIG_W[i].clone()                  # the original weights, always: this notebook never edits them
        m.wo.bias.data = torch.zeros(D)


SEQ = {'on': False, 'stats': [], 'latent': None}
_orig_sample = R.sample_euler_meanflow


def sample_blocks(*, model, text_input_ids, text_mask, ref_latent, ref_mask, sequence_length, caption_input_ids=None,
                  caption_mask=None, speaker_state_override=None, speaker_mask_override=None, speaker_uncond_mode='mask',
                  num_steps=4, seed=0, latent_mask=None, initial_noise=None):
    """Sliding-window sampler: block j is denoised together with the next AHEAD blocks (all steps), with the finished blocks
    before it put back on their noise lines; only block j is kept, the window then moves on by one block."""
    from irodori_tts.rf import draw_initial_noise
    device, dtype = model.device, model.dtype
    eps = initial_noise.to(device=device, dtype=dtype) if initial_noise is not None else draw_initial_noise(
        seed, (1, sequence_length, model.cfg.patched_latent_dim), device=device, dtype=dtype)[0]
    enc = EncodedConditions(*model.encode_conditions(
        text_input_ids=text_input_ids, text_mask=text_mask, ref_latent=ref_latent, ref_mask=ref_mask,
        caption_input_ids=caption_input_ids, caption_mask=caption_mask, speaker_state_override=speaker_state_override,
        speaker_mask_override=speaker_mask_override, speaker_uncond_mode=speaker_uncond_mode))
    kv = model.build_context_kv_cache(text_state=enc.text_state, speaker_state=enc.speaker_state, caption_state=enc.caption_state)
    S = eps.shape[1]
    sched = torch.linspace(1.0, 0.0, num_steps + 1, device=device, dtype=torch.float32)
    done = torch.zeros_like(eps); SEQ['stats'] = []; t0 = time.perf_counter()
    for s0 in range(0, S, BLOCK):
        s1 = min(S, s0 + BLOCK); w1 = min(S, s1 + AHEAD * BLOCK); xw = eps[:, s0:w1].clone(); tb = time.perf_counter()
        for i in range(num_steps):
            t, tn = sched[i], sched[i + 1]
            prev = (1 - t) * done[:, :s0] + t * eps[:, :s0]
            v = model.forward_with_encoded_conditions(
                x_t=torch.cat([prev, xw], dim=1), t=t.expand(1), delta_t=(t - tn).expand(1), text_state=enc.text_state,
                text_mask=enc.text_mask, speaker_state=enc.speaker_state, speaker_mask=enc.speaker_mask,
                caption_state=enc.caption_state, caption_mask=enc.caption_mask, latent_mask=None, context_kv_cache=kv)
            xw = xw + v[:, s0:w1] * (tn - t)
        done[:, s0:s1] = xw[:, :s1 - s0]
        SEQ['stats'].append((s0, s1, time.perf_counter() - tb, time.perf_counter() - t0))
    SEQ['latent'] = done.detach().float().cpu()
    return done


def sample(**kw):
    SEQ['latent'] = None
    return sample_blocks(**kw) if SEQ['on'] else _orig_sample(**kw)


R.sample_euler_meanflow = sample
from transformers import pipeline
asr = pipeline('automatic-speech-recognition', model=adir, device=-1, torch_dtype=torch.float32)


def say(text, seed):
    t = time.perf_counter()
    r = rt.synthesize(SamplingRequest(text=text, caption=None, ref_wavs=None, no_ref=True, ref_embed=None, seed=seed,
                                      num_steps=8, duration_scale=1.0))
    return r.audio.detach().float().reshape(-1).cpu().numpy(), int(r.sample_rate), time.perf_counter() - t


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


def logmel(a, sr):
    y = torch.from_numpy(resample_poly(a, 16000, sr).astype(np.float32))
    st = torch.stft(y, 512, 160, 512, torch.hann_window(512), return_complex=True).abs() ** 2
    fb = torch.linspace(0, 1, 80 + 2)
    f = torch.linspace(0, 1, st.shape[0])
    m = torch.clamp(1 - (f[None, :] - fb[1:-1, None]).abs() / (fb[1] - fb[0]), min=0)
    return 10 * torch.log10(torch.clamp(m @ st, min=1e-10))


def mel_l1(a, b, sr):
    A, Bm = logmel(a, sr), logmel(b, sr); n = min(A.shape[1], Bm.shape[1])
    return float((A[:, :n] - Bm[:, :n]).abs().mean())


def seams(lat, block):
    """Mean frame-to-frame latent step at block boundaries vs inside blocks (ratio ~1 = no seam)."""
    x = lat.reshape(-1, lat.shape[-1]); d = (x[1:] - x[:-1]).norm(dim=1)
    idx = torch.arange(1, len(x)); at = (idx % block == 0)
    return float(d[at[: len(d)]].mean() / d[~at[: len(d)]].mean()) if at.any() else float('nan')


TEST = [('先生、今日もお疲れさまです。少し休憩しませんか？', 1234), ('もう、また無駄遣いですか？ちゃんと領収書を見せてください。', 99),
        ('お疲れさまです、先生。コーヒーでも淹れましょうか？', 5), ('今日の売上は、先月より少し良くなっていますよ。', 17),
        ('明日の天気は晴れのち曇りです。傘は要らないでしょう。', 3), ('この数字、どう見ても合いませんね。もう一度確認します。', 8)]
rows = []
for li, (text, seed) in enumerate(TEST, 1):
    CFG['on'] = False; SEQ['on'] = False; install(False)
    a0, sr, tj = say(text, seed); c0 = cer(heard(a0, sr), text)
    CFG['on'] = True; SEQ['on'] = False; install(False)
    a1, _, tm = say(text, seed); c1 = cer(heard(a1, sr), text)
    SEQ['on'] = True
    a2, _, ts = say(text, seed); c2 = cer(heard(a2, sr), text)
    lat = SEQ['latent']; st = list(SEQ['stats']); SEQ['on'] = False
    row = {'line': li, 'text': text, 'cer_base': c0, 'cer_joint_edit': c1, 'cer_blocks': c2, 'mel_joint_edit_vs_base': mel_l1(a1, a0, sr),
           'mel_blocks_vs_base': mel_l1(a2, a0, sr), 'mel_blocks_vs_joint_edit': mel_l1(a2, a1, sr), 'sec_base': tj, 'sec_blocks': ts,
           'audio_sec': len(a0) / sr, 'n_blocks': len(st), 'first_block_s': st[0][3] if st else None,
           'block_s': [round(x[2], 3) for x in st], 'seam_ratio': seams(lat[0], BLOCK) if lat is not None else None}
    rows.append(row); print(json.dumps(row, ensure_ascii=False), flush=True)
    for tag, a in (('base', a0), ('jointedit', a1), ('blocks', a2)):
        wavfile.write('%s/wavs/line%d_%s.wav' % (OUTD, li, tag), sr, (np.clip(a, -1, 1) * 32767).astype(np.int16))
    json.dump(rows, open(OUTD + '/stream_results.json', 'w'), ensure_ascii=False, indent=1)
print('MEAN CER base %.3f joint-edit %.3f blocks %.3f' % tuple(float(np.mean([r[k] for r in rows])) for k in ('cer_base', 'cer_joint_edit', 'cer_blocks')))
print('done in %.0f min' % ((time.time() - t_all) / 60))
