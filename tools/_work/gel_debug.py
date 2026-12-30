"""Dump GelUI's resolved backdrop + blur textures to images/ (debug). Run via run1.sh only."""
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from PIL import Image
from pyglet import gl
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer

win = Viewer(visible=True)
win.FPS = 30
win.ui._save = lambda _n, _d: None


def dump(tex, name):
    im = Image.frombytes('RGBA', (tex.width, tex.height), tex.read())
    im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).save(os.path.join(GAME, 'images', name))
    px = im.getpixel((im.width // 4, im.height // 2))
    print(name, im.size, 'sample px', px)


def go(_dt):
    if win.ctrl.intro:
        return
    pyglet.clock.unschedule(go)
    win.switch_to()
    win.on_draw()                      # scene + ui drawn once
    g = win.ui.gel
    print('gel', g, 'screen size', win.ctx.screen.size, 'glo', getattr(win.ctx.screen.glo, 'value', None))
    c = win.ctx
    import ctypes

    def state(tag):
        v = (ctypes.c_int * 4)()
        gi = lambda e: (gl.glGetIntegerv(e, v), v[0])[1]
        draw, read = gi(gl.GL_DRAW_FRAMEBUFFER_BINDING), gi(gl.GL_READ_FRAMEBUFFER_BINDING)
        gl.glGetIntegerv(gl.GL_VIEWPORT, v); vp = tuple(v)
        gl.glGetIntegerv(gl.GL_SCISSOR_BOX, v); sc = tuple(v)
        en = {n: bool(gl.glIsEnabled(e)) for n, e in (('scissor', gl.GL_SCISSOR_TEST), ('blend', gl.GL_BLEND), ('depth', gl.GL_DEPTH_TEST), ('msaa', gl.GL_MULTISAMPLE))}
        db = gi(gl.GL_DRAW_BUFFER0) if hasattr(gl, 'GL_DRAW_BUFFER0') else None
        print(tag, 'draw/read fbo', draw, read, 'vp', vp, 'sc', sc, en, 'drawbuf', db, 'err', gl.glGetError())
    state('BEFORE')
    g.capture()
    state('AFTER ')
    dump(g.full, '52a_gel_full.png')
    dump(g.down[1][0], '52b_gel_down2.png')
    dump(g.blur, '52c_gel_blur.png')
    print('depth test enabled?', win.ctx.is_enabled(win.ctx.DEPTH_TEST))
    pyglet.app.exit()


pyglet.clock.schedule_interval(go, 0.25)
pyglet.clock.schedule_once(lambda _d: (print('timeout'), pyglet.app.exit()), 40)
pyglet.app.run()
