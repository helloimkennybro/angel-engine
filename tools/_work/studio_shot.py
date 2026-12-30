"""Studio window: one screenshot per tab (images/<prefix>_<tab>.png). Run via run1.sh only."""
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
PREFIX = sys.argv[1] if len(sys.argv) > 1 else '60a_studio'
ONLY = sys.argv[2].split(',') if len(sys.argv) > 2 else None
sys.argv = ['run.py', '--studio', '--no-voice', '--no-llm-autoload', '--character', os.environ.get('SHOT_CHARACTER', 'yuuka')]
from PIL import Image
import pyglet
from engine.app.main import Viewer

win = Viewer(visible=True)
win.FPS = 30
ui = win.ui
DT = 1 / 60
STEPS = [('Visual', 'edit'), ('Visual', 'test'), ('Reactions', None), ('Animations', None), ('Tuning', None),
         ('JSON', None)]
state = {'i': 0, 'wait': 0}


def snap(name):
    win.switch_to()
    for _ in range(3):
        win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(os.path.join(GAME, 'images', f'{PREFIX}_{name}.png'))
    print('saved', name)


def go(_dt):
    if win.ctrl.intro:
        return
    state['wait'] += 1
    if state['wait'] < 12:                            # let the opening settle into idle
        for _ in range(10):
            win.on_update(DT)
        return
    i = state['i']
    if i >= len(STEPS):
        pyglet.app.exit()
        return
    tab, mode = STEPS[i]
    state['i'] += 1
    if ONLY and tab not in ONLY and f'{tab}-{mode}' not in ONLY:
        return
    ui.open_tab(tab)
    if mode:
        ui.mode = mode
    if tab == 'Visual' and mode == 'edit':
        ui.sel = ('chest', 0)
    for _ in range(6):
        win.on_update(DT)
    snap(f'{tab}{"-" + mode if mode else ""}')


pyglet.clock.schedule_interval(go, 0.25)
pyglet.clock.schedule_once(lambda _d: (print('timeout'), pyglet.app.exit()), 150)
pyglet.app.run()
