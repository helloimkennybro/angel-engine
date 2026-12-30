"""Bisect inside Gel.capture(): blit only / passes only / full + forced rebind. Run via run1.sh only."""
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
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
win.ui._save = lambda _n, _d: None
g = win.ui.gel
ctx = win.ctx
g.draw = lambda *a, **k: None


def blit():
    w, h = ctx.screen.size
    g._ensure(w, h)
    src = getattr(ctx.screen.glo, 'value', 0)
    gl.glBindFramebuffer(gl.GL_READ_FRAMEBUFFER, src)
    gl.glBindFramebuffer(gl.GL_DRAW_FRAMEBUFFER, g.fbo_full.glo.value)
    gl.glReadBuffer(gl.GL_BACK)
    gl.glBlitFramebuffer(0, 0, w, h, 0, 0, w, h, gl.GL_COLOR_BUFFER_BIT, gl.GL_NEAREST)


def passes():
    w, h = ctx.screen.size
    g._ensure(w, h)
    ctx.disable(ctx.BLEND)
    src = (g.full, None)
    for lvl in g.down:
        g._pass(g.p_down, src, lvl)
        src = lvl
    g._pass(g.p_up, g.down[-1], g.up[0])
    g._pass(g.p_up, g.up[0], g.up[1])
    ctx.screen.use()
    ctx.enable(ctx.BLEND)


VARIANTS = {
    'A_blit_only': lambda: (blit(), ctx.screen.use(force=True)),
    'B_passes_only': passes,
    'C_blit_rebind': lambda: (blit(), ctx.screen.use(force=True)),
    'D_blit_passes_force': lambda: (blit(), passes(), ctx.screen.use(force=True)),
}


def snap(name):
    win.switch_to()
    win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    return im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').crop((0, 0, 700, 500))


def go(_dt):
    if win.ctrl.intro:
        return
    pyglet.clock.unschedule(go)
    win.ui.drawer_open = True
    pyglet.clock.schedule_once(run, 2.0)


def run(_dt):
    ims = []
    for name, fn in VARIANTS.items():
        g.capture = fn
        ims.append(snap(name))
        print('done', name)
    sheet = Image.new('RGB', (len(ims) * 710, 500), (255, 0, 255))
    for i, im in enumerate(ims):
        sheet.paste(im, (i * 710, 0))
    sheet.resize((sheet.width // 3, sheet.height // 3)).save(os.path.join(GAME, 'images', '52h_bisect2.png'))
    pyglet.app.exit()


pyglet.clock.schedule_interval(go, 0.25)
pyglet.clock.schedule_once(lambda _d: (print('timeout'), pyglet.app.exit()), 40)
pyglet.app.run()
