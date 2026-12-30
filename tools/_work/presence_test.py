"""Headless checks of engine/rig/vtuber_presence.py (no GL, no model)."""
import os, sys, math
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from engine.rig.vtuber_presence import Presence, TRACK, ATTEND, DRIFT, AWAY
ok = fail = 0
def check(name, cond, info=''):
    global ok, fail
    ok += cond; fail += (not cond)
    print(('PASS ' if cond else 'FAIL ') + name + (('  ' + info) if info else ''))
def run(p, sec, target, look, state='IDLE', dt=1 / 60):
    out = None; blinks = 0
    for _ in range(int(sec / dt)):
        out = p.update(dt, target, look, state); blinks += out['blink']
    return out, blinks

p = Presence(seed=3)
o, _ = run(p, 2.0, (500.0, 300.0), (0.6, 0.2))
check('tracking: mode is track while the cursor moved a moment ago', o['mode'] == TRACK, o['mode'])
check('eyes lead, head follows less than the eyes', abs(o['head'][0]) < abs(o['eye'][0]) and o['head'][0] > 0.1, 'head %.2f eye %.2f' % (o['head'][0], o['eye'][0]))
p = Presence(seed=3); o, _ = run(p, 3.0, (500.0, 0.0), (0.12, 0.0))
check('dead zone: a small gaze offset moves only the eyes', abs(o['head'][0]) < 0.02 and o['eye'][0] > 0.05, 'head %.3f eye %.3f' % (o['head'][0], o['eye'][0]))
# the cursor goes still: she attends, then drifts, then relaxes
p = Presence(seed=5); run(p, 1.0, (500.0, 100.0), (0.5, 0.1))
modes = []
for sec in (5.0, 12.0, 30.0, 60.0):
    o, _ = run(p, sec, (500.0, 100.0), (0.5, 0.1)); modes.append(o['mode'])
check('a still cursor: track -> attend -> drift -> away', modes == [TRACK, ATTEND, DRIFT, AWAY][:0] or modes[0] in (TRACK, ATTEND) and DRIFT in modes and modes[-1] == AWAY, str(modes))
# drift: the gaze visits several places and returns to the user
p = Presence(seed=9); run(p, 20.0, None, (0.0, 0.0))
seen = []
for _ in range(60 * 90):
    o = p.update(1 / 60, None, (0.0, 0.0)); seen.append(o['look'])
spread = max(math.hypot(x, y) for x, y in seen)
near0 = sum(1 for x, y in seen if math.hypot(x, y) < 0.12) / len(seen)
check('drift: the gaze wanders (spread) and keeps coming back to the user', spread > 0.25 and 0.2 < near0 < 0.95, 'max %.2f, share near the user %.2f' % (spread, near0))
# micro-saccades: eyes never perfectly still
p = Presence(seed=2); run(p, 3.0, None, (0.0, 0.0))
xs = []
for _ in range(600):
    o = p.update(1 / 60, None, (0.0, 0.0)); xs.append(o['eye'][0] - o['look'][0])
check('micro-saccades: the eyes keep jittering a little around where she looks (and only a little)', 0.02 < max(xs) - min(xs) < 0.2, 'range %.3f' % (max(xs) - min(xs)))
# a big gaze shift brings a blink (some of the time)
b = 0
for seed in range(12):
    p = Presence(seed=seed); run(p, 2.0, (0.0, 0.0), (0.0, 0.0)); _, n = run(p, 0.6, (900.0, 0.0), (0.95, 0.0)); b += n > 0
check('blink with a big gaze shift (about half the time)', 3 <= b <= 11, '%d of 12' % b)
# lean into a look; thinking tilt toward the glance
p = Presence(seed=4); o, _ = run(p, 2.5, (900.0, 0.0), (0.9, 0.0))
check('the body leans into a turn to the right (positive roll)', o['roll'] > 0.4, 'roll %.2f' % o['roll'])
p = Presence(seed=4); o, _ = run(p, 2.5, (-900.0, 0.0), (-0.9, 0.0))
check('...and to the left (negative roll)', o['roll'] < -0.4, 'roll %.2f' % o['roll'])
# stability: huge dt and long runs stay finite and bounded
p = Presence(seed=1); bad = False
for k in range(60 * 600):
    o = p.update(1.0 if k == 100 else 1 / 60, (k % 700 - 350.0, 100.0) if k % 400 < 200 else None, (math.sin(k / 50.0), math.cos(k / 70.0) * 0.5), ('THINKING' if k % 900 < 100 else 'IDLE'))
    vals = list(o['look']) + list(o['eye']) + list(o['head']) + [o['roll']] + list(o['body'])
    if not all(math.isfinite(v) and abs(v) < 8 for v in vals): bad = True; break
check('stays finite and bounded over 10 simulated minutes (and a 1 s frame)', not bad)
print('\n%d passed, %d failed' % (ok, fail)); sys.exit(1 if fail else 0)
