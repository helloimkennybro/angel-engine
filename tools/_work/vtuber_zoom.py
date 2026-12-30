"""Real window, Camellia: put the cursor at LEFT, then save nearest-neighbour zooms of chosen window boxes. Usage: vtuber_zoom.py out.png x0,y0,x1,y1 [...]"""
import os, sys
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ.setdefault('CHARACTER', 'camellia'); sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
import arcade
from PIL import Image
out = sys.argv[1]; boxes = [tuple(map(int, a.split(','))) for a in sys.argv[2:] if ',' in a]
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None        # nothing a test does may be written to the user's data
win = M.Viewer(visible=True)
if win.ui is not None: win.ui._save = lambda _n, _d: None
c = win.model.ctrl; c.cursor((-900.0, 300.0))
for _ in range(80): win.on_update(1 / 60)
win._sync_viewport(); win.on_draw(); full = arcade.get_image().convert('RGB')
tiles = [full.crop(b).resize(((b[2] - b[0]) * 6, (b[3] - b[1]) * 6), Image.NEAREST) for b in boxes]
sheet = Image.new('RGB', (sum(t.width for t in tiles) + 10 * len(tiles), max(t.height for t in tiles)), (255, 0, 255)); x = 0
for t in tiles: sheet.paste(t, (x, 0)); x += t.width + 10
sheet.save(out); print('saved', out, sheet.size)
win.close()
