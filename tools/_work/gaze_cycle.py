"""Real window, no voice: the pointer parked on the right while she goes idle -> thinking -> speaking -> listening -> idle.
Prints the head turn she reaches in each state and the biggest per-frame jump of her eyes (a snap). usage: gaze_cycle.py <character>"""
import os, sys, time, math
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
sys.path.insert(0, os.path.join(G, 'tools', '_work'))
character = sys.argv[1]
import iso_env; iso_env.isolate(character, characters=False)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import arcade, numpy as np
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import main as M
win = M.Viewer(); win.ui._save = lambda *_: None
if win.ctrl.intro: win.skip_intro()
c, m = win.ctrl, win.model
live2d = getattr(m, 'kind', 'spine') != 'spine'
def sample():
    if live2d:
        P = m.params
        g = lambda k: float(m.cm.values[m.cm.index[P[k]]]) if hasattr(m, 'cm') and hasattr(m.cm, 'index') else 0.0
        return {'head': m.last.get('angle_x', 0.0) if hasattr(m, 'last') else 0.0}
    return {}
def frames(n, rec=None):
    for _ in range(n):
        win.on_update(1 / 60); win.on_draw()
        if rec is not None:
            rec.append(read())
            if not live2d and len(rec) > 1:
                d = max(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(rec[-1]['ir'], rec[-2]['ir']))
                if d > 8.0:
                    tr = {k: (t.anim.name, round(t.time, 2), round(getattr(t, 'alpha', 1.0), 2)) for k, t in win.model.state.tracks.items()}
                    print('   jump %.1f at rec frame %d aim=%.2f glance=%s target=%s tracks=%s' % (d, len(rec), m.aim, c.glance is not None, c.gaze_target() is not None, tr), flush=True)
def read():
    if live2d:
        cm = m.cm
        names = {'ax': m.params['angle_x'], 'ex': m.params['eye_x'], 'ey': m.params['eye_y']}
        out = {}
        for k, pid in names.items():
            try: out[k] = float(cm.get(pid))
            except Exception:
                try: out[k] = float(cm.values[cm.param_index[pid]])
                except Exception: out[k] = 0.0
        return out
    ek = m.eye_key
    ir = [(b.x, b.y) for b in m.irises]
    return {'lo': (float(m.look_offset[0]), float(m.look_offset[1])), 'kp': getattr(m, '_key_prev', (0, 0)), 'ax': float(m.look_offset[0]), 'ex': ek.x, 'ey': ek.y, 'ir': ir, 'hd': (m.head.world_x, m.head.world_y, m.head.rotation if hasattr(m.head, 'rotation') else 0.0)}
frames(120)
w, h = win.get_size()
win.on_mouse_motion(int(w * 0.85), int(h * 0.45), 0, 0)
def phase(name, n, setup=None):
    if setup: setup()
    rec = []; frames(n, rec)
    ax = [r['ax'] for r in rec]
    jump_e = max([abs(rec[i]['ex'] - rec[i - 1]['ex']) + abs(rec[i]['ey'] - rec[i - 1]['ey']) for i in range(1, len(rec))] or [0])
    jump_i = 0.0
    if 'ir' in rec[0]:
        for i in range(1, len(rec)):
            for a, b in zip(rec[i]['ir'], rec[i - 1]['ir']): jump_i = max(jump_i, abs(a[0] - b[0]) + abs(a[1] - b[1]))
    if 'lo' in rec[0]:
        i = max(range(1, len(rec)), key=lambda i: abs(rec[i]['ex'] - rec[i-1]['ex']) + abs(rec[i]['ey'] - rec[i-1]['ey']))
        print('   key jump frame %d: key (%.2f,%.2f)->(%.2f,%.2f)  anim part (%.2f,%.2f)->(%.2f,%.2f)  spring (%.2f,%.2f)->(%.2f,%.2f)' % (i, rec[i-1]['ex'], rec[i-1]['ey'], rec[i]['ex'], rec[i]['ey'], rec[i-1]['kp'][0], rec[i-1]['kp'][1], rec[i]['kp'][0], rec[i]['kp'][1], rec[i-1]['lo'][0], rec[i-1]['lo'][1], rec[i]['lo'][0], rec[i]['lo'][1]))
    if 'hd' in rec[0]:
        print('   head bone max jump/frame: pos %.2f  rot %.2f' % (max(math.hypot(rec[i]['hd'][0] - rec[i-1]['hd'][0], rec[i]['hd'][1] - rec[i-1]['hd'][1]) for i in range(1, len(rec))), max(abs(rec[i]['hd'][2] - rec[i-1]['hd'][2]) for i in range(1, len(rec)))))
    print('%-10s head/look end %8.2f  (peak %8.2f)  eye-key max jump/frame %7.3f  iris max jump/frame %7.3f  state %s' % (name, ax[-1], max(ax, key=abs), jump_e, jump_i, c.state), flush=True)
phase('idle', 180)
phase('thinking', 180, lambda: c.think())
phase('speaking', 180, lambda: c.speak_begin(1))
phase('listening', 240, lambda: c.speak_end(1))
phase('idle-again', 120, lambda: c.enter('IDLE', force=True) if 'force' in c.enter.__code__.co_varnames else c.enter('IDLE'))
