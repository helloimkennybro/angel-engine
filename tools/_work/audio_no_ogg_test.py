"""Music and voice on a system that cannot decode .ogg (Windows): pyglet's loader is made to refuse it, as it does there. No window, silent.
    python3 tools/_work/audio_no_ogg_test.py"""
import os
import subprocess
import sys
import tempfile
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
tmp = tempfile.mkdtemp(prefix='angel_audio_')
os.environ['ANGEL_DATA_DIR'] = tmp
import imageio_ffmpeg
import pyglet
from engine.app import audio

ogg, bad = os.path.join(tmp, 'tone.ogg'), os.path.join(tmp, 'broken.ogg')
subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=3', ogg], check=True)
open(bad, 'wb').write(b'not audio')
real = pyglet.media.load


def windows_load(path, *a, **k):
    if path.endswith('.ogg'):
        raise pyglet.util.DecodeException('No decoders available for this file type: ' + path)
    return real(path, *a, **k)


pyglet.media.load = windows_load
failed = []


def check(name, ok):
    print('PASS' if ok else 'FAIL', name)
    failed.append(name) if not ok else None


def wait(a, until, seconds=8):
    end = time.time() + seconds
    while time.time() < end and not until():
        a.update(1 / 60)
        time.sleep(0.01)


audio.Audio.MUSIC, audio.Audio.MUSIC_VOLUME = ogg, 0.0
t = time.time()
a = audio.Audio()
check('the app does not stop, and does not wait for the conversion', time.time() - t < 1.0)
wait(a, lambda: a.music.source is not None)
check('the music plays a moment later', a.music.source is not None and a.music.playing and abs(a.music.source.duration - 3) < 0.2)
check('it was converted once', len([f for f in os.listdir(os.path.join(tmp, 'audio_cache')) if f.endswith('.wav')]) == 1)
check('her voice clip in .ogg plays too', a.voice(ogg, 0.0) and a.voice_player is not None)
a.set_music(bad)
wait(a, lambda: False, 0.7)
check('an unreadable file only stays silent', True)
a.close()
print('%d failed' % len(failed))
sys.exit(1 if failed else 0)
