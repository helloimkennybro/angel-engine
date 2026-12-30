"""Lab: real streaming of the edited block-causal Irodori. Generates one block at a time (stream_sampler), decodes each finished block at once
(about 1 frame of overlap: the decoder looks ~1 frame ahead, so the last frame of a decode is held back and redone with the next block),
records when each chunk is ready, and compares the stitched audio with the full decode of the same latent.
    python3 engine/voice/lab_stream/stream_tts.py [edits.pt]        (Mac, normal priority: it measures latency)"""
import os, sys, time, json
sys.path.insert(0, os.path.dirname(__file__))
import mask_probe as P
import stream_sampler as SS
import numpy as np, torch
from emotion import EmotionVoice
from tts_engine import TTSEngine
from scipy.io import wavfile

EDITS = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), 'edits_kaggle_b32_la0_r1.pt')
LINES = [('先生、今日もお疲れさまです。少し休憩しませんか？', 'warm', 0.4, 1234), ('もう、また無駄遣いですか？ちゃんと領収書を見せてください。', 'stern', 0.5, 99),
         ('お疲れさまです、先生。コーヒーでも淹れましょうか？', 'warm', 0.4, 5), ('今日の売上は、先月より少し良くなっていますよ。', 'warm', 0.4, 17),
         ('明日の天気は晴れのち曇りです。傘は要らないでしょう。', 'warm', 0.4, 3), ('この数字、どう見ても合いませんね。もう一度確認します。', 'warm', 0.4, 8)]
eng = TTSEngine(model=P.LAB_MODEL); voice = EmotionVoice(eng)
rt = eng.rt
mods = [m for m in rt.model.modules() if isinstance(m, P.M.JointAttention)]
dev, dt = mods[0].wo.weight.device, mods[0].wo.weight.dtype
ed = torch.load(EDITS, map_location='cpu')
D = ed['W'][0].shape[0]
for m in mods:
    m.wo.bias = torch.nn.Parameter(torch.zeros(D, dtype=dt, device=dev), requires_grad=False)
ORIG = [m.wo.weight.detach().clone() for m in mods]


def install(edited):
    for i, m in enumerate(mods):
        m.wo.weight.data = (ed['W'][i].to(dev).to(dt) if edited else ORIG[i])
        m.wo.bias.data = (ed['B'][i].to(dev).to(dt) if edited else torch.zeros(D, dtype=dt, device=dev))


codec, cfg = rt.codec, rt.model_cfg
hop = int(codec.model.hop_length)
patch = int(cfg.latent_patch_size)


def unpatch(z):
    from irodori_tts.inference_runtime import unpatchify_latent
    return unpatchify_latent(z, patch_size=patch, latent_dim=cfg.latent_dim)


HOLD, CTX = int(os.environ.get('HOLD', 8)), int(os.environ.get('CTX', 8))


class Streamer:
    def __init__(self, t0):
        self.t0, self.chunks, self.sent_frames, self.times = t0, [], 0, []

    def __call__(self, s0, s1, done):
        self.done = done
        z = unpatch(done[:, :s1])                              # (1, frames, dim) up to the finished block
        frames = z.shape[1]
        a = max(0, self.sent_frames - CTX)                     # frames of earlier context
        last = (s1 * patch >= done.shape[1] * patch)           # (kept simple: the final block is flushed after sampling)
        hold = HOLD                                            # hold back the last frames: the decoder needs lookahead
        upto = frames - hold
        if upto <= self.sent_frames:
            return
        with torch.no_grad():
            audio = codec.decode_latent(z[:, a:frames]).cpu()[0].reshape(-1).numpy()
        lo, hi = (self.sent_frames - a) * hop, (upto - a) * hop
        self.chunks.append(audio[lo:hi]); self.sent_frames = upto
        if str(dev) == 'mps':
            torch.mps.synchronize()
        self.times.append(time.perf_counter() - self.t0)

    def flush(self, z_full):
        frames = z_full.shape[1]
        a = max(0, self.sent_frames - CTX)
        with torch.no_grad():
            audio = codec.decode_latent(z_full[:, a:frames]).cpu()[0].reshape(-1).numpy()
        self.chunks.append(audio[(self.sent_frames - a) * hop:]); self.times.append(time.perf_counter() - self.t0)
        return np.concatenate(self.chunks)


from verify import Verifier
ver = Verifier()
rows = []
for i, (text, emo, k, seed) in enumerate(LINES, 1):
    P.CFG.update(block=0, ahead=0, local=0); SS.SEQ['on'] = False; install(False)
    tb = time.perf_counter(); base = np.asarray(voice.say(text, emo, k, seed=seed).audio, dtype=np.float32); t_base = time.perf_counter() - tb
    MODE = os.environ.get('MODE', 'edit'); SS.SEQ['mode'] = MODE; SS.SEQ['block'] = int(os.environ.get('BLOCK', 32)); SS.SEQ['later_steps'] = int(os.environ.get('LATER', 8))
    P.CFG.update(block=32 if MODE == 'edit' else 0, ahead=0, local=0); install(MODE == 'edit'); SS.SEQ['on'] = True
    st = Streamer(time.perf_counter()); SS.SEQ['on_block'] = st
    tb = time.perf_counter(); res = voice.say(text, emo, k, seed=seed); t_stream = time.perf_counter() - tb
    SS.SEQ['on'] = False; SS.SEQ['on_block'] = None
    full = np.asarray(res.audio, dtype=np.float32)
    z = unpatch(st.done)
    with torch.no_grad():
        raw = codec.decode_latent(z).cpu()[0].reshape(-1).numpy()
    stitched = st.flush(z)
    n = min(len(stitched), len(raw)); diff = float(np.abs(stitched[:n] - raw[:n]).max() / (np.abs(raw[:n]).max() + 1e-9))
    # playback: starts when the first chunk is ready; chunk k must be ready before the earlier chunks have been played out
    durs = [len(c) / 48000 for c in st.chunks]; start = st.times[0]; played = 0.0; stall = 0.0
    for kk in range(len(st.chunks)):
        need = start + played + stall
        if st.times[kk] > need:
            stall += st.times[kk] - need
        played += durs[kk]
    c_base = ver.check(base, 48000, text)[1]; c_str = ver.check(stitched, 48000, text)[1]
    row = {'line': i, 'audio_s': round(len(base) / 48000, 2), 'normal_total_s': round(t_base, 2), 'first_chunk_s': round(st.times[0], 2),
           'chunk_ready_s': [round(x, 2) for x in st.times], 'stall_s': round(stall, 2), 'stitched_vs_oneshot_rel_diff': round(diff, 5),
           'cer_normal': round(c_base, 3), 'cer_streamed': round(c_str, 3)}
    rows.append(row); print(json.dumps(row, ensure_ascii=False), flush=True)
    for tag, a in ((('normal', base), ('streamed', stitched)) if not os.environ.get('TAG') else (('streamed', stitched),)):
        wavfile.write(os.path.join(P.OUT, 'stream%s_line%d_%s.wav' % (os.environ.get('TAG', ''), i, tag)), 48000, (np.clip(a, -1, 1) * 32767).astype(np.int16))
json.dump(rows, open(os.path.join(P.OUT, 'stream%s_local.json' % os.environ.get('TAG', '')), 'w'), ensure_ascii=False, indent=1)
print('MEAN first chunk %.2fs  stall %.2fs  CER normal %.3f streamed %.3f' % tuple(float(np.mean([r[k] for r in rows])) for k in ('first_chunk_s', 'stall_s', 'cer_normal', 'cer_streamed')))
