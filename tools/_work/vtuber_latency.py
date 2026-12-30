"""Real window, Camellia: how fast do head and eyes answer a cursor jump? Prints AngleX / EyeBallX every 0.1 s after the cursor jumps right."""
import os, sys
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ.setdefault('CHARACTER', 'camellia'); sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None        # nothing a test does may be written to the user's data
win = M.Viewer(visible=True)
if win.ui is not None: win.ui._save = lambda _n, _d: None
m = win.model; c = m.ctrl; cm = m.cm; idx = {p: i for i, p in enumerate(cm.param_ids)}
ax, ex = 'ParamAngleX', 'ParamEyeBallX'
for _ in range(240): win.on_update(1 / 60)
rest = (cm.get(ax), cm.get(ex))
c.cursor((900.0, 300.0)); print('cursor jumps to the right at t=0; rest angle_x %.1f eye_x %.2f' % rest)
for k in range(1, 121):
    win.on_update(1 / 60)
    if k % 6 == 0: print('t=%.1fs angle_x %+.1f  eye_x %+.2f' % (k / 60, cm.get(ax), cm.get(ex)))
win.close()
