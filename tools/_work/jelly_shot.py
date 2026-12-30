"""Jelly states of the real UI, deterministic (steps the springs by hand): rest / hover / press / release-wobble.
Run via run1.sh only:  run1.sh python3 tools/_work/jelly_shot.py <prefix>   ->  images/<prefix>_sheet.png"""
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
PREFIX = sys.argv[1] if len(sys.argv) > 1 else '56a_jelly'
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


def step(n):
    for _ in range(n):
        ui._springs(DT)


def frame(crop):
    win.switch_to()
    win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    return im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').crop(crop)


def go(_dt):
    if win.ctrl.intro:
        return
    pyglet.clock.unschedule(go)
    ui.drawer_open = True
    for _ in range(90):                       # let the drawer travel and settle
        ui.update(DT, ui.status, ui.state, ui.info)
    frame((0, 0, 10, 10))
    crop = (0, 60, 700, 420)
    shots = []
    shots.append(('rest', frame(crop)))
    ui.hover = 'new'
    step(30); shots.append(('hover', frame(crop)))
    ui.pressed = 'new'; ui.jf['new'][3] += 7.0
    step(5); shots.append(('press', frame(crop)))
    ui.pressed = None
    step(7); shots.append(('release+7', frame(crop)))
    step(7); shots.append(('release+14', frame(crop)))
    step(40); shots.append(('settled', frame(crop)))
    print('new button scale samples (hover, press):', [round(v, 3) for v in ui.jf['new'][:4]])
    from PIL import ImageDraw
    rows = [im.crop((0, 100, 700, 205)) for _n, im in shots]          # the New chat button band
    sheet = Image.new('RGB', (700, len(rows) * 110), (255, 0, 255))
    d = ImageDraw.Draw(sheet)
    for i, ((n, _), im) in enumerate(zip(shots, rows)):
        sheet.paste(im, (0, i * 110))
        d.text((8, i * 110 + 4), n, fill=(255, 0, 0))
    sheet.save(os.path.join(GAME, 'images', f'{PREFIX}_sheet.png'))
    print('saved sheet', [n for n, _ in shots])
    pyglet.app.exit()


pyglet.clock.schedule_interval(go, 0.25)
pyglet.clock.schedule_once(lambda _d: (print('timeout'), pyglet.app.exit()), 120)
pyglet.app.run()
