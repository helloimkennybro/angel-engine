"""Speaking style check, real window (no voice, no model): desk Yuuka talks for N simulated seconds in the old style (Talk gestures) and in
the posture style; reports what plays, what her eyes do and how smooth the body is. Also renders each posture clip at its peak.

    caffeinate -u -t 5; sleep 3; run1.sh python3 tools/_work/posture_check.py [seconds]"""
import math, os, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
SECS = float(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].replace('.', '').isdigit() else 90.0
CHAR = os.environ.get('CHAR', 'yuuka')
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload', '--character', CHAR]
from PIL import Image, ImageDraw
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
from engine.behavior.controller import AnimationController as AC
win = Viewer(visible=True); win.ui._save = lambda *_: None
ctrl, model = win.ctrl, win.model
DT = 1 / 60
def step(n=1):
    for _ in range(n): win.on_update(DT)
win.skip_intro(); step(240)
print('character', CHAR, '| clips registered:', [n for n in ctrl.POSTURE_CLIPS if n in model.data.animations], '| style on:', AC.POSTURE_SPEECH)
skel = model.skel
track = lambda i: (ctrl._track_anim(i) or '')
body = [b for b in (skel.find_bone(n) for n in ('Torso2', 'Neck', 'Head', 'Head_F', 'neck_F', 'Troso_F')) if b is not None]
def pose():
    return [(b.world_rotation if hasattr(b, 'world_rotation') else b.arotation, b.world_x if hasattr(b, 'world_x') else b.ax, b.world_y if hasattr(b, 'world_y') else b.ay) for b in body]

def run(label, posture):
    AC.POSTURE_SPEECH = posture
    ctrl.speak_begin(rid=100 + posture); step(2)
    tracks1, tracks2, closed, starts, last1 = {}, {}, 0, [], None
    prev, jump, glance, frames = None, [0.0] * len(body), 0, 0
    for i in range(int(SECS / DT)):
        step()
        t1, t2 = track(1), track(2)
        tracks1[t1] = tracks1.get(t1, 0) + 1; tracks2[t2] = tracks2.get(t2, 0) + 1
        if t1 != last1 and t1: starts.append((round(i * DT, 1), t1))
        last1 = t1
        closed += any(v == 'closed' for k, v in ctrl.shown.items() if k.startswith('lid'))
        glance += ctrl.glance is not None
        p = pose()
        if prev is not None:
            for j, (a, b) in enumerate(zip(p, prev)):
                jump[j] = max(jump[j], abs(a[0] - b[0]) / DT, 0)     # fastest rotation, degrees per second
        prev = p; frames += 1
    ctrl.speak_end(rid=100 + posture); step(90)
    print('\n== %s (%.0f s)' % (label, SECS))
    print('   body animations on track 1: %s' % {k or '(none)': round(v * DT, 1) for k, v in tracks1.items()})
    print('   face animations on track 2: %s' % {k or '(none)': round(v * DT, 1) for k, v in tracks2.items()})
    print('   eyes closed %.1f%% of the time | glancing away %.1f%% | body moves started: %d' % (100.0 * closed / frames, 100.0 * glance / frames, len(starts)))
    print('   starts:', starts[:14])
    print('   fastest rotation (deg/s):', {b.data.name: round(j, 1) for b, j in zip(body, jump)})
    print('   after speech: state %s, track1 %r track2 %r' % (ctrl.state, track(1), track(2)))
run('old style: Talk gestures', False)
step(120)
run('posture style', True)

# her pose at the peak of each clip, side by side with her idle
AC.POSTURE_SPEECH = True
def shot():
    win.switch_to(); win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4)).transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB')
    return im.crop((int(w * 0.22), 0, int(w * 0.78), int(h * 0.80))).resize((560, 640))
ctrl.speak_begin(rid=300); ctrl.posture_left = None; step(120)
frames = [('idle (speaking, no clip)', shot())]
for name in ctrl.POSTURE_CLIPS:
    ctrl._clear(1, 0.0); step(30)
    ctrl._play(1, name, False, 0.0)
    dur = model.data.animations[name].duration
    step(int(dur * 0.45 / DT)); frames.append((name, shot()))
ctrl.speak_end(rid=300); step(60)
# edge cases: an interruption, then a pat, in the middle of an adjustment
ok = True
def check(name, cond):
    global ok; ok &= bool(cond); print(('PASS ' if cond else 'FAIL ') + name)
ctrl.speak_begin(rid=301); step(30); ctrl._play(1, ctrl.POSTURE_CLIPS[0], False, 0.6); step(90)
ctrl.interrupt(); step(240)
check('an interruption in the middle of an adjustment leaves her listening with no clip stuck', ctrl.state == 'LISTENING' and 'posture' not in track(1))
ctrl.speak_begin(rid=302); step(30); ctrl._play(1, ctrl.POSTURE_CLIPS[-1], False, 0.6); step(60)
ctrl.react('pat', pos=None, level=0); step(60)
check('a pat while she speaks does not break the clip or the state', ctrl.state == 'SPEAKING')
ctrl.react_end('pat'); ctrl.speak_end(rid=302); step(240)
check('speech ending in the middle of an adjustment fades it out', 'posture' not in track(1) and ctrl.state in ('LISTENING', 'IDLE'))
AC.POSTURE_SPEECH = False; ctrl.speak_begin(rid=303); step(60)
check('with the style off the Talk gestures play as before', track(1).startswith('Talk_'))
ctrl.speak_end(rid=303); step(120); AC.POSTURE_SPEECH = True
print('EDGE CASES', 'ok' if ok else 'FAILED')
sheet = Image.new('RGB', (560 * len(frames), 670), (20, 20, 24)); d = ImageDraw.Draw(sheet)
for i, (label, im) in enumerate(frames):
    sheet.paste(im, (560 * i, 30)); d.text((560 * i + 10, 8), label, fill=(255, 255, 255))
os.makedirs('images', exist_ok=True); sheet.save('images/161_posture_%s.png' % CHAR); print('\nsaved images/161_posture_%s.png' % CHAR)
win.close()
