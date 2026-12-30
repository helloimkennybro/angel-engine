"""Real window, Camellia: where does the picture flicker? 40 consecutive frames at idle (cursor still), then the per-pixel
change from frame to frame; saves a heat map and the biggest hot spots (window pixels)."""
import os, sys
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ.setdefault('CHARACTER', 'camellia'); sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
import arcade, numpy as np
from PIL import Image
out = sys.argv[1]
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None        # nothing a test does may be written to the user's data
win = M.Viewer(visible=True)
if win.ui is not None: win.ui._save = lambda _n, _d: None
win.model.blink.enabled = False; win.model.blink.blink_now = lambda: None          # a blink is a real change: leave it out
for _ in range(120): win.on_update(1 / 60)
frames = []
for _ in range(40):
    win.on_update(1 / 60); win._sync_viewport(); win.on_draw()
    frames.append(np.asarray(arcade.get_image().convert('L'), dtype=np.float32))
f = np.stack(frames); d = np.abs(np.diff(f, axis=0))
big = (d > 40).sum(0)                                   # how many frame pairs jump by > 40 grey levels
print('pixels that jump >40 levels at least 3 times in 39 steps:', int((big >= 3).sum()))
heat = np.clip(big * 40, 0, 255).astype(np.uint8)
Image.fromarray(heat).save(out)
ys, xs = np.nonzero(big >= 3)
if len(xs):
    cells = {}
    for x, y in zip(xs, ys): cells[(x // 80, y // 80)] = cells.get((x // 80, y // 80), 0) + 1
    print('hot 80px cells (x0, y0): count', sorted(((k[0] * 80, k[1] * 80), v) for k, v in cells.items())[:0] or sorted(cells.items(), key=lambda kv: -kv[1])[:12])
print('saved', out)
win.close()
