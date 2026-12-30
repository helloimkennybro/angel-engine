"""Glass lab: draw test panels with different parameters over her face and save one sheet. Run via run1.sh only."""
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import json
from PIL import Image
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer

VARIANTS = json.loads(os.environ.get('GEL_VARIANTS', '[{}]'))
OUT = os.environ.get('GEL_OUT', '54a_lab.png')
win = Viewer(visible=True)
win.FPS = 30
win.ui._save = lambda _n, _d: None
g = win.ui.gel
RECT = (880, 330, 1580, 1080)


def shot(kw):
    win.switch_to()
    win.on_draw()
    g.capture()
    base = dict(rad=90, tint=(255, 255, 255, 0.14))
    base.update({k: (tuple(v) if k == 'tint' else v) for k, v in kw.items()})
    g.draw(RECT, **base)
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    return im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').crop((780, 230, 1680, 1180))


def go(_dt):
    if win.ctrl.intro:
        return
    pyglet.clock.unschedule(go)
    from pyglet import gl
    print('FRAMEBUFFER_SRGB enabled:', bool(gl.glIsEnabled(gl.GL_FRAMEBUFFER_SRGB)))
    ims = [shot(v) for v in VARIANTS]
    sheet = Image.new('RGB', (len(ims) * 910, ims[0].height), (255, 0, 255))
    for i, im in enumerate(ims):
        sheet.paste(im, (i * 910, 0))
    sheet.resize((sheet.width * 2 // 5, sheet.height * 2 // 5)).save(os.path.join(GAME, 'images', OUT))
    print('saved', OUT)
    pyglet.app.exit()


pyglet.clock.schedule_interval(go, 0.25)
pyglet.clock.schedule_once(lambda _d: (print('timeout'), pyglet.app.exit()), 40)
pyglet.app.run()
