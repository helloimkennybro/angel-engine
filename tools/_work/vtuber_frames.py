"""Real window, Camellia: the cost of every frame (update + draw) over 600 frames of a cursor sweep, and how many would miss a 100 / 60 fps deadline."""
import os, sys, time, math
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ.setdefault('CHARACTER', 'camellia'); sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None
import numpy as np
win = M.Viewer(visible=True); m = win.model; c = m.ctrl
for _ in range(120): win.on_update(1 / 60)
ts = []
for k in range(600):
    c.cursor((900 * math.sin(k / 40.0), 700 + 400 * math.cos(k / 55.0)))
    t = time.perf_counter(); win.on_update(1 / 60); win._sync_viewport(); win.on_draw(); ts.append((time.perf_counter() - t) * 1e3)
a = np.array(ts)
print('frame ms: median %.1f  p95 %.1f  p99 %.1f  max %.1f | over 10 ms (a 100 fps frame): %.0f%% | over 16.7 ms (a 60 fps frame): %.1f%% | rig cap %s fps, app now %s fps'
      % (np.median(a), np.percentile(a, 95), np.percentile(a, 99), a.max(), 100 * (a > 10).mean(), 100 * (a > 16.7).mean(), m.max_fps, win.FPS))
win.close()
