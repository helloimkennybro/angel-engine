"""Real window, no voice: each emotion shown on the face for ~1.3 s; one contact sheet (labelled) saved to images/.
   CHARACTER=yuuka python3 tools/_work/emotion_sheet.py <tag> [emotion ...]      (run via run1.sh; caffeinate -u -t 5 first)"""
import os, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME); os.chdir(GAME)
TAG = sys.argv[1] if len(sys.argv) > 1 else 'x'
EMOS = sys.argv[2:] or ['neutral', 'happy', 'embarrassed', 'surprised', 'stern', 'sad', 'playful', 'skeptical', 'concerned', 'shy', 'frustrated', 'confident']
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload', '--no-assets']
from PIL import Image, ImageDraw
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(visible=True); win.FPS = 30
win.ui._save = lambda _n, _d: None
cid = os.environ.get('CHARACTER', 'yuuka')
frames, st = [], {'t0': None}
CROP = (.33, .06, .65, .46) if cid == 'camellia' else (.16, .02, .66, .62)

def grab():
    win.switch_to(); win.on_draw()
    w, h = win.get_framebuffer_size()
    return Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4)).transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB')

def show(name):
    if name.startswith('exp:'):                                   # one expression file at full weight (Live2D)
        win.model.expressions.clear(); win.model.expressions.set(name[4:], True, 1.0)
        pyglet.clock.schedule_once(lambda _d: snap(name), 1.0); return
    try:
        win.ctrl.feel(name, 0.9, hold=2.0, source='sheet')       # Live2D controller
    except TypeError:
        win.ctrl.feel(name, 0.9, hold=2.0)                       # Spine controller
    pyglet.clock.schedule_once(lambda _d: snap(name), 1.3)

def snap(name):
    im = grab(); w, h = im.size
    box = (int(w * CROP[0]), int(h * CROP[1]), int(w * CROP[2]), int(h * CROP[3]))
    f = im.crop(box); f = f.resize((480, int(480 * f.size[1] / f.size[0])))
    frames.append((name, f))

def done(_dt):
    cols = 3; rows = (len(frames) + cols - 1) // cols; fh = max(f.size[1] for _, f in frames)
    sheet = Image.new('RGB', (480 * cols, fh * rows)); d = ImageDraw.Draw(sheet)
    for i, (n, f) in enumerate(frames):
        sheet.paste(f, ((i % cols) * 480, (i // cols) * fh)); d.text(((i % cols) * 480 + 8, (i // cols) * fh + 6), n, fill=(255, 40, 40))
    out = os.path.join(GAME, 'images', '190_emotions_%s_%s.png' % (cid, TAG)); sheet.save(out); print('saved', out); pyglet.app.exit()

def watch(_dt):
    if st['t0'] is None and not win.ctrl.intro:
        st['t0'] = time.monotonic()
        for k, n in enumerate(EMOS): pyglet.clock.schedule_once(lambda _d, n=n: show(n), 0.5 + k * 1.5)
        pyglet.clock.schedule_once(done, 0.5 + len(EMOS) * 1.5 + 1.0)
pyglet.clock.schedule_interval(watch, 0.1)
pyglet.app.run()
