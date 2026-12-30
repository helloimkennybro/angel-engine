"""Bisect which GelUI step hides later layers: full / capture-only / nothing. Run via run1.sh only."""
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from PIL import Image
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer

win = Viewer(visible=True)
win.FPS = 30
win.ui._save = lambda _n, _d: None
g = win.ui.gel
real_capture, real_draw = g.capture, g.draw
state = {'step': 0}


def snap(name):
    win.switch_to()
    win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    im = im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB')
    im.crop((0, 0, 700, 500)).save(os.path.join(GAME, 'images', name))
    print('saved', name)


def go(_dt):
    if win.ctrl.intro:
        return
    pyglet.clock.unschedule(go)
    win.ui.drawer_open = True
    pyglet.clock.schedule_once(step, 2.0)


def step(_dt):
    k = state['step']
    if k == 0:
        snap('52d_full.png')
        g.draw = lambda *a, **k: None
        snap('52e_capture_only.png')
        g.capture = lambda: None
        snap('52f_nothing.png')
        pyglet.app.exit()


pyglet.clock.schedule_interval(go, 0.25)
pyglet.clock.schedule_once(lambda _d: (print('timeout'), pyglet.app.exit()), 40)
pyglet.app.run()
