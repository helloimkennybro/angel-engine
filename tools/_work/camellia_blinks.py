"""Real window, Camellia (isolated data): how many FORCED blinks follow 12 pats, 12 state changes (listening/speaking) and 12 acknowledgements?
Counts calls to blink_now() (the scheduled idle blink is not counted).  Passes when it is a small fraction of the events."""
import os, sys
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
sys.path.insert(0, os.path.join(G, 'tools', '_work'))
import iso_env; iso_env.isolate('camellia', characters=False)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import main as M
from engine.rig import vtuber as V
win = M.Viewer(); m = win.model; c = m.ctrl
win.ui._save = lambda *_: None
if win.ctrl.intro: win.skip_intro()
forced = []
orig = m.blink.blink_now
m.blink.blink_now = lambda: (forced.append(1), orig())[1]
def run(sec):
    for _ in range(int(sec * 60)): win.on_update(1 / 60)
run(3)
def count(label, action, n=12):
    forced.clear()
    for _ in range(n):
        action(); run(2.5)
    print('%-34s %2d forced blinks after %d events' % (label, len(forced), n)); return len(forced)
hx, hy = win.model.screen_head() if hasattr(win.model, 'screen_head') else (win.width * 0.5, win.height * 0.7)
def pat():
    win.on_mouse_motion(hx, hy, 0, 0); run(0.2); win.on_mouse_press(hx, hy, 1, 0); run(1.3); win.on_mouse_release(hx, hy, 1, 0)
def state():
    c.enter(V.LISTENING); run(0.3); c.enter(V.SPEAKING); run(0.5); c.enter(V.IDLE)
a = count('pat (press, hold 1.3 s, release)', pat)
b = count('listening -> speaking -> idle', state)
d = count('acknowledge', c.acknowledge)
total = a + b + d
print('RESULT total forced blinks %d of 36 events' % total)
print('PASS' if total <= 12 else 'FAIL')
