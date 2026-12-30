"""Full-window GelUI frame with the chat bar on, a hovered row and a pressed button. Run via run1.sh only."""
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
PREFIX = sys.argv[1] if len(sys.argv) > 1 else '57a_full'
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
ui = win.ui
DT = 1 / 60


def go(_dt):
    if win.ctrl.intro:
        return
    pyglet.clock.unschedule(go)
    import types
    win.llm = types.SimpleNamespace(connected=True, loading=False)      # only so the chat bar is drawn
    ui.field.text = 'hello'
    ui.drawer_open = True
    for _ in range(90):
        ui.update(DT, ui.status, ui.state, ui.info)
    ui.hover = 'send'
    ui.pressed = 'send'
    ui.jf.setdefault('send', [0, 0, 0, 0])
    for _ in range(4):
        ui.update(DT, ui.status, ui.state, ui.info)
    win.switch_to()
    import time as _t
    win.on_draw(); win.on_draw()
    win.ctx.finish()
    t0 = _t.perf_counter()
    for _ in range(30):
        win.on_draw()
    win.ctx.finish()
    on = (_t.perf_counter() - t0) / 30 * 1000
    gel, ui.gel = ui.gel, None                   # same frame with the glass switched off (flat fallback)
    for _ in range(3):
        win.on_draw()
    win.ctx.finish()
    t0 = _t.perf_counter()
    for _ in range(30):
        win.on_draw()
    win.ctx.finish()
    off = (_t.perf_counter() - t0) / 30 * 1000
    ui.gel = gel
    print('frame ms  glass on: %.1f   glass off: %.1f   (low-priority throttled run, relative only)' % (on, off))
    win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(os.path.join(GAME, 'images', f'{PREFIX}.png'))
    print('saved', PREFIX, 'bar', ui.r_bar)
    pyglet.app.exit()


pyglet.clock.schedule_interval(go, 0.25)
pyglet.clock.schedule_once(lambda _d: (print('timeout'), pyglet.app.exit()), 120)
pyglet.app.run()
