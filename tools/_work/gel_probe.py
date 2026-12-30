"""Numeric probe: captured texture vs screen before/after a neutral glass draw. Run via run1.sh only."""
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
import engine.app.gel as G
MODE = os.environ.get('GEL_MODE', '')
if MODE == 'sharp':
    G.GLASS = G.GLASS.replace('    vec3 blur = texture', '    f = vec4(sharp, 1.0); return;\n    vec3 blur = texture', 1)
elif MODE == 'blur':
    G.GLASS = G.GLASS.replace('    vec3 body = mix(sharp, blur, k);', '    f = vec4(blur, 1.0); return;\n    vec3 body = mix(sharp, blur, k);', 1)
elif MODE == 'body':
    G.GLASS = G.GLASS.replace('    float lum = dot(body', '    f = vec4(body, 1.0); return;\n    float lum = dot(body', 1)
from engine.app.main import Viewer

win = Viewer(visible=True)
win.FPS = 30
win.ui._save = lambda _n, _d: None
g = win.ui.gel
PTS = [(1200, 720), (1000, 900), (1400, 500), (1500, 900)]


def px_screen(x, y):
    return tuple(win.ctx.screen.read(viewport=(x, y, 1, 1), components=4))


def px_tex(tex, x, y):
    data = tex.read()
    i = (y * tex.width + x) * 4
    return tuple(data[i:i + 4])


def go(_dt):
    if win.ctrl.intro:
        return
    pyglet.clock.unschedule(go)
    for rnd in range(2):
        win.switch_to()
        win.on_draw()
        before = [px_screen(*p) for p in PTS]
        g.capture()
        tex = [px_tex(g.full, *p) for p in PTS]
        g.draw((880, 330, 1580, 1080), rad=90, tint=(255, 255, 255, 0.0), alpha=1.0, edge=34.0, refract=0.0,
               disp=0.0, shadow=0.0, frost=0.0)
        after = [px_screen(*p) for p in PTS]
        print('round', rnd)
        for p, b, t, a in zip(PTS, before, tex, after):
            print('  ', p, 'screen-before', b, 'captured', t, 'screen-after-glass', a)
    pyglet.app.exit()


pyglet.clock.schedule_interval(go, 0.25)
pyglet.clock.schedule_once(lambda _d: (print('timeout'), pyglet.app.exit()), 40)
pyglet.app.run()
