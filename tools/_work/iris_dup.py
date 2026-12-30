"""Frame-by-frame: is more than one iris set (default / surprise / side) attached on the same eye at once? Real window, no
voice, writes nothing. Run via run1.sh. SHOT_CHARACTER=yuuka_pajama|yuuka"""
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
CH = os.environ.get('SHOT_CHARACTER', 'yuuka_pajama')
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload', '--character', CH]
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
from engine.behavior import controller as C

win = Viewer(visible=True)
win.FPS = 60
win.ui._save = lambda _n, _d: None
ctrl = win.ctrl
state = {'wait': 0}
SETS = ('default', 'surprise', 'side')


def irises():
    """{side: [sets whose iris slot shows something]} using each slot's current attachment and alpha."""
    out = {'L': [], 'R': []}
    for s in win.model.skel.slots:
        n = s.data.name
        for side in 'LR':
            for st in SETS:
                if n == f'{side}_eye_{st}' and s.attachment is not None and s.color[3] > 0.02:
                    out[side].append(st)
    return out


def scenario(name, setup, frames, release=None, release_at=None):
    bad, total, first = 0, 0, None
    setup()
    for f in range(frames):
        if release and f == release_at:
            release()
        win.on_update(1 / 60)
        win.on_draw()
        total += 1
        d = irises()
        if len(d['L']) > 1 or len(d['R']) > 1:
            bad += 1
            first = first or (f, dict(d))
    print(('DOUBLE ' if bad else 'ok     ') + name.ljust(34), f'{bad}/{total} frames', first or '')


def settle(n=90):
    for _ in range(n):
        win.on_update(1 / 60)
        win.on_draw()


def run():
    settle(60)
    print('character', CH, '| idle sets:', irises())
    scenario('idle 3 s', lambda: None, 180)
    scenario('pat hold 2 s then release', lambda: ctrl.react('pat'), 240, lambda: ctrl.react_end('pat'), 120)
    settle(60)
    scenario('poke', lambda: ctrl.react('poke', pos=(0, 0), level=0), 150)
    settle(60)
    scenario('poke level 2', lambda: ctrl.react('poke', pos=(0, 0), level=2), 150)
    settle(60)
    scenario('spam then release', lambda: ctrl.react('spam', level=1), 200, lambda: ctrl.react_end('spam'), 100)
    settle(60)
    scenario('thinking 3 s', lambda: ctrl.enter(C.THINKING), 180)
    ctrl.enter(C.IDLE)
    settle(60)
    names = win.model.skel.data.animations
    talks = [n for n in sorted(names) if n.startswith('Talk_') and n.endswith('_M')]
    for n in talks:
        a = n[:-1] + 'A'
        clip = [n] + ([a] if a in names else [])
        scenario('clip ' + '+'.join(clip), lambda c=clip: ctrl.play_clip(c), int(min(names[n].duration, 14) * 60) + 60)
        settle(60)
    for e in sorted(C.EMOTIONS)[:14]:
        scenario('feel ' + e, lambda e=e: ctrl.feel(e, 1.0, 1.5), 150)
        ctrl.calm()
        settle(40)
    pyglet.app.exit()


def go(_dt):
    if ctrl.intro:
        return
    state['wait'] += 1
    if state['wait'] < 8:
        for _ in range(20):
            win.on_update(1 / 60)
        return
    pyglet.clock.unschedule(go)
    try:
        run()
    finally:
        pyglet.app.exit()


pyglet.clock.schedule_interval(go, 0.25)
pyglet.app.run()
