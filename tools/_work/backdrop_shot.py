"""Real window: a character's backdrop (Live2D characters). Usage: backdrop_shot.py out.png [character]  (settings are never saved)."""
import os, sys, tempfile
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ.setdefault('ANGEL_DATA_DIR', os.path.join(tempfile.gettempdir(), 'angel_backdrop_shot')); os.makedirs(os.environ['ANGEL_DATA_DIR'], exist_ok=True)
os.environ['CHARACTER'] = sys.argv[2] if len(sys.argv) > 2 else 'camellia'
out = sys.argv[1]; sys.argv = ['run.py', '--no-voice', '--no-llm-autoload', '--no-assets']
import arcade
from engine.app import main as M
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None
win = M.Viewer(visible=True)
win.skip_intro() if getattr(win.ctrl, 'intro', False) else None
for _ in range(240): win.on_update(1 / 60)
win._sync_viewport(); win.on_draw()
arcade.get_image().convert('RGB').save(out); print('saved', out, 'backdrop:', bool(getattr(win, 'backdrop', None) and win.backdrop.cfg))
win.close()
