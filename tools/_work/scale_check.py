"""Interface size and text size in the real main window (no voice, no brain). Run via run1.sh only.

SAFE BY CONSTRUCTION: it writes data/ui_params.json itself, so it refuses to run when that file already exists (your own
look), and it removes only the file it wrote."""
import os
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import json
import arcade
from PIL import Image
import pyglet
from engine import safe_io
from engine.app import ui_params
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer

win = Viewer(visible=True)
win.FPS = 30
ui = win.ui
ui._save = lambda _n, _d: None
res = []
state = {'wait': 0}


def ok(name, cond, extra=''):
    res.append(bool(cond))
    print(('PASS ' if cond else 'FAIL ') + name + (('  ' + str(extra)) if extra != '' else ''))


def shot(name):
    win.switch_to()
    for _ in range(3):
        win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(os.path.join(GAME, 'images', f'{name}.png'))
    print('saved', name)


def frames(n=4):
    for _ in range(n):
        win.on_update(1 / 60)
        win.on_draw()


def set_look(scale, font):
    safe_io.write_text(ui_params.PATH, json.dumps({'ui_scale': scale, 'font_scale': font}))
    for _ in range(40):                                   # the file is read at most twice a second
        time.sleep(0.05)
        frames(1)
        if abs(ui.scale - scale) < 1e-9:
            break
    frames(30)                                            # (panels settle)


def press_at(name):
    """Click a control by its rectangle in canvas points, converted to window points the way the mouse reports them."""
    rect = next(r for r, n, _ in reversed(ui.hits) if n == name)
    cx, cy = (rect[0] + rect[2]) / 2 * ui.scale, (rect[1] + rect[3]) / 2 * ui.scale
    ui.on_mouse_motion(cx, cy)
    took = ui.on_mouse_press(cx, cy, arcade.MOUSE_BUTTON_LEFT)
    ui.on_mouse_release(cx, cy)
    return took


def run():
    if os.path.exists(ui_params.PATH):
        print('REFUSING TO RUN: data/ui_params.json is your own look; this test would delete it.')
        print('RESULT 0 pass 1 fail')
        pyglet.app.exit()
        return
    try:
        frames(20)
        ok('default size is 1.0', ui.scale == 1.0 and ui.w == win.get_size()[0])
        ui.add('user', 'おはよう、ユウカ')
        ui.add('assistant', '[warm 0.4]\nおはようございます、先生。今日の書類、もう確認しましたか？\nGood morning, Sensei. Have you checked today\'s paperwork yet?')
        ui.add('user', 'まだだよ。手伝ってくれる？')
        frames(10)
        label0 = ui.tx(('probe',), 'Hello', 12.5).label if hasattr(ui, 'tx') else None
        px0 = label0.font_size if label0 is not None else None

        set_look(1.4, 1.2)
        ratio = win.get_pixel_ratio()
        ok('interface size 1.4 reaches the UI', abs(ui.scale - 1.4) < 1e-9, ui.scale)
        ok('the canvas is the window divided by it', abs(ui.w - win.get_size()[0] / 1.4) < 1e-6 and abs(ui.h - win.get_size()[1] / 1.4) < 1e-6,
           (ui.w, win.get_size()))
        ok('pixel density follows', abs(ui.k - ratio * 1.4) < 1e-9, ui.k)
        if px0 is not None:
            label1 = ui.tx(('probe',), 'Hello', 12.5).label
            ok('text is bigger by size times text size', abs(label1.font_size - px0 * 1.4 * 1.2 / 1.0) < 0.05 * px0, (px0, label1.font_size))
        shot('92a_scale_main')
        ok('a click where the gear is draws it (window points / scale)', press_at('gear') and (ui.modal_open or ui.modal_p > 0))
        frames(40)
        shot('92b_scale_settings')
        ui.modal_open = False
        frames(40)
        ok('the menu button works too', press_at('menu'))
        frames(50)
        shot('92c_scale_drawer')
        ok('the drawer opened', ui.drawer_open)
        ui.drawer_open = False
        frames(40)

        set_look(0.85, 0.9)
        ok('a smaller interface also works', abs(ui.scale - 0.85) < 1e-9 and abs(ui.w - win.get_size()[0] / 0.85) < 1e-6)
        ok('and a click still lands (menu)', press_at('menu'))
        frames(50)
        shot('92d_small_drawer')
        ui.drawer_open = False
    finally:
        if os.path.exists(ui_params.PATH):
            os.remove(ui_params.PATH)
        frames(5)
    ok('cleanup removed the file it wrote', not os.path.exists(ui_params.PATH))
    print('RESULT', sum(res), 'pass', len(res) - sum(res), 'fail')
    pyglet.app.exit()


def go(_dt):
    if win.ctrl.intro:
        return
    state['wait'] += 1
    if state['wait'] < 10:
        for _ in range(10):
            win.on_update(1 / 60)
        return
    pyglet.clock.unschedule(go)
    run()


pyglet.clock.schedule_interval(go, 0.25)
pyglet.app.run()
