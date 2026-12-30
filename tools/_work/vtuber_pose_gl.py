"""Real window, Camellia: set parameters directly (no app update) and save the head area at 3x. Usage: vtuber_pose_gl.py out.png Param=value ..."""
import os, sys
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ.setdefault('CHARACTER', 'camellia'); sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
import arcade
from PIL import Image
out = sys.argv[1]; kv = [a.split('=') for a in sys.argv[2:] if '=' in a and not a.startswith('--')]
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None        # nothing a test does may be written to the user's data
win = M.Viewer(visible=True)
if win.ui is not None: win.ui._save = lambda _n, _d: None
m = win.model; cm = m.cm
for _ in range(60): win.on_update(1 / 60)
m.blink.enabled = False
for k, v in kv: cm.set(k, float(v))
cm.update(); win._sync_viewport(); win.on_draw()
box = tuple(map(int, os.environ.get('BOX', '1000,120,1560,620').split(',')))
im = arcade.get_image().convert('RGB').crop(box); im.resize((im.width * int(os.environ.get('ZOOM', '2')), im.height * int(os.environ.get('ZOOM', '2'))), Image.LANCZOS).save(out); print('saved', out)
win.close()
