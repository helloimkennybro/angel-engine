"""While the brain writes (THINKING): she still tracks the pointer and still takes a pat, and no touch line is ever said (none kept for later).
Headless logic part + real-window part for each character.  usage: thinking_touch_test.py [character ...]"""
import os, sys, time
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
sys.path.insert(0, os.path.join(G, 'tools', '_work'))
ok = fail = 0
def check(n, c, extra=''):
    global ok, fail
    ok += bool(c); fail += (not c); print(('PASS ' if c else 'FAIL ') + n + ((' ' + str(extra)) if extra else ''), flush=True)
chars = [a for a in sys.argv[1:] if not a.startswith('-')] or ['yuuka']
character = chars[0]
import iso_env; iso_env.isolate(character, characters=False)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import arcade
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import main as M
from engine.behavior import touch as T
# ---- 2. the real window
win = M.Viewer(); win.ui._save = lambda *_: None
if win.ctrl.intro: win.skip_intro()
# ---- 1. the logic: lines are dropped while generating, and not kept for later
lg = T.TouchLogic(seed=3, now=0.0)
lg.handle(['status', 0.0, True, False, True])
said = []
t = 0.0
def press_head(logic, t):
    logic.handle(['press', t, 'head', (0.0, 0.0), (0.0, 0.0)]); logic.handle(['release', t + 0.1])
try:
    t = 0.0
    for i in range(30):
        t += 0.4; press_head(lg, t); said += [o for o in lg.take() if o[0] == 'say']
    check('logic: 30 pats while the brain writes say nothing', not said, said[:1])
    lg.handle(['status', t + 0.1, False, False, False])
    t += 40.0
    for i in range(12):
        t += 0.6; press_head(lg, t); said += [o for o in lg.take() if o[0] == 'say']
    check('logic: lines come back after the reply (nothing was lost for good)', bool(said))
except Exception as e:
    check('logic part ran (press signature may differ)', False, repr(e)[:150])
c = win.ctrl
def frames(n):
    for _ in range(n): win.on_update(1 / 60); win.on_draw()
frames(120)
w, h = win.get_size()
cur = (int(w * 0.8), int(h * 0.3))
win.on_mouse_motion(*cur, 0, 0); frames(60)
c.think(); frames(30)
check('she is THINKING', c.state == 'THINKING', c.state)
sk = win.to_skeleton(*cur)
tgt = c.gaze_target()
glance = c.glance is not None
check('while thinking her gaze target is the pointer (or a short glance)', glance or (tgt is not None and abs(tgt[0] - sk[0]) < 5 and abs(tgt[1] - sk[1]) < 5), (tgt, sk))
pts = [(x, y) for x in range(0, w, 8) for y in range(0, h, 8) if win.model.touch_region(*win.to_skeleton(x, y)) == 'head' and win.ui.target(x, y)[0] is None]
px, py = pts[len(pts) // 2]
heard = []
orig_say = win.touch_line
win.touch_line = lambda line: (heard.append(line), orig_say(line))[1]
win.on_mouse_motion(px, py, 0, 0); frames(10)
win.on_mouse_press(px, py, arcade.MOUSE_BUTTON_LEFT, 0)
t0 = time.perf_counter(); seen = False
while time.perf_counter() - t0 < 1.5:
    frames(3)
    if c.patting or c.state == 'REACTING':
        seen = True; break
check('a pat while she thinks is taken (her hand / reaction starts)', seen, (c.state, c.patting))
for i in range(25):
    win.on_mouse_release(px, py, arcade.MOUSE_BUTTON_LEFT, 0); frames(8)
    win.on_mouse_press(px, py, arcade.MOUSE_BUTTON_LEFT, 0); frames(8)
win.on_mouse_release(px, py, arcade.MOUSE_BUTTON_LEFT, 0); frames(30)
check('25 pats during generation: not one touch line asked for', not heard, heard[:1])
check('and she is still thinking when nothing ended it', c.state in ('THINKING', 'REACTING'), c.state)
print('RESULT %d passed, %d failed' % (ok, fail))
sys.exit(1 if fail else 0)
