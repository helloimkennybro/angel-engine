"""Lab: character error rate of each saved lab wav against its text, plus the take-to-take noise floor (base vs another seed).
Run via run1.sh after mask_probe.py. Same ASR the app's read-back check uses."""
import glob, os, re, sys
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(GAME, 'engine', 'voice')); sys.path.insert(0, os.path.join(GAME, 'engine', 'voice', 'tts'))
os.chdir(GAME)
import numpy as np
from scipy.io import wavfile
from verify import Verifier
TEXT = {1: '先生、今日もお疲れさまです。少し休憩しませんか？', 2: 'もう、また無駄遣いですか？ちゃんと領収書を見せてください。'}
v = Verifier()
for f in sorted(glob.glob(os.path.join(GAME, 'audio_samples', 'stream_lab', 'line*.wav'))):
    sr, a = wavfile.read(f); a = a.astype(np.float32) / 32768
    li = int(re.search(r'line(\d)', f).group(1))
    r = v.check(a, sr, TEXT[li])
    print('%-26s %s' % (os.path.basename(f), r if not isinstance(r, tuple) else tuple(round(x, 3) if isinstance(x, float) else x for x in r)), flush=True)
