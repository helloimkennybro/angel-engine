"""Real window, Camellia: a pat in the real controller path. Face crops at 0, .1, .25, .5, 1.2 s after the pat starts, and at .15, .4, .9, 1.6 s after it ends."""
import os, sys
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ.setdefault('CHARACTER', 'camellia'); sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
import arcade
from PIL import Image, ImageDraw
out = sys.argv[1]
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None        # nothing a test does may be written to the user's data
win = M.Viewer(visible=True)
if win.ui is not None: win.ui._save = lambda _n, _d: None
m = win.model; c = m.ctrl; cm = m.cm
for _ in range(180): win.on_update(1 / 60)
m.blink.enabled = False
def snap(label):
    win._sync_viewport(); win.on_draw()
    im = arcade.get_image().convert('RGB').crop((1000, 120, 1560, 560)).resize((420, 330), Image.LANCZOS)
    ImageDraw.Draw(im).text((6, 5), label, fill=(200, 0, 0)); return im
tiles = []; t = 0.0
def advance(to):
    global t
    for _ in range(int(round((to - t) * 60))): win.on_update(1 / 60)
    t = to
c.react('pat')
for s in (0.0, 0.1, 0.25, 0.5, 1.2): advance(s); tiles.append(snap('pat +%.2fs  eyes %.2f' % (s, cm.get('ParamEyeLOpen'))))
c.react_end('pat'); t = 0.0
m.blink.enabled = True
for s in (0.15, 0.4, 0.9, 1.6): advance(s); tiles.append(snap('release +%.2fs eyes %.2f' % (s, cm.get('ParamEyeLOpen'))))
sheet = Image.new('RGB', (420 * 3, 330 * 3), (255, 0, 255))
for k, im in enumerate(tiles): sheet.paste(im, ((k % 3) * 420, (k // 3) * 330))
sheet.save(out); print('saved', out)
win.close()
