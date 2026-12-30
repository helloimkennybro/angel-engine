"""Real window, Camellia: which model parameter zig-zags (goes up, down, up ...) from frame to frame while the cursor sweeps? Prints the worst offenders."""
import json, math, os, sys, tempfile
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
tmp = tempfile.mkdtemp(prefix='angel_zz_'); os.environ['ANGEL_DATA_DIR'] = tmp
json.dump({'character': 'camellia', 'skip_intro': True}, open(os.path.join(tmp, 'settings.json'), 'w'))
sys.argv = [sys.argv[0], '--no-voice', '--no-llm-autoload']
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import main as M
import numpy as np
win = M.Viewer(visible=True); win.ui._save = lambda _n, _d: None
if win.ctrl.intro: win.skip_intro()
for _ in range(90): win.on_update(1 / 60)
W, H = win.get_size(); cm = win.model.cm
rows = []
for i in range(300):
    t = i / 60
    win.on_mouse_motion(int(W * (0.5 + 0.38 * math.sin(t * 1.7))), int(H * (0.5 + 0.30 * math.sin(t * 1.1 + 1))), 0, 0)
    win.on_update(1 / 60); win.on_draw()
    rows.append(cm.value.copy())
a = np.array(rows); d = np.diff(a, axis=0)
rng = np.maximum(cm.pmax - cm.pmin, 1e-6)
zig = ((d[1:] * d[:-1]) < 0) & (np.abs(d[1:]) > 0.01 * rng) & (np.abs(d[:-1]) > 0.01 * rng)         # direction flips with a visible step each side
score = zig.sum(0)
order = np.argsort(-score)[:14]
print('parameters with the most zig-zag frames (of 298):')
for j in order:
    if score[j]: print('  %-34s zigzag frames %3d | range %.2f | max step %.3f' % (cm.param_ids[j], int(score[j]), float(rng[j]), float(np.abs(d[:, j]).max())))
print('physics output params moving fastest (|step|/range per frame):')
step = (np.abs(d) / rng).max(0)
for j in np.argsort(-step)[:8]:
    print('  %-34s %.3f' % (cm.param_ids[j], float(step[j])))
win.close()
