"""Real window, Camellia: simulate seconds and save frames. Usage: CHARACTER=camellia vtuber_shot.py out.png [seconds] [look_x,look_y] [state]"""
import os, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ.setdefault('CHARACTER', 'camellia')
sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
import arcade
from PIL import Image
out = sys.argv[1]; secs = float(sys.argv[2]) if len(sys.argv) > 2 and not sys.argv[2].startswith('--') else 2.0
look = tuple(map(float, sys.argv[3].split(','))) if len(sys.argv) > 3 and ',' in sys.argv[3] else None
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None        # nothing a test does may be written to the user's data
win = M.Viewer(visible=True)
if win.ui is not None: win.ui._save = lambda _n, _d: None        # a test never writes the user's settings or chats
m = win.model; c = m.ctrl
print('model kind', m.kind, '| zoom', win.zoom, '| bg', win.background_color)
if look: c.cursor(look)
t0 = time.perf_counter()
for _ in range(int(secs * 60)):
    win._dispatch_updates(1 / 60); 
win._sync_viewport(); win.on_draw()
print('update+draw loop %.2f s for %.1f s simulated' % (time.perf_counter() - t0, secs))
arcade.get_image().convert('RGB').save(out); print('saved', out)
win.close()
