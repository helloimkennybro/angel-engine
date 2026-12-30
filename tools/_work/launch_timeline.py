"""One real-window launch with voice for the launch timeline (data/launch_timeline.log): volumes 0, no speech,
quits automatically ~3 s after the voice reports ready.

Run ONLY as: caffeinate -i env ANGEL_TIMELINE=1 <python> tools/_work/launch_timeline.py
"""
import os
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
sys.path.insert(0, os.path.join(GAME, 'tools', '_work'))
import iso_env                                                  # noqa: E402
iso_env.isolate(sys.argv[1] if len(sys.argv) > 1 else 'yuuka', characters=False)   # (own copy of the data: the real settings are never touched)
from engine.app import timeline                                  # noqa: E402  (t+0 = now)

sys.argv = ['run.py']                                           # voice on, LLM autoload on
import pyglet                                                   # noqa: E402
from engine.app.audio import Audio                              # noqa: E402
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer                              # noqa: E402

win = Viewer(visible=True)
print('voice:', win.voice is not None, '| llm loading:', win.llm.loading, flush=True)
state = {'quit_at': None}


def watch(_dt):
    if state['quit_at'] is None:
        if win.voice is not None and win.voice.ready.is_set():
            state['quit_at'] = time.monotonic() + 3.0
    elif time.monotonic() >= state['quit_at']:
        timeline.mark('quit')
        win._shutdown()
        pyglet.app.exit()


pyglet.clock.schedule_interval(watch, 0.1)
pyglet.app.run()
print(timeline.PATH, flush=True)
print(open(timeline.PATH, encoding='utf-8').read(), flush=True)
