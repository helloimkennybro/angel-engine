"""Touch reliability soak (real window, no voice, no brain): ~70 s of varied taps, strokes and spam on random points of
her head and chest (and a few misses); reports every press that landed on her but got no reaction in 250 ms.
Run via run1.sh only."""
import bisect
import os
import random
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
os.environ['CHARACTER'] = sys.argv[1] if len(sys.argv) > 1 else 'yuuka'
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import arcade
import numpy as np
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine import pack
from engine.app.main import Viewer
from engine.behavior import touch as touch_mod

random.seed(7)
if os.environ.get('SOAK_INLINE') == '1':             # same logic on the main thread instead of the worker process
    _init = touch_mod.Touch.__init__
    touch_mod.Touch.__init__ = lambda self, *a, **k: _init(self, *a, **{**k, 'process': False})
win = Viewer(visible=True)
win.FPS = 30
for _ in range(3000):                              # play the real opening cutscene to its end (no drawing: fast)
    if not win.model.ctrl.intro:
        break
    win.on_update(1 / 30)
print('intro over:', not win.model.ctrl.intro, flush=True)
L = arcade.MOUSE_BUTTON_LEFT
t0 = time.perf_counter()
events = []                                          # (t, kind, detail)
frame_t = []                                         # time of every update call
c = win.model.ctrl
for name in ('react', 'pat_hand', 'pat_stroke'):
    if hasattr(c, name):
        f = getattr(c, name)

        def wrap(*a, _f=f, _n=name, **k):
            events.append((time.perf_counter() - t0, _n, a[:1]))
            return _f(*a, **k)
        setattr(c, name, wrap)
for _ in range(20):
    win.on_update(1 / 30)


def points(region, n):
    w, h = win.get_size()
    pts = [(x, y) for x in range(0, w, 8) for y in range(0, h, 8)
           if win.model.touch_region(*win.to_skeleton(x, y)) == region and win.ui.target(x, y)[0] is None]
    random.shuffle(pts)
    return pts[:n]


heads, chests = points('head', 40), points('chest', 40) or points('head', 40)   # (Pajama has no chest area: head only)
print('hit points: head', len(heads), 'chest', len(chests), flush=True)
script = []                                          # (start_time, kind, point)
t = 1.0
for i in range(14):
    script.append((t, 'tap', random.choice(chests))); t += random.uniform(0.6, 1.6)
for i in range(4):
    script.append((t, 'stroke', random.choice(heads))); t += 3.2
for i in range(3):
    script.append((t, 'spam', random.choice(chests))); t += 3.0
for i in range(10):
    p = random.choice(heads if i % 2 else chests)
    script.append((t, 'tap', p)); t += random.uniform(0.15, 0.5)   # quick, hurried taps
script.append((t + 2, 'end', None))
presses = []                                         # (t, region, point)
state = {'i': 0, 'cur': None}
orig = win.on_update


def upd(dt):
    orig(dt)
    now = time.perf_counter() - t0
    frame_t.append(now)
    cur = state['cur']
    if cur:
        kind, pt, start = cur
        el = now - start
        if kind == 'tap' and el > 0.08:
            win.on_mouse_release(*pt, L, 0); state['cur'] = None
        elif kind == 'stroke':
            win.on_mouse_drag(pt[0] + int(25 * np.sin(el * 6)), pt[1], 0, 0, L, 0)
            if el > 2.4:
                win.on_mouse_release(*pt, L, 0); state['cur'] = None
        elif kind == 'spam':
            phase = (el * 7) % 1.0
            if phase < 0.35 and not state.get('down'):
                state['down'] = True
                presses.append((now, win.model.touch_region(*win.to_skeleton(*pt)), pt))
                win.on_mouse_press(*pt, L, 0)
            elif phase >= 0.35 and state.get('down'):
                state['down'] = False
                win.on_mouse_release(*pt, L, 0)
            if el > 2.4:
                if state.get('down'):
                    win.on_mouse_release(*pt, L, 0)
                state['down'] = False; state['cur'] = None
        return
    if state['i'] < len(script) and now >= script[state['i']][0]:
        _, kind, pt = script[state['i']]
        state['i'] += 1
        if kind == 'end':
            pyglet.app.exit()
            return
        if kind in ('tap', 'stroke'):
            presses.append((now, win.model.touch_region(*win.to_skeleton(*pt)), pt))
            win.on_mouse_press(*pt, L, 0)
        state['cur'] = (kind, pt, now)


win.on_update = upd
pyglet.clock.schedule_once(lambda _d: (print('TIMEOUT'), pyglet.app.exit()), 240)
arcade.run()
WANT = {'chest': {'poke'}, 'head': {'pat', 'pat_hand', 'pat_stroke'}}
def kind_of(e):
    a0 = e[2][0] if e[2] else None
    return 'poke' if (e[1] == 'react' and a0 == 'poke') else ('pat' if e[1] == 'react' and a0 == 'pat' else e[1])
tagged = sorted((e[0], kind_of(e)) for e in events)
delays, miss, late_frames = [], [], []
claimed = set()
for k, (t_press, region, pt) in enumerate(presses):
    nxt = presses[k + 1][0] if k + 1 < len(presses) else t_press + 5
    if region is None:
        miss.append((round(t_press, 2), 'press was not on her', pt)); continue
    want = WANT[region]
    got = [t for t, kd in tagged if kd in want and t_press - 0.02 <= t < nxt + 0.3 and (t, kd) not in claimed]
    if got:
        claimed.add((got[0], next(kd for t, kd in tagged if t == got[0])))
        delays.append(got[0] - t_press)
        late_frames.append(bisect.bisect_left(frame_t, got[0]) - bisect.bisect_left(frame_t, t_press))
    else:
        miss.append((round(t_press, 2), f'{region}: no {sorted(want)} before the next press', pt))
delays.sort()
if len(frame_t) > 2:
    gaps = sorted(b - a for a, b in zip(frame_t, frame_t[1:]))
    print('updates: %d in %.0f s = %.1f fps | frame gap median %.0f ms  p95 %.0f ms  worst %.0f ms' % (len(frame_t), frame_t[-1], len(frame_t) / frame_t[-1], gaps[len(gaps)//2]*1000, gaps[int(len(gaps)*.95)]*1000, gaps[-1]*1000), flush=True)
q = lambda f: delays[min(len(delays) - 1, int(len(delays) * f))] * 1000 if delays else -1
print(f'presses on her: {len(presses)}  reacted: {len(delays)}  never: {len(miss)}', flush=True)
print(f'reaction delay ms: median {q(0.5):.0f}  p90 {q(0.9):.0f}  worst {q(0.999):.0f}', flush=True)
late_frames.sort()
if late_frames: print('delay in frames: median %d  p90 %d  worst %d' % (late_frames[len(late_frames)//2], late_frames[int(len(late_frames)*.9)], late_frames[-1]), flush=True)
for m in miss:
    print('  MISS', m, flush=True)
os._exit(0)
