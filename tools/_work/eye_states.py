"""Her eyes in many states, cropped into one contact sheet, to look for a doubled iris. Real window, no voice, writes only
images/<prefix>_eyes.png. Run via run1.sh. SHOT_CHARACTER=yuuka_pajama  ZOOM=2.6 (optional)."""
import os
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
CH = os.environ.get('SHOT_CHARACTER', 'yuuka_pajama')
PREFIX = sys.argv[1] if len(sys.argv) > 1 else '95a'
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload', '--character', CH]
from PIL import Image, ImageDraw
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
from engine.behavior import controller as C

win = Viewer(visible=True)
win.FPS = 60
win.ui._save = lambda _n, _d: None
ctrl = win.ctrl
tiles = []
state = {'wait': 0}


def frames(n):
    for _ in range(n):
        win.on_update(1 / 60)
        win.on_draw()


def eye_box():
    sk = win.model.skel
    sx, sy, ox, oy = win.frame_view()
    ww, wh = win.get_size()
    pts = []
    for nm in ('L_eye_default', 'R_eye_default'):
        b = sk.find_bone(nm)
        if b is not None:
            pts.append(((b.world_x * sx + ox + 1) * ww / 2, (b.world_y * sy + oy + 1) * wh / 2))
    fw, fh = win.get_framebuffer_size()
    k = fw / ww
    cx = sum(p[0] for p in pts) / len(pts) * k
    cy = sum(p[1] for p in pts) / len(pts) * k
    half = max(abs(pts[0][0] - pts[1][0]) * k * 1.5, 150)
    return cx, cy, half, fw, fh


def tile(label):
    win.switch_to()
    win.on_draw()
    cx, cy, half, fw, fh = eye_box()
    im = Image.frombytes('RGBA', (fw, fh), win.ctx.screen.read(components=4)).transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB')
    x0, y0 = int(max(cx - half, 0)), int(max(fh - cy - half * 0.7, 0))
    crop = im.crop((x0, y0, int(min(cx + half, fw)), int(min(fh - cy + half * 0.7, fh)))).resize((420, 294))
    ImageDraw.Draw(crop).text((6, 4), label, fill=(255, 255, 0))
    tiles.append(crop)


def run():
    win.zoom = float(os.environ.get('ZOOM', '2.4'))
    frames(30)
    tile('idle')
    for name in sorted(C.EMOTIONS)[:int(os.environ.get('NEMO', '3'))]:
        ctrl.feel(name, 0.9, 2.0)
        frames(40)
        tile('feel ' + name)
        ctrl.calm()
        frames(50)
    ctrl.react('pat')
    frames(40)
    tile('pat')
    frames(60)
    tile('pat 1.7s')
    ctrl.react_end('pat')
    frames(30)
    tile('pat end')
    ctrl.react('poke', pos=(0, 0), level=1)
    frames(20)
    tile('poke 1')
    frames(40)
    ctrl.enter(C.THINKING)
    frames(40)
    tile('thinking')
    ctrl.enter(C.IDLE)
    frames(40)
    names = win.model.skel.data.animations
    for n in [x for x in sorted(names) if x.startswith('Talk_0') and x.endswith('_M')][:4]:
        a = n[:-1] + 'A'
        ctrl.play_clip([n] + ([a] if a in names else []))
        frames(150)
        tile(n)
    n = 3
    cols = 4
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new('RGB', (cols * 420, rows * 294))
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % cols) * 420, (i // cols) * 294))
    sheet.save(os.path.join(GAME, 'images', f'{PREFIX}_eyes.png'))
    print('saved', len(tiles), 'tiles')


def go(_dt):
    if ctrl.intro:
        return
    state['wait'] += 1
    if state['wait'] < 8:
        for _ in range(20):
            win.on_update(1 / 60)
        return
    pyglet.clock.unschedule(go)
    try:
        run()
    finally:
        pyglet.app.exit()


pyglet.clock.schedule_interval(go, 0.25)
pyglet.app.run()
