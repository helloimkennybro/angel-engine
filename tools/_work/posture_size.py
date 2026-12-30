"""How far do the posture clips move her, compared with the Talk gestures she used to play? Head and shoulder positions (skeleton units),
sampled over each animation played alone on top of her idle, real window, no voice."""
import os, sys
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload', '--character', 'yuuka']
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(visible=True); win.ui._save = lambda *_: None
ctrl, model = win.ctrl, win.model; DT = 1 / 60
def step(n=1):
    for _ in range(n): win.on_update(DT)
win.skip_intro(); step(240)
ctrl.speak_begin(rid=1, gesture=False); ctrl.posture_left = None; step(120)
pos = lambda n: (lambda b: (b.world_x, b.world_y))(model.skel.find_bone(n)) if hasattr(model.skel.find_bone(n), 'world_x') else (lambda b: (b.ax, b.ay))(model.skel.find_bone(n))
names = ('Head', 'Torso2', 'L_shoulder_IK', 'R_shoulder_IK')
def measure(anim, secs):
    ctrl._clear(1, 0.0); ctrl._clear(2, 0.0); step(60)
    base = {n: pos(n) for n in names}
    ctrl._play(1, anim, False, 0.3)
    if anim.startswith('Talk_'): ctrl._play(2, anim[:-2] + '_A', False, 0.3)
    lo = {n: [1e9, 1e9] for n in names}; hi = {n: [-1e9, -1e9] for n in names}
    for _ in range(int(secs / DT)):
        step()
        for n in names:
            p = pos(n)
            for k in (0, 1): lo[n][k] = min(lo[n][k], p[k] - base[n][k]); hi[n][k] = max(hi[n][k], p[k] - base[n][k])
    ctrl._clear(1, 0.0); ctrl._clear(2, 0.0)
    return {n: max(hi[n][0] - lo[n][0], hi[n][1] - lo[n][1]) for n in names}
print('travel (skeleton units) of the largest of x/y range:')
for a, secs in [('Talk_01_M', 15), ('Talk_03_M', 20), ('Talk_05_M', 12)] + [(c, win.model.data.animations[c].duration) for c in ctrl.POSTURE_CLIPS]:
    r = measure(a, secs); print('  %-20s' % a, {k: round(v) for k, v in r.items()})
win.close()
