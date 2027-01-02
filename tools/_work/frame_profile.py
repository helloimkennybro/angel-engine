"""Where a frame's time goes, in the real window (opened behind the user's work): idle, patting, and while she says a line.
Prints frame-time percentiles per phase and the functions with the most time (cProfile over every on_update + on_draw).
usage: taskpolicy -b nice -n 20 python3 tools/_work/frame_profile.py [--no-voice] [--settings]"""
import cProfile, os, pstats, sys, time
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
sys.path.insert(0, os.path.join(G, 'tools', '_work')); sys.path.insert(0, os.path.join(G, 'tools'))
voice = '--no-voice' not in sys.argv
settings = '--settings' in sys.argv
import iso_env; iso_env.isolate('yuuka')
import engine.app  # noqa: F401  (first, like run.py: it sets pyglet's options before pyglet.gl is imported)
from behind import keep_behind; keep_behind()
sys.argv = ['run.py', '--no-llm-autoload'] + ([] if voice else ['--no-voice'])
import arcade
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import main as M

win = M.Viewer(); win.ui._save = lambda *_: None
import pyglet; from pyglet import gl as _gl
print('debug_gl', pyglet.options.debug_gl, 'errcheck', _gl.glGetError.errcheck is not None if hasattr(_gl.glGetError, 'errcheck') else False, flush=True)
if win.ctrl.intro:
    win.skip_intro()
prof = cProfile.Profile()
PROFILE = os.environ.get('NOPROF') != '1'
times = {}


def frames(n, phase):
    out = times.setdefault(phase, [])
    for _ in range(n):
        t = time.perf_counter()
        on = PROFILE and os.environ.get('PROF_PHASE', phase) == phase
        if on:
            prof.enable()
        win.on_update(1 / 100); win.on_draw()
        if on:
            prof.disable()
        out.append(time.perf_counter() - t)          # the app's own work this frame (not the wait for the display in flip)
        win.flip()


for _ in range(120):                                  # warm up (first frames upload textures)
    win.on_update(1 / 100); win.on_draw(); win.flip()
t0 = time.perf_counter()
while voice and win.voice is not None and not win.voice.ready.is_set() and time.perf_counter() - t0 < 180:
    win.on_update(1 / 100); win.on_draw(); win.flip()
if settings:
    win.ui.open_settings() if hasattr(win.ui, 'open_settings') else setattr(win.ui, 'settings_open', True)
frames(500, 'idle')
w, h = win.get_size()
pts = [(x, y) for x in range(0, w, 8) for y in range(0, h, 8)
       if win.model.touch_region(*win.to_skeleton(x, y)) == 'head' and win.ui.target(x, y)[0] is None]
px, py = pts[len(pts) // 2]
win.on_mouse_motion(px, py, 0, 0)
for i in range(25):
    win.on_mouse_press(px, py, arcade.MOUSE_BUTTON_LEFT, 0); frames(10, 'patting')
    win.on_mouse_release(px, py, arcade.MOUSE_BUTTON_LEFT, 0); frames(10, 'patting')
if voice and win.voice is not None:
    win.voice.say('[warm 0.5]先生、今日もお仕事、お疲れ様です。少し休憩しませんか？', think=False, audit=False)
    t = time.perf_counter()
    while win.ctrl.speech is None and time.perf_counter() - t < 20:
        frames(5, 'making her line')
    t = time.perf_counter()
    while win.ctrl.speech is not None and time.perf_counter() - t < 20:
        frames(5, 'speaking')
for phase, ts in times.items():
    ts = sorted(ts)
    q = lambda p: 1000 * ts[min(len(ts) - 1, int(p * len(ts)))]
    print('%-16s %4d frames  work per frame: median %5.1f ms  p95 %5.1f  p99 %5.1f  worst %6.1f  over 10 ms: %d' %
          (phase, len(ts), q(0.5), q(0.95), q(0.99), 1000 * ts[-1], sum(t > 0.010 for t in ts)))
prof.dump_stats(os.environ.get('PROF_OUT') or '/dev/null'); st = pstats.Stats(prof)
st.sort_stats('tottime').print_stats(25)
win.close()
sys.stdout.flush(); os._exit(0)
