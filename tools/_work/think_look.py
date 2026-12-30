"""Real-window no-voice check: she THINKS for 8 s; screenshots + gaze log (is she alive, or staring blankly?)."""
import os
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
sys.argv = ['run.py', '--no-voice']
from PIL import Image
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer

win = Viewer(visible=True)
win.FPS = 30
win.ui._save = lambda _n, _d: None
t0 = time.monotonic()
log = []


def shot(name):
    win.switch_to()
    win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(os.path.join(GAME, 'images', name))


def start(_dt):
    win.ctrl.think()
    print('THINK start; intro', win.ctrl.intro, 'state', win.ctrl.state, 'face', win.ctrl.expr.face_layer())


def sample(_dt):
    if win.ctrl.state == 'THINKING':
        g = win.ctrl.gaze_target()
        log.append((round(time.monotonic() - t0, 1), None if g is None else (round(g[0]), round(g[1])), bool(win.ctrl.glance)))


def done(_dt):
    print('gaze samples (t, target, glancing):', log[::3])
    print('distinct targets:', len({x[1] for x in log}), 'glance fraction', round(sum(x[2] for x in log) / max(1, len(log)), 2))
    pyglet.app.exit()


state = {'t': None}


def watch(_dt):
    if state['t'] is None and not win.ctrl.intro:
        state['t'] = time.monotonic()
        start(0)
        for k, d in enumerate((1.5, 4.0, 7.0)):
            pyglet.clock.schedule_once(lambda _dt, k=k: shot(f'70{"abc"[k]}_thinking_{k + 1}.png'), d)
        pyglet.clock.schedule_once(done, 8.5)


pyglet.clock.schedule_interval(watch, 0.25)
pyglet.clock.schedule_interval(sample, 0.25)
pyglet.app.run()
