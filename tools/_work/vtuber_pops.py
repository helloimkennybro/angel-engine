"""Real window, Camellia: slow cursor sweep, blinking off. A frame that differs from the average of its neighbours by a lot,
where the neighbours agree with each other, is a pop (a mesh flashing or a mask jumping). Prints where, and saves the worst frame."""
import os, sys, math
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ.setdefault('CHARACTER', 'camellia'); sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
import arcade, numpy as np
from PIL import Image
out = sys.argv[1]
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None        # nothing a test does may be written to the user's data
win = M.Viewer(visible=True)
if win.ui is not None: win.ui._save = lambda _n, _d: None
m = win.model; c = m.ctrl
m.blink.enabled = False; m.blink.blink_now = lambda: None
for _ in range(90): win.on_update(1 / 60)
frames = []
for f in range(150):
    c.cursor((500 * math.sin(f / 60.0), 760 + 200 * math.cos(f / 80.0)))
    win.on_update(1 / 60); win._sync_viewport(); win.on_draw()
    frames.append(np.asarray(arcade.get_image().convert('L').crop((900, 100, 1700, 1100)), dtype=np.float32))
f = np.stack(frames)
nb = (f[:-2] + f[2:]) / 2.0
pop = np.abs(f[1:-1] - nb); agree = np.abs(f[:-2] - f[2:]) < 30           # the neighbours agree, the middle frame does not
bad = (pop > 50) & agree
per = bad.reshape(len(bad), -1).sum(1)
print('frames with pops:', int((per > 3).sum()), 'of', len(per), '| worst frame', int(per.argmax()) + 1, 'pixels', int(per.max()))
k = int(per.argmax()); ys, xs = np.nonzero(bad[k])
if len(xs): print('worst frame bounding box (window px): x %d-%d y %d-%d' % (xs.min() + 900, xs.max() + 900, ys.min() + 100, ys.max() + 100))
tot = bad.sum(0); ys, xs = np.nonzero(tot > 1)
cells = {}
for x, y in zip(xs, ys): cells[((x + 900) // 60 * 60, (y + 100) // 60 * 60)] = cells.get(((x + 900) // 60 * 60, (y + 100) // 60 * 60), 0) + 1
print('hot 60px cells:', sorted(cells.items(), key=lambda kv: -kv[1])[:10])
Image.fromarray(np.clip(tot * 60, 0, 255).astype(np.uint8)).save(out); print('saved', out)
win.close()
