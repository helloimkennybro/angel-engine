"""Real window, Camellia: after every frame of the real update pipeline (presence, physics, blink, breath, expressions, a pat) the
cached model must equal a model that computes everything from scratch from the same parameters."""
import os, sys, math
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ.setdefault('CHARACTER', 'camellia'); sys.argv += ['--no-voice', '--no-llm-autoload']
import numpy as np
from engine.app import main as M
from engine.rig.cubism import CubismModel
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None        # nothing a test does may be written to the user's data
win = M.Viewer(visible=True)
if win.ui is not None: win.ui._save = lambda _n, _d: None
m = win.model; c = m.ctrl; cm = m.cm
ref = CubismModel(os.path.join(GAME, 'characters/camellia/rig/椿.model3.json'))
worst_pos = worst_op = 0.0; order_bad = 0; bad_frames = []
for f in range(420):
    if f == 100: c.react('pat')
    if f == 220: c.react_end('pat')
    c.cursor((900 * math.sin(f / 30.0), 700 + 500 * math.cos(f / 47.0)))
    win.on_update(1 / 60)
    ref.value[:] = cm.value; ref._dirty = set(range(len(ref.value))); ref._evaluated = False if hasattr(ref, '_evaluated') else None
    ref.update()
    dp = max(float(np.abs(cm.pos[i] - ref.pos[i]).max()) for i in range(cm.n_meshes) if cm.mesh_vc[i])
    do = float(np.abs(np.asarray(cm.opacity) - np.asarray(ref.opacity)).max())
    worst_pos, worst_op = max(worst_pos, dp), max(worst_op, do)
    if list(cm.order) != list(ref.order): order_bad += 1
    if dp > 1e-4 or do > 1e-4: bad_frames.append((f, dp, do))
print('worst position difference %.2e canvas units | worst opacity difference %.2e | frames with a different draw order: %d | bad frames: %s'
      % (worst_pos, worst_op, order_bad, bad_frames[:6]))
win.close()
