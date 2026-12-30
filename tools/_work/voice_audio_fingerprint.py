"""Bit-exactness guard for voice speed work: fixed text/emotion/seed -> sha256 of the generated samples.
Run ONLY via run1.sh. `python voice_audio_fingerprint.py check` compares with the stored baseline
(tools/_work/voice_audio_fingerprint.json); `... baseline` (re)writes it. No audio is played."""
import hashlib, json, os, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(GAME, 'engine', 'voice')); sys.path.insert(0, os.path.join(GAME, 'engine', 'voice', 'tts'))
os.chdir(GAME); os.environ.setdefault('CHARACTER', 'yuuka')
import numpy as np
t = time.perf_counter()
from tts_engine import TTSEngine
from emotion import EmotionVoice
eng = TTSEngine(); voice = EmotionVoice(eng)
print('engine load %.1fs' % eng.load_seconds)
LINES = [('先生、今日もお疲れさまです。', 'warm', 0.4, 1234), ('もう、また無駄遣いですか？', 'stern', 0.5, 99)]
out = []
for text, emo, k, seed in LINES:
    r = voice.say(text, emo, k, seed=seed)
    a = np.asarray(r.audio, dtype=np.float32)
    out.append({'text': text, 'samples': int(a.size), 'sha256': hashlib.sha256(a.tobytes()).hexdigest()})
path = os.path.join(GAME, 'tools', '_work', 'voice_audio_fingerprint.json')
if sys.argv[1:] == ['baseline']:
    json.dump(out, open(path, 'w'), indent=1); print('baseline written', [o['sha256'][:12] for o in out])
else:
    base = json.load(open(path)); ok = base == out
    print('BIT-IDENTICAL' if ok else 'MISMATCH', [o['sha256'][:12] for o in out], 'vs', [o['sha256'][:12] for o in base])
    sys.exit(0 if ok else 1)
