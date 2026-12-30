"""Real window, Camellia: both eyes at open = 1, .7, .45, .25, .1, 0 (parameters set directly), 4x crops, to see lashes and lids."""
import os, sys
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ.setdefault('CHARACTER', 'camellia'); sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
import arcade
from PIL import Image
out = sys.argv[1]
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None        # nothing a test does may be written to the user's data
win = M.Viewer(visible=True)
if win.ui is not None: win.ui._save = lambda _n, _d: None
m = win.model; cm = m.cm
for _ in range(120): win.on_update(1 / 60)
tiles = []
for v in (1.0, 0.7, 0.45, 0.25, 0.1, 0.0):
    m.blink.enabled = False
    cm.set('ParamEyeLOpen', v); cm.set('ParamEyeROpen', v); cm.update()
    win._sync_viewport(); win.on_draw()
    tiles.append(arcade.get_image().convert('RGB').crop((1150, 360, 1410, 440)).resize((780, 240), Image.LANCZOS))
sheet = Image.new('RGB', (780 * 2 + 10, 240 * 3 + 20), (255, 0, 255))
for k, t in enumerate(tiles): sheet.paste(t, ((k % 2) * 790, (k // 2) * 250))
sheet.save(out); print('saved', out)
win.close()
