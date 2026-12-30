"""Real window + real brain + real voice server, Camellia: she answers a typed message AND says it aloud, and a click on her chest is a chest touch.
Isolated data dir (the real llm.json copied in), played silent. Run: caffeinate -i run1.sh python3 -I tools/_work/camellia_chat_voice_e2e.py"""
import json, os, shutil, sys, tempfile, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
tmp = tempfile.mkdtemp(prefix='angel_chat_voice_')
os.environ['ANGEL_DATA_DIR'] = tmp
shutil.copy(os.path.join(GAME, 'data', 'llm.json'), os.path.join(tmp, 'llm.json'))
json.dump({'character': 'camellia', 'skip_intro': True, 'speak': True}, open(os.path.join(tmp, 'settings.json'), 'w'))
sys.argv = ['run.py']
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
while time.perf_counter() - T0 < 300 and not (win.voice is not None and win.voice.ready.is_set() and win.llm.connected and not win.llm.loading):
    if win.ctrl.intro: win.skip_intro()
    step(6)
check('voice ready and brain loaded', win.voice is not None and win.voice.ready.is_set() and win.llm.connected, '%.0f s; llm error %r' % (time.perf_counter() - T0, win.llm.error))
step(60)
n0 = len(played); t0 = time.perf_counter()
win.ui.field.set('こんにちは。今日はどんな気分？'); win.ui.send()
while time.perf_counter() - t0 < 150 and (win.llm.busy or len(played) == n0):
    step(6)
msgs = [m for m in (win.ui.cur or {}).get('messages', []) if m['who'] != 'you']
check('she wrote an answer', bool(msgs), (msgs[-1]['text'][:80] if msgs else 'llm error %r' % win.llm.error))
check('and said it aloud', len(played) > n0, '%d chunks, first after %.1f s' % (len(played) - n0, (played[n0][0] - t0) if len(played) > n0 else -1))
step(300)
# chest touch
m = win.model
sx, sy, ox, oy = win.frame_view(); w, h = win.get_size()
def screen_of(wx, wy): return (wx * sx + ox + 1) * w / 2, (wy * sy + oy + 1) * h / 2
cx, cy = m.head.cx + 0, m.head.cy - 405
check('the chest circles are a chest touch region', m.touch_region(cx - 88, cy) == 'chest' and m.touch_region(cx + 88, cy) == 'chest', m.touch_region(cx, cy))
check('the head is still the head', m.touch_region(m.head.cx, m.head.cy) == 'head')
check('far away is nothing', m.touch_region(m.head.cx + 900, cy) is None)
n1 = len(played); t1 = time.perf_counter()
x, y = screen_of(cx - 88, cy); win.on_mouse_motion(x, y, 0, 0); step(6)
pokes = 0
while time.perf_counter() - t1 < 90 and len(played) == n1 and pokes < 8:     # a line comes after a few touches, as with the head
    win.on_mouse_press(x, y, 1, 0); step(6); win.on_mouse_release(x, y, 1, 0); pokes += 1; step(60)
while time.perf_counter() - t1 < 90 and len(played) == n1: step(6)
check('chest pokes get a spoken line', len(played) > n1, ('%d pokes: ' % pokes + (played[n1][2] or '')[:60]) if len(played) > n1 else 'no audio after %d pokes' % pokes)
print('\n%d passed, %d failed' % (ok, bad)); win.voice.ask_quit() if win.voice else None; win.close(); sys.exit(1 if bad else 0)
