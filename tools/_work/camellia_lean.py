"""Real window, Camellia (isolated data): how far does her body lean left / right?  Samples ParamBodyAngleX / ParamBodyAngleZ (the final values the
renderer draws) over 40 s of idle, cursor movement, thinking and a pat.  usage: camellia_lean.py"""
import os, sys
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
sys.path.insert(0, os.path.join(G, 'tools', '_work'))
import iso_env; iso_env.isolate('camellia', characters=False)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import main as M
win = M.Viewer(); m = win.model; c = m.ctrl; cm = m.cm
win.ui._save = lambda *_: None
if win.ctrl.intro: win.skip_intro()
rec = {'BodyX': [], 'BodyZ': [], 'BodyY': []}
def run(sec):
    for _ in range(int(sec * 60)):
        win.on_update(1 / 60)
        rec['BodyX'].append(cm.get('ParamBodyAngleX')); rec['BodyZ'].append(cm.get('ParamBodyAngleZ')); rec['BodyY'].append(cm.get('ParamBodyAngleY'))
run(5); print('idle 5 s:', 'BodyX max %.2f' % max(rec['BodyX']))
for pos in ((1100.0, 900.0), (150.0, 400.0), (640.0, 100.0), (1200.0, 200.0), (300.0, 800.0)):
    n0 = len(rec['BodyX']); c.cursor(pos); run(3); print('cursor', pos, 'BodyX %.2f..%.2f' % (min(rec['BodyX'][n0:]), max(rec['BodyX'][n0:])), 'head angle_x now %.1f' % cm.get('ParamAngleX'))
c.cursor(None); run(8)
c.enter(M.THINKING) if hasattr(M, 'THINKING') else None; run(4)
import numpy as np
for k, v in rec.items():
    a = np.array(v); print('%s: min %.2f max %.2f  (swing %.2f)' % (k, a.min(), a.max(), a.max() - a.min()))
