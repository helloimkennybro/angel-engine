"""Real-window no-voice screenshots of the UI: main view, drawer, settings. Run via run1.sh only.

    run1.sh python3 tools/_work/lecture_shot.py <prefix>      ->  images/<prefix>_main|drawer|settings.png
"""
import os
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
PREFIX = sys.argv[1] if len(sys.argv) > 1 else '51a_ui'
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


def shot(name):
    win.switch_to()
    win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(os.path.join(GAME, 'images', f'{PREFIX}_{name}.png'))
    print('saved', name)


state = {'t': None}


def watch(_dt):
    if state['t'] is None and not win.ctrl.intro:
        state['t'] = time.monotonic()
        pyglet.clock.schedule_once(lambda _d: shot('main'), 1.0)
        pyglet.clock.schedule_once(lambda _d: setattr(win.ui, 'drawer_open', True), 1.5)
        pyglet.clock.schedule_once(lambda _d: shot('drawer'), 3.0)
        pyglet.clock.schedule_once(lambda _d: (setattr(win.ui, 'drawer_open', False), setattr(win.ui, 'modal_open', True)), 3.5)
        pyglet.clock.schedule_once(lambda _d: setattr(win.ui, 'section', 'Voice & Mic'), 4.0)
        pyglet.clock.schedule_once(lambda _d: shot('settings'), 5.5)
        pyglet.clock.schedule_once(lambda _d: pyglet.app.exit(), 6.1)


pyglet.clock.schedule_interval(watch, 0.25)
pyglet.clock.schedule_once(lambda _d: (print("timeout"), pyglet.app.exit()), 120)
pyglet.app.run()
