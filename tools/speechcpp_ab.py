"""Her voice through speech.cpp (C++/ggml, Metal) against the app's PyTorch Irodori, same model (v4.1-Small-MF), on
this Mac: her emotion settings (reference clips, caption, emoji), 8 steps, the same seed, both finished by the
server's own finish() (presence EQ, trim, loudness) after the breath step. One short run; nothing in the app changes.

    nice -n 20 python3 tools/speechcpp_ab.py OUT_DIR

Writes OUT_DIR/<n>_<emotion>_A.wav / _B.wav (A/B order shuffled per sentence, key in OUT_DIR/key.json) and prints
RESULT {json} per sentence with the time to first audio.
"""
import base64
import hashlib
import json
import os
import random
import subprocess
import sys
import threading
import time
import wave

import numpy as np

GAME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VOICE = os.path.join(GAME, 'engine', 'voice')
sys.path[:0] = [os.path.join(VOICE, 'tts'), VOICE]
MODELS = os.path.join(GAME, 'engine', 'models')
EXE = os.path.join(MODELS, 'speech.cpp-0.20.3', 'bin', 'speech')
GGUF = os.path.join(MODELS, 'Irodori-TTS-v4.1-Small-MF-GGUF', 'Irodori-TTS-866M-MF-v4.1-F16.gguf')
SR = 48000
SEED = 7
STEPS = 8
CASES = [
    ('neutral', 0.6, 'こんにちは、先生。今日も頑張ってくださいね。'),
    ('neutral', 0.6, '二次方程式は、まず式を整理して、それから解の公式に当てはめれば解けます。'),
    ('happy', 0.6, 'その書類なら、もう机の上に置いておきました。'),
    ('stern', 0.6, '先生、また無駄遣いしましたね？領収書、ちゃんと見せてください。'),
    ('embarrassed', 0.6, 'べ、別に先生のために作ったわけじゃありません。たまたま余っただけです。'),
    ('neutral', 0.6, 'わかりました。それでは、明日の朝九時に、もう一度ここで確認しましょう。'),
]
ENV = dict(os.environ, SPEECH_NO_UPDATE_CHECK='1')


def write_wav(path, audio):
    a = np.clip(np.asarray(audio, dtype=np.float32), -1, 1)
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((a * 32767).astype('<i2').tobytes())


def as_wav(clip, folder):
    """Her clip (Ogg) decoded the way the app decodes it (runtime/audio_io.load, ffmpeg, 48 kHz mono float32),
    written as a 32-bit float WAVE so nothing is lost on the way to speech.cpp."""
    from runtime import audio_io
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, os.path.splitext(os.path.basename(clip))[0] + '.wav')
    if not os.path.exists(out):
        y = audio_io.load(clip, SR).astype('<f4')
        import struct
        data = y.tobytes()
        hdr = b'RIFF' + struct.pack('<I', 36 + len(data)) + b'WAVEfmt ' + struct.pack('<IHHIIHH', 16, 3, 1, SR, SR * 4, 4, 32)
        with open(out, 'wb') as f:
            f.write(hdr + b'data' + struct.pack('<I', len(data)) + data)
    return out


def voice_file(refs, folder):
    """One voice file per reference set (her clips, each encoded on its own and joined in order, at -16 LUFS as the
    PyTorch runtime does). Cached by the clips' contents."""
    h = hashlib.sha256()
    for r in refs:
        h.update(os.path.basename(r).encode())
        h.update(open(r, 'rb').read())
    out = os.path.join(folder, h.hexdigest()[:16] + '.voice.gguf')
    if not os.path.exists(out):
        t = time.perf_counter()
        wavs = [as_wav(r, os.path.join(folder, 'wav')) for r in refs]
        p = subprocess.run([EXE, 'voice', GGUF, *wavs, out, '--threads', '2'], env=ENV, capture_output=True, text=True)
        if p.returncode:
            raise RuntimeError(p.stderr[-1500:])
        print('voice file for %d clips in %.1f s' % (len(refs), time.perf_counter() - t), flush=True)
    return out


class Worker:
    def __init__(self, voices):
        cmd = [EXE, 'worker', GGUF, '--steps', str(STEPS)]
        for name, path in voices.items():
            cmd += ['--add-voice', f'{name}={path}']
        t = time.perf_counter()
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, encoding='utf-8', bufsize=1, env=ENV)
        self.err = []
        threading.Thread(target=lambda: [self.err.append(l) for l in self.p.stderr], daemon=True).start()
        while True:
            m = self._read()
            if m.get('type') == 'ready':
                break
            if m.get('type') == 'fatal':
                raise RuntimeError(m)
        self.load_s = time.perf_counter() - t
        print('speech.cpp worker ready in %.1f s on %s' % (self.load_s, m.get('model', {}).get('device')), flush=True)

    def _read(self):
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError('worker exited: ' + ''.join(self.err[-20:]))
        return json.loads(line)

    def say(self, rid, text, voice, caption):
        req = {'type': 'synthesize', 'id': str(rid), 'text': text, 'voice': voice, 'seed': SEED}
        if caption:
            req['instructions'] = caption
        t = time.perf_counter()
        self.p.stdin.write(json.dumps(req, ensure_ascii=False) + '\n')
        self.p.stdin.flush()
        pcm, first = [], None
        while True:
            m = self._read()
            if m.get('type') == 'chunk':
                first = first or time.perf_counter() - t
                pcm.append(np.frombuffer(base64.b64decode(m.get('pcm') or m.get('audio') or m['data']), '<i2'))
            elif m.get('type') == 'end':
                break
            elif m.get('type') in ('error', 'fatal'):
                raise RuntimeError(m)
        return np.concatenate(pcm).astype(np.float32) / 32768, first, time.perf_counter() - t

    def close(self):
        self.p.stdin.close()
        self.p.wait(10)


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    from emotion import EmotionVoice
    from runtime.breath import Breath
    import voice_server
    emo = EmotionVoice(None)
    conds = [emo.resolve(e, k) for e, k, _ in CASES]
    vdir = os.path.join(MODELS, 'Irodori-TTS-v4.1-Small-MF-GGUF', 'voices')
    os.makedirs(vdir, exist_ok=True)
    voices = {}
    for c in conds:
        path = voice_file(c['refs'], vdir)
        c['voice'] = os.path.basename(path).split('.')[0]
        voices[c['voice']] = path
    breath = Breath()
    rng = random.Random(1)
    key, results = {}, {}

    w = Worker(voices)
    for j, c in enumerate(conds):                     # warmed on every emotion, as the app warms up at startup
        w.say(f'warm{j}', 'はい。', c['voice'], c['caption'])
    for i, ((e, k, text), c) in enumerate(zip(CASES, conds)):
        audio, first, total = w.say(i, c['emoji'] + text, c['voice'], c['caption'])
        y = voice_server.finish(breath(audio, SR, seed=SEED), SR, True)
        results[(i, 'speechcpp')] = y
        r = {'engine': 'speech.cpp Metal F16', 'i': i, 'emotion': e, 'audio_s': round(len(audio) / SR, 2),
             'first_audio_s': round(first, 3), 'total_s': round(total, 3)}
        print('RESULT ' + json.dumps(r, ensure_ascii=False), flush=True)
    w.close()

    from tts_engine import TTSEngine
    eng = TTSEngine()
    for c in conds:
        eng.synthesize('はい。', c['refs'], c['caption'], seed=SEED)
    for i, ((e, k, text), c) in enumerate(zip(CASES, conds)):
        t = time.perf_counter()
        r0 = eng.synthesize(c['emoji'] + text, c['refs'], c['caption'], seed=SEED, num_steps=STEPS)
        total = time.perf_counter() - t
        results[(i, 'pytorch')] = voice_server.finish(r0.audio, SR, True)
        r = {'engine': 'PyTorch MPS fp16 (the app)', 'i': i, 'emotion': e, 'audio_s': round(r0.duration, 2),
             'first_audio_s': round(total, 3), 'total_s': round(total, 3)}
        print('RESULT ' + json.dumps(r, ensure_ascii=False), flush=True)

    for i, (e, k, text) in enumerate(CASES):
        pair = ['speechcpp', 'pytorch']
        rng.shuffle(pair)
        for tag, engine in zip('AB', pair):
            write_wav(os.path.join(out, f'{i + 1}_{e}_{tag}.wav'), results[(i, engine)])
        key[f'{i + 1}_{e}'] = {'A': pair[0], 'B': pair[1], 'text': text}
    json.dump(key, open(os.path.join(out, 'key.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('wrote', out)


if __name__ == '__main__':
    main()
