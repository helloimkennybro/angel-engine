"""Synthesize a few lines for one character in a few emotions with the real engine and write them to audio_samples/<char>/ for listening.
Usage: CHARACTER=camellia python3 tools/_work/voice_samples.py   (run with the app's Python at low priority; ~1 min on the Air).
Nothing here judges the sound: the user listens and decides."""
import json
import os
import sys
import time

GAME = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [os.path.join(GAME, 'engine', 'voice', 'tts'), os.path.join(GAME, 'engine', 'voice', 'tts', 'runtime'),
                os.path.join(GAME, 'engine', 'voice', 'vendor')]
cid = os.environ.get('CHARACTER', 'camellia')
os.environ['CHARACTER'] = cid
import audio_io                                   # noqa: E402
import emotion                                    # noqa: E402
from tts_engine import TTSEngine                  # noqa: E402

out = os.path.join(GAME, 'audio_samples', cid)
os.makedirs(out, exist_ok=True)
LINES = [('neutral', 0.4, 'こんにちは、先生。今日はどんなことをお話ししましょうか。'),
         ('warm', 0.7, 'ふふっ、来てくれたんだね。待ってたよ。'),
         ('playful', 0.7, 'ねえ、もっと私を楽しませてくれる？'),
         ('stern', 0.7, 'だめだよ。ちゃんと最後までやりなさい。'),
         ('sad', 0.7, 'そっか……もう、行っちゃうんだね。')]
t0 = time.time()
eng = TTSEngine()
ev = emotion.EmotionVoice(eng)
print('loaded in %.1f s; %d clean fillers' % (time.time() - t0, len(ev.clean)))
for i, (emo, lvl, text) in enumerate(LINES):
    r = ev.resolve(emo, lvl)
    t1 = time.time()
    res = eng.synthesize(text, refs=[ev._file(x) for x in r['refs']], caption=r.get('caption'), seed=7)
    path = os.path.join(out, '%d_%s.wav' % (i + 1, emo))
    audio_io.write_wav(path, res.audio, res.sample_rate)
    print('%s %.1f s -> %s' % (emo, time.time() - t1, os.path.relpath(path, GAME)))
