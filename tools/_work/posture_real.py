"""Posture style through the REAL speech path (think -> speak_begin -> play_audio chunks), real window, audio muted: what is on her tracks while a
long answer plays. Needs a WAV: pass one (or it uses the newest in engine/voice/out)."""
import glob, os, sys, wave
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
wav = sys.argv[1] if len(sys.argv) > 1 else (sorted(glob.glob('engine/voice/out/*.wav'), key=os.path.getmtime) or [None])[-1]
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload', '--character', 'yuuka']
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(visible=True); win.ui._save = lambda *_: None
ctrl = win.ctrl; DT = 1 / 60
def step(n=1):
    for _ in range(n): win.on_update(DT)
win.skip_intro(); step(240)
print('wav', wav)
with wave.open(wav) as w: dur = w.getnframes() / w.getframerate()
rid = ctrl.new_response()
ctrl.post('think', rid=rid); step(30)
ctrl.post('speak_begin', rid=rid); step(2)
for i in range(1):                                   # six chunks queued back to back, like a long reply
    ctrl.post('play_audio', wav, 'konnichiwa', queued=True, last=True, feel=None, rid=rid)
step(2)
seen, t, last = [], 0.0, None
for i in range(int((dur + 6) / DT)):
    step(); a = (ctrl._track_anim(1) or '', ctrl._track_anim(2) or '')
    if a != last: seen.append((round(i * DT, 1), a[0] or '-', a[1] or '-', ctrl.state)); last = a
    if ctrl.state != 'SPEAKING' and i > 120: break
print('speech length ~%.0f s; track changes (time, body, face, state):' % (dur))
for s in seen: print('  ', s)
print('posture_left now:', ctrl.posture_left, '| POSTURE_SPEECH', type(ctrl).POSTURE_SPEECH, '| clips', ctrl._posture_clips())
win.close()
