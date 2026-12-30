"""Her voice's speed on a processor: the app's PyTorch Irodori (engine/voice/tts) against speech.cpp (C++/ggml) running the
same model, Irodori-TTS v4.1-Small-MF, on the same sentences, reference voice, caption, seed and 8 steps.

    python tools/bench_voice.py --speech D:\\speech\\speech.exe --gguf D:\\m\\irodori\\F16.gguf --label "speech.cpp F16, 2 threads" --threads 2
    python tools/bench_voice.py --torch --threads 2 --label "PyTorch fp32, 2 threads"
    python tools/bench_voice.py --speech ... --make-ref D:\\ref      # makes the reference clips (a voice from a description)

The reference voice is made by the model itself from a text description, so no recording of anyone goes into the run.
Prints one RESULT {json} line per sentence and a SUMMARY {json} line; writes the audio to --out for listening.
"""
import argparse
import base64
import json
import os
import statistics
import subprocess
import sys
import threading
import time
import wave

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SR = 48000
CAPTION = '落ち着いた様子で、はっきりと話している。'
REF_VOICE = '明るく落ち着いた若い女性の声。はっきりとした発音で、自然に話している。'
REF_TEXTS = [
    '今日の予定を確認しますね。午前中は会議が二つあって、午後は書類の整理をします。夕方には少し時間が空くので、そのときに休憩しましょう。',
    'この計算、もう一度見直してみてください。数字の桁が一つずれているかもしれません。落ち着いてやれば、ちゃんと合うはずですよ。',
]
# Her kind of replies: short, middle, long, with the emoji the app puts in to steer delivery.
SENTENCES = [
    'はい、先生。',
    'こんにちは、先生。今日も頑張ってくださいね。',
    'その書類なら、もう机の上に置いておきました。😊',
    'えっと、それはちょっと予算オーバーですね。もう少し安いものを探しましょう。',
    '先生、また無駄遣いしましたね？😠 領収書、ちゃんと見せてください。',
    '二次方程式は、まず式を整理して、それから解の公式に当てはめれば解けます。',
    'べ、別に先生のために作ったわけじゃありません。🫣 たまたま余っただけです。',
    'わかりました。それでは、明日の朝九時に、もう一度ここで確認しましょう。',
]
SEED = 7
STEPS = 8


def write_wav(path, audio, sr=SR):
    a = np.clip(np.asarray(audio, dtype=np.float32), -1, 1)
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((a * 32767).astype('<i2').tobytes())


class Worker:
    """speech.cpp's `speech worker`: JSON Lines on stdin/stdout (docs/worker.md, protocol 4)."""

    def __init__(self, exe, model, threads, voices=(), steps=STEPS):
        cmd = [exe, 'worker', model, '--steps', str(steps), '--threads', str(threads), '--device', 'cpu']
        for name, path in voices:
            cmd += ['--add-voice', f'{name}={path}']
        print('$', ' '.join(cmd), flush=True)
        t0 = time.perf_counter()
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, encoding='utf-8', bufsize=1)
        threading.Thread(target=self._err, daemon=True).start()
        while True:
            m = self._read()
            if m.get('type') == 'ready':
                break
            if m.get('type') == 'fatal':
                raise RuntimeError(f'worker failed: {m}')
        self.load_s = time.perf_counter() - t0
        self.ready = m
        print('ready in %.1f s: %s' % (self.load_s, json.dumps(m, ensure_ascii=False)[:600]), flush=True)

    def _err(self):
        for line in self.p.stderr:
            print('  [speech] ' + line.rstrip(), flush=True)

    def _read(self):
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError(f'worker exited ({self.p.poll()})')
        return json.loads(line)

    def say(self, rid, text, voice, seed=SEED, instructions=CAPTION):
        req = {'type': 'synthesize', 'id': str(rid), 'text': text, 'voice': voice, 'seed': seed}
        if instructions:
            req['instructions'] = instructions
        t0 = time.perf_counter()
        self.p.stdin.write(json.dumps(req, ensure_ascii=False) + '\n')
        self.p.stdin.flush()
        pcm, first = [], None
        while True:
            m = self._read()
            kind = m.get('type')
            if kind == 'chunk':
                if first is None:
                    first = time.perf_counter() - t0
                data = m.get('pcm') or m.get('audio') or m.get('data')
                if data is None:
                    raise RuntimeError(f'chunk without audio: {list(m)}')
                pcm.append(np.frombuffer(base64.b64decode(data), dtype='<i2'))
            elif kind == 'end':
                total = time.perf_counter() - t0
                break
            elif kind in ('error', 'fatal'):
                raise RuntimeError(f'synthesis failed: {m}')
        audio = (np.concatenate(pcm).astype(np.float32) / 32768) if pcm else np.zeros(0, np.float32)
        return audio, first if first is not None else total, total, m

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(10)
        except Exception:
            self.p.kill()


def make_ref(exe, gguf, out):
    """Two clips in a voice the model makes from a description, then one voice file joining them (as the app joins
    her clips). Returns the clip paths and the voice file."""
    os.makedirs(out, exist_ok=True)
    w = Worker(exe, gguf, os.cpu_count() or 4, steps=STEPS)
    clips = []
    for i, t in enumerate(REF_TEXTS):
        audio, _, total, _ = w.say(f'ref{i}', t, 'none', seed=100 + i, instructions=REF_VOICE)
        p = os.path.join(out, f'ref{i}.wav')
        write_wav(p, audio)
        clips.append(p)
        print('reference clip %d: %.1f s of speech in %.1f s' % (i, len(audio) / SR, total), flush=True)
    w.close()
    vf = os.path.join(out, 'ref.voice.gguf')
    cmd = [exe, 'voice', gguf] + clips + [vf, '--keep-loudness']
    print('$', ' '.join(cmd), flush=True)
    r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8')
    print(r.stdout[-2000:], r.stderr[-2000:], flush=True)
    if r.returncode != 0 or not os.path.exists(vf):
        print('voice file failed; the worker gets the first clip as a WAV instead', flush=True)
        vf = clips[0]
    return clips, vf


def bench_speech(a, ref):
    voice = os.path.join(ref, 'ref.voice.gguf')
    if not os.path.exists(voice):
        voice = os.path.join(ref, 'ref0.wav')
    w = Worker(a.speech, a.gguf, a.threads, voices=[('ref', voice)])
    w.say('warm', SENTENCES[0], 'ref')                # first request pays the one-off setup
    rows = []
    for i, text in enumerate(SENTENCES):
        audio, first, total, end = w.say(i, text, 'ref')
        rows.append(row(a.label, i, text, audio, first, total, extra={'stop': end.get('stop')}))
        write_wav(os.path.join(a.out, f'{slug(a.label)}_{i}.wav'), audio)
    w.close()
    return rows, w.load_s


def bench_torch(a, ref):
    import torch
    torch.set_num_threads(a.threads)
    sys.path.insert(0, os.path.join(ROOT, 'engine', 'voice', 'tts'))
    t0 = time.perf_counter()
    from tts_engine import TTSEngine
    eng = TTSEngine(device='cpu')
    load = time.perf_counter() - t0
    print('PyTorch loaded in %.1f s, %d threads' % (load, torch.get_num_threads()), flush=True)
    clips = [os.path.join(ref, f'ref{i}.wav') for i in range(len(REF_TEXTS))]
    clips = [c for c in clips if os.path.exists(c)]
    eng.synthesize(SENTENCES[0], refs=clips, caption=CAPTION, seed=SEED)      # warm: encodes the references once
    rows = []
    for i, text in enumerate(SENTENCES):
        t = time.perf_counter()
        r = eng.synthesize(text, refs=clips, caption=CAPTION, seed=SEED)
        total = time.perf_counter() - t
        # The whole sentence is made before any of it can play, so the first sound comes when it is done.
        rows.append(row(a.label, i, text, r.audio, total, total, extra={k: round(v, 3) for k, v in r.timings.items()}))
        write_wav(os.path.join(a.out, f'{slug(a.label)}_{i}.wav'), r.audio)
    return rows, load


def slug(s):
    return ''.join(c if c.isalnum() else '_' for c in s).strip('_').lower()


def row(label, i, text, audio, first, total, extra=None):
    dur = len(audio) / SR
    r = {'label': label, 'i': i, 'chars': len(text), 'audio_s': round(dur, 2), 'first_audio_s': round(first, 3),
         'total_s': round(total, 3), 'rtf': round(total / max(dur, 1e-6), 3)}
    r.update(extra or {})
    print('RESULT ' + json.dumps(r, ensure_ascii=False), flush=True)
    return r


def summary(label, rows, load):
    f = sorted(r['first_audio_s'] for r in rows)
    p95 = f[min(len(f) - 1, int(round(0.95 * (len(f) - 1))))]
    s = {'label': label, 'load_s': round(load, 1), 'n': len(rows),
         'first_audio_median_s': round(statistics.median(f), 3), 'first_audio_p95_s': round(p95, 3),
         'first_audio_worst_s': round(f[-1], 3),
         'rtf_median': round(statistics.median(r['rtf'] for r in rows), 3),
         'speech_s': round(sum(r['audio_s'] for r in rows), 1), 'compute_s': round(sum(r['total_s'] for r in rows), 1),
         'under_1s': sum(x <= 1.0 for x in f)}
    print('SUMMARY ' + json.dumps(s, ensure_ascii=False), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--speech', help='speech.exe (speech.cpp)')
    ap.add_argument('--gguf', help='Irodori-TTS v4.1-Small-MF GGUF')
    ap.add_argument('--torch', action='store_true', help="the app's PyTorch voice")
    ap.add_argument('--make-ref', metavar='DIR', help='make the reference clips into DIR and stop')
    ap.add_argument('--ref', default='ref', help='folder with ref0.wav, ref1.wav, ref.voice.gguf')
    ap.add_argument('--threads', type=int, default=2)
    ap.add_argument('--label', default='')
    ap.add_argument('--out', default='voice_out')
    a = ap.parse_args()
    if a.make_ref:
        make_ref(a.speech, a.gguf, a.make_ref)
        return
    os.makedirs(a.out, exist_ok=True)
    rows, load = bench_torch(a, a.ref) if a.torch else bench_speech(a, a.ref)
    summary(a.label, rows, load)


if __name__ == '__main__':
    main()
