"""Fullscreen toggle in the real main window: sizes at every stage and a screenshot of each. No voice, writes only
images/<prefix>_*.png. Run via run1.sh (display awake)."""
import ctypes
import os
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
PREFIX = sys.argv[1] if len(sys.argv) > 1 else '96a_fullscreen'
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from PIL import Image
import pyglet
from pyglet import gl
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer

win = Viewer(visible=True)
win.FPS = 30
ui = win.ui
ui._save = lambda _n, _d: None
t0 = {'t': None, 'stage': 0}


def info(tag):
    vp = (gl.GLint * 4)()
    gl.glGetIntegerv(gl.GL_VIEWPORT, vp)
    print(f'{tag:<22} size={win.get_size()} fb={win.get_framebuffer_size()} ratio={win.get_pixel_ratio()} '
          f'screen={tuple(win.ctx.screen.size)} ui={ui.w:.0f}x{ui.h:.0f} k={ui.k:.2f} gl_viewport={tuple(vp)} '
          f'full={win.fullscreen} gear={tuple(round(v) for v in ui.r_gear)} menu={tuple(round(v) for v in ui.r_menu)}')


def shot(name):
    win.switch_to()
    win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(os.path.join(GAME, 'images', f'{PREFIX}_{name}.png'))
    print('saved', name)


seen = []


def trace(_dt):
    if t0['stage'] >= 1:
        seen.append((round(time.monotonic() - t0['t'], 2), win.get_size(), win.get_framebuffer_size(), round(ui.w), round(ui.h),
                     tuple(round(v) for v in ui.r_gear), (round(ui.mw), round(ui.mh)), win.fullscreen))


def step(_dt):
    if win.ctrl.intro:
        return
    now = time.monotonic()
    if t0['t'] is None:
        t0['t'] = now
    s, since = t0['stage'], now - t0['t']
    if s == 0 and since > 1.5:
        ui.modal_open = True
        ui.modal_p = 1.0
        shot('settings_windowed')
        win._nswindow.toggleFullScreen_(None)      # the green button (macOS native fullscreen)
        t0['stage'], t0['t'] = 1, now
    elif s == 1 and since > 4.0:
        info('fullscreen (settings open)')
        shot('settings_fullscreen')
        win._nswindow.toggleFullScreen_(None)
        t0['stage'], t0['t'] = 2, now
    elif s == 2 and since > 4.0:
        info('windowed again')
        shot('settings_windowed_again')
        last = None
        for r in seen:
            if (r[1], r[3:5]) != last:
                print('  ', r)
                last = (r[1], r[3:5])
        pyglet.app.exit()


pyglet.clock.schedule_interval(trace, 1 / 60)
pyglet.clock.schedule_interval(step, 0.2)
pyglet.clock.schedule_once(lambda _d: (print('timeout'), pyglet.app.exit()), 40)
pyglet.app.run()
