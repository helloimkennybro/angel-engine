"""Real window, Camellia: milliseconds per frame for update (evaluator + physics + presence) and draw, while the cursor moves."""
import os, sys, time, math
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ.setdefault('CHARACTER', 'camellia'); sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None        # nothing a test does may be written to the user's data
win = M.Viewer(visible=True)
if win.ui is not None: win.ui._save = lambda _n, _d: None        # a test never writes the user's settings or chats; m = win.model; c = m.ctrl
for _ in range(60): win.on_update(1 / 60)
n = 240; tu = td = 0.0
for k in range(n):
    c.cursor((800 * math.sin(k / 40.0), 700 + 400 * math.cos(k / 55.0)))
    t = time.perf_counter(); win.on_update(1 / 60); tu += time.perf_counter() - t
    win._sync_viewport(); t = time.perf_counter(); win.on_draw(); td += time.perf_counter() - t
print('update %.1f ms/frame | draw (incl. UI) %.1f ms/frame | total %.1f ms -> %.0f fps possible' % (tu / n * 1e3, td / n * 1e3, (tu + td) / n * 1e3, n / (tu + td)))
win.close()
