"""Toggle knobs during the fullscreen resize: knob centre vs its track, every frame, plus a crop. Run via run1.sh."""
import os, sys
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME); os.chdir(GAME)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from PIL import Image
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
import pyglet
from engine.app.main import Viewer
win = Viewer(visible=True); win.FPS = 30; ui = win.ui; ui._save = lambda _n, _d: None
st = {'n': 0, 'f': 0, 'worst': -1e9}
def step(_dt):
    if win.ctrl.intro: return
    st['n'] += 1
    if st['n'] == 5: ui.open_settings() if hasattr(ui, 'open_settings') else setattr(ui, 'modal_open', True)
    if st['n'] == 40: win.set_fullscreen(True)
    if 40 < st['n'] < 100:
        keys = [k for k in ui.an if k.startswith('tk01:')]
        for k in keys:
            t = ui.an[k][0]; st['worst'] = max(st['worst'], t - 1.0 if ui.settings.get(k[5:], True) else -t)
        if st['n'] in (42, 46, 52):
            win.switch_to(); win.on_draw(); w, h = win.get_framebuffer_size()
            Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4)).transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(f'images/97b_knob_f{st["n"]}.png')
    if st['n'] == 100:
        print('worst knob overshoot past its end (0..1 scale, 0.12 = clamp):', round(st['worst'], 3)); win.close(); pyglet.app.exit()
pyglet.clock.schedule_interval(step, 1 / 30)
pyglet.app.run()
