"""Real window, Camellia: face and shoulder crops (2x) while she looks right / left / up / down and blinks, to spot clipping."""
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
m = win.model; c = m.ctrl
def run(sec):
    for _ in range(int(sec * 60)): win.on_update(1 / 60)
def snap(label, box, size):
    win._sync_viewport(); win.on_draw()
    im = arcade.get_image().convert('RGB').crop(box).resize(size, Image.LANCZOS)
    ImageDraw.Draw(im).text((6, 5), label, fill=(200, 0, 0)); return im
run(1.0); rows = []
for label, pos in (('centre', (0.0, 760.0)), ('RIGHT', (900.0, 300.0)), ('LEFT', (-900.0, 300.0)), ('UP', (0.0, 1500.0)), ('DOWN', (0.0, -300.0))):
    c.cursor(pos); run(1.2)
    rows.append((snap(label + ' face', (1060, 300, 1500, 560), (660, 390)), snap(label + ' shoulders', (1020, 500, 1540, 900), (520, 400))))
sheet = Image.new('RGB', (660 + 520, 400 * len(rows)), (255, 255, 255))
for k, (a, b) in enumerate(rows): sheet.paste(a, (0, k * 400)); sheet.paste(b, (660, k * 400))
sheet.save(out); print('saved', out, sheet.size)
win.close()
