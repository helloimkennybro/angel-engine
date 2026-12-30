"""Real window, Camellia, one-way cursor sweep: which pairs of art meshes swap draw order for a single frame and swap back? Prints them with their keys."""
import json, math, os, sys, tempfile
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
tmp = tempfile.mkdtemp(prefix='angel_of_'); os.environ['ANGEL_DATA_DIR'] = tmp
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
orders, keys, params = [], [], []
for i in range(300):
    u = i / 299
    win.on_mouse_motion(int(W * (0.15 + 0.7 * u)), int(H * (0.5 - 0.15 * u)), 0, 0)
    win.on_update(1 / 60); win.on_draw()
    orders.append(list(cm.order)); keys.append(np.array(cm.draw_order, dtype=np.float64)); params.append(cm.value.copy())
def pos(o):
    r = np.empty(len(o), int); r[o] = np.arange(len(o)); return r
flips = {}
for t in range(1, len(orders) - 1):
    a, b, c = pos(orders[t - 1]), pos(orders[t]), pos(orders[t + 1])
    sab = np.sign(a[:, None] - a[None, :]); sbb = np.sign(b[:, None] - b[None, :]); scc = np.sign(c[:, None] - c[None, :])
    one_frame = (sab != sbb) & (sab == scc) & (sab != 0)
    ii, jj = np.nonzero(np.triu(one_frame, 1))
    for i, j in zip(ii, jj): flips.setdefault((int(i), int(j)), []).append(t)
print('mesh pairs that swap for exactly one frame and swap back:', len(flips))
ids = cm.mesh_ids
for (i, j), ts in sorted(flips.items(), key=lambda kv: -len(kv[1]))[:12]:
    t = ts[0]
    print('  %-24s vs %-24s %2d times, first at frame %3d | keys %.4f / %.4f (before %.4f / %.4f)' % (ids[i], ids[j], len(ts), t, keys[t][i], keys[t][j], keys[t - 1][i], keys[t - 1][j]))
win.close()
