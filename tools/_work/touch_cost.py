"""Real window (isolated data, no voice/brain): how long does the main thread spend per touch event and per frame during a pat?
usage: touch_cost.py [character]   -> prints median/p95/worst ms for press, drag, release, motion and for frames while patting vs idle."""
import os, sys, time, tempfile, random
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
sys.path.insert(0, os.path.join(G, 'tools', '_work'))
import iso_env; iso_env.isolate(sys.argv[1] if len(sys.argv) > 1 else 'yuuka', characters=False)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import arcade, numpy as np
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import main as M
win = M.Viewer(); win.ui._save = lambda *_: None
if win.ctrl.intro: win.skip_intro()
win.FPS = 60
if os.environ.get('GC') == '1': M.tune_gc()
L = arcade.MOUSE_BUTTON_LEFT
def frame():
    t = time.perf_counter(); win.on_update(1 / 60); win._sync_viewport() if hasattr(win, '_sync_viewport') else None; win.on_draw(); return (time.perf_counter() - t) * 1000
for _ in range(120): frame()
idle = [frame() for _ in range(120)]
w, h = win.get_size()
pts = [(x, y) for x in range(0, w, 8) for y in range(0, h, 8) if win.model.touch_region(*win.to_skeleton(x, y)) == 'head' and win.ui.target(x, y)[0] is None]
cx, cy = pts[len(pts) // 2]
ev = {'motion': [], 'press': [], 'drag': [], 'release': []}
def timed(k, fn, *a):
    t = time.perf_counter(); fn(*a); ev[k].append((time.perf_counter() - t) * 1000)
pat = []
import cProfile, pstats
PROF = os.environ.get('PROF') == '1'
pr = cProfile.Profile()
for rep in range(4):
    timed('motion', win.on_mouse_motion, cx, cy, 0, 0); frame()
    timed('press', win.on_mouse_press, cx, cy, L, 0)
    for i in range(150):
        timed('drag', win.on_mouse_drag, cx + int(30 * np.sin(i / 6)), cy + int(12 * np.cos(i / 5)), 0, 0, L, 0)
        if PROF: pr.enable()
        pat.append(frame())
        if PROF: pr.disable()
    timed('release', win.on_mouse_release, cx, cy, L, 0)
    for _ in range(40): frame()
def s(v): v = sorted(v); return 'median %.2f  p95 %.2f  worst %.2f ms (n=%d)' % (v[len(v) // 2], v[int(len(v) * .95)], v[-1], len(v))
for k, v in ev.items(): print('%-8s %s' % (k, s(v)))
print('frame idle     ', s(idle)); print('frame patting  ', s(pat))

if PROF:
    pstats.Stats(pr).sort_stats('cumulative').print_stats(22)
