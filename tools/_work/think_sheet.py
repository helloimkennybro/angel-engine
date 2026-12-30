"""Real-window, no voice: she THINKS for 12 s; a contact sheet of 12 face crops (one per second) + the gaze log.
   python3 tools/_work/think_sheet.py <tag>      (character from $CHARACTER, default yuuka)"""
import os, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME); os.chdir(GAME)
TAG = sys.argv[1] if len(sys.argv) > 1 else 'x'
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload', '--no-assets']
from PIL import Image, ImageDraw
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(visible=True); win.FPS = 30
win.ui._save = lambda _n, _d: None
frames, log, st = [], [], {'t0': None}

def grab():
    win.switch_to(); win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4)).transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB')
    return im

def sample(_dt):
    if st['t0'] is None: return
    g = win.ctrl.gaze_target()
    log.append((round(time.monotonic() - st['t0'], 1), None if g is None else (round(g[0]), round(g[1])), bool(win.ctrl.glance)))

def shot(k):
    im = grab(); w, h = im.size
    frames.append(im.crop((int(w * .16), int(h * .02), int(w * .66), int(h * .62))).resize((420, 300)))

def done(_dt):
    cols = 4; rows = (len(frames) + cols - 1) // cols
    sheet = Image.new('RGB', (420 * cols, 300 * rows)); d = ImageDraw.Draw(sheet)
    for i, f in enumerate(frames):
        sheet.paste(f, ((i % cols) * 420, (i // cols) * 300)); d.text(((i % cols) * 420 + 8, (i // cols) * 300 + 6), '%d s' % i, fill=(255, 255, 0))
    out = os.path.join(GAME, 'images', '180_think_%s_%s.png' % (os.environ.get('CHARACTER', 'yuuka'), TAG)); sheet.save(out)
    aside = [x for x in log if x[2]]
    print('saved', out); print('glancing %.0f%% of the time; longest look-aside %.1f s' % (100 * len(aside) / max(1, len(log)), 0))
    print('targets:', sorted({x[1] for x in log if x[1]}, key=lambda p: p[0])[:8])
    pyglet.app.exit()

def watch(_dt):
    if st['t0'] is None and not win.ctrl.intro:
        st['t0'] = time.monotonic(); win.ctrl.think()
        for k in range(12): pyglet.clock.schedule_once(lambda _d, k=k: shot(k), 0.4 + k * 1.0)
        pyglet.clock.schedule_once(done, 13.0)
pyglet.clock.schedule_interval(watch, 0.1); pyglet.clock.schedule_interval(sample, 0.1)
pyglet.app.run()
