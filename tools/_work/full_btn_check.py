"""The top-right fullscreen button: hit-test at its centre, click, fullscreen flips and flips back. Run via run1.sh."""
import os, sys
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME); os.chdir(GAME)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
import pyglet
from engine.app.main import Viewer
win = Viewer(visible=True); win.FPS = 30; ui = win.ui; ui._save = lambda _n, _d: None
st = {'n': 0}
def step(_dt):
    if win.ctrl.intro: return
    st['n'] += 1
    r = ui.r_full; x, y = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
    if st['n'] == 5:
        print('PASS' if ui.target(x, y)[0] == 'full' else 'FAIL', 'hit-test at the button centre ->', ui.target(x, y)[0])
        ui.click('full', x)
    if st['n'] == 30:
        print('PASS' if win.fullscreen else 'FAIL', 'click enters fullscreen:', win.fullscreen)
        ui.click('full', x)
    if st['n'] == 60:
        print('PASS' if not win.fullscreen else 'FAIL', 'second click leaves it:', win.fullscreen)
        pyglet.app.exit()
pyglet.clock.schedule_interval(step, 1 / 30)
pyglet.app.run()
