"""Real window + the real voice server, Camellia: a headpat through the real mouse path, does she SAY her touch line aloud (voiced, with its emotion)?
Isolated data dir, played silent. Run: caffeinate -i run1.sh python3 -I tools/_work/camellia_touch_voice.py"""
import json, os, sys, tempfile, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
tmp = os.path.join(tempfile.gettempdir(), 'angel_touch_voice'); os.makedirs(tmp, exist_ok=True)
os.environ['ANGEL_DATA_DIR'] = tmp
json.dump({'character': 'camellia', 'skip_intro': True}, open(os.path.join(tmp, 'settings.json'), 'w'))
sys.argv = ['run.py', '--no-llm-autoload']
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(visible=True)
win.ui._save = lambda _n, _d: None
ok = bad = 0
def check(name, cond, extra=''):
    global ok, bad
    ok += 1 if cond else 0; bad += 0 if cond else 1
    print(('PASS ' if cond else 'FAIL ') + name + ((' ' + str(extra)) if extra else ''), flush=True)
played = []
orig = win.ctrl.play_audio
def spy(name, transcript=None, **kw):
    played.append((time.perf_counter(), name, transcript, kw.get('feel'))); return orig(name, transcript, **kw)
win.ctrl.play_audio = spy
T0 = time.perf_counter()
def step(n=1):
    for _ in range(n): win.on_update(1 / 60); time.sleep(1 / 120)
while time.perf_counter() - T0 < 240 and not (win.voice is not None and win.voice.ready.is_set()):
    if win.ctrl.intro: win.skip_intro()
    step(6)
check('the voice is ready', win.voice is not None and win.voice.ready.is_set(), '%.0f s' % (time.perf_counter() - T0))
step(120)
m = win.model
def screen_of(wx, wy):
    sx, sy, ox, oy = win.frame_view(); w, h = win.get_size()
    return (wx * sx + ox + 1) * w / 2, (wy * sy + oy + 1) * h / 2
def pat(seconds):
    x, y = screen_of(m.head.cx, m.head.cy)
    win.on_mouse_motion(x, y, 0, 0); step(6)
    win.on_mouse_press(x, y, 1, 0); step(int(seconds * 60)); win.on_mouse_release(x, y, 1, 0)
for label, secs in (('a short pat', 0.8), ('a long pat', 3.0)):
    n0 = len(played); t0 = time.perf_counter(); pat(secs)
    while time.perf_counter() - t0 < 70 and len(played) == n0: step(6)
    got = played[n0:]
    check('%s: she says a line aloud' % label, bool(got), (got[0][2] or '')[:70] if got else 'no audio')
    step(240)
    print('   level reached:', win.ctrl.pat_level, 'lines now:', [g[2][:40] if g[2] else g[1] for g in got][:2], flush=True)
print('\n%d passed, %d failed' % (ok, bad)); win.voice.ask_quit() if win.voice else None; win.close(); sys.exit(1 if bad else 0)
