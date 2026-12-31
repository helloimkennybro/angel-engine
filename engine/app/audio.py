"""
Background music and her voice.

The music loops quietly and ducks (fades lower) while she talks. Her voice is the speech the voice server
generates: short WAV files played by full path, decoded fully up front (a few ms) so the audio never runs dry
mid-word under the render load. WAV plays everywhere; a format this system has no decoder for (.ogg on Windows) is turned into a WAV
once by the bundled ffmpeg and kept in data/audio_cache.
(Her recordings in characters/<id>/voices are only the voice's cloning references; the app doesn't play them.)
"""

import hashlib
import math
import os
import queue
import subprocess
import threading

import pyglet

from engine import pack, paths


def as_wav(path):
    """The WAV copy of an audio file (made on first use). Raises when ffmpeg cannot read it."""
    st = os.stat(path)
    key = hashlib.sha1(('%s|%d|%d' % (os.path.abspath(path), st.st_size, st.st_mtime_ns)).encode('utf-8')).hexdigest()[:20]
    folder = os.path.join(paths.DATA, 'audio_cache')
    out = os.path.join(folder, key + '.wav')
    if not os.path.isfile(out):
        import imageio_ffmpeg
        os.makedirs(folder, exist_ok=True)
        part = '%s.%d.part' % (out, threading.get_ident())
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-v', 'error', '-y', '-i', path, '-c:a', 'pcm_s16le', '-f', 'wav', part],
                       check=True, stdin=subprocess.DEVNULL, capture_output=True)
        os.replace(part, out)
    return out


def load_media(path, streaming=False):
    """pyglet.media.load for any format, on every system."""
    try:
        return pyglet.media.load(path, streaming=streaming)
    except Exception:                                # no decoder here: DecodeException, or a system one that gave up
        return pyglet.media.load(as_wav(path), streaming=streaming)


class Audio:
    MUSIC = None                 # the character's music (character.json "music"); a path overrides it
    MUSIC_VOLUME = 0.25          # quiet, under everything
    DUCKED = 0.08                # music volume while she talks
    DUCK_EASE = 4.0              # how fast the music fades down / back (1/s)
    VOICE_VOLUME = 1.0
    FADE_IN = 1.6                # the music rises from silence over this many seconds at start / on a track change

    def __init__(self):
        self.music = pyglet.media.Player()
        self.converted = queue.Queue()               # (wanted path, its WAV) from the converter thread
        self.wanted = None                           # the track that should be playing
        music = pack.current().cfg.get('music')      # (a character may have none)
        path = (pack.current().path(music) if music else '') if self.MUSIC is None else self.MUSIC
        if path and os.path.isfile(path):
            self._start_music(path)
        self.voice_player = None
        self.level = self.MUSIC_VOLUME
        self.music_gain = self.voice_gain = 1.0      # the settings panel's sliders (0..1)
        self.fade_t = 0.0                            # seconds since the music started; it fades in over FADE_IN

    def _start_music(self, path):
        """Loop a track, silent at first (it fades in). One this system cannot decode is converted meanwhile and starts a moment later."""
        self.wanted = path
        try:
            source = pyglet.media.load(path, streaming=True)
        except Exception:
            def work():
                try:
                    self.converted.put((path, as_wav(path)))
                except Exception as ex:
                    print('music: %s cannot be played (%s)' % (os.path.basename(path), ex))
            threading.Thread(target=work, name='music-convert', daemon=True).start()
            return
        self._loop(source)

    def _loop(self, source):
        self.music.queue(source)
        self.music.loop = True
        self.music.volume = 0.0                      # silent first: the saved sliders arrive a moment after this object exists
        self.fade_t = 0.0
        self.music.play()

    @staticmethod
    def find_voice(path):
        """The file to play, or None if it's missing."""
        return path if path and os.path.exists(path) else None

    def voice(self, path, volume=1.0):
        """Plays a generated speech file (stops the previous one). Returns False if the file is missing."""
        if self.find_voice(path) is None:
            return False
        self.stop_voice()
        self.voice_player = load_media(path).play()
        self.voice_player.volume = self.VOICE_VOLUME * volume * self.voice_gain
        return True

    def set_music(self, path):
        """Loop another track (a file of the user's), or the character's own when path is empty."""
        music = pack.current().cfg.get('music')
        path = path or (pack.current().path(music) if music else '')
        if not path or not os.path.isfile(path):
            return False
        try:
            self.music.pause()
            self.music.next_source()
            self._start_music(path)
            return True
        except Exception:
            return False

    def close(self):
        """Quitting: silence now (the music and her voice), before the window goes."""
        self.stop_voice()
        try:
            self.music.pause()
            self.music.delete()
        except Exception:
            pass

    def stop_voice(self):
        if self.voice_player is not None:
            self.voice_player.pause()
            self.voice_player.delete()
            self.voice_player = None

    def talking(self):
        """True while the voice file still has audio. Some pyglet/OpenAL builds keep .playing True after the
        source ends (the player clock runs past the duration), so the duration is the backstop."""
        p = self.voice_player
        if p is None or not p.playing:
            return False
        src = p.source
        dur = getattr(src, 'duration', None) if src is not None else None
        return dur is None or p.time < dur - 0.02

    def update(self, dt):
        while not self.converted.empty():
            path, wav = self.converted.get_nowait()
            if path == self.wanted:                  # (not another track chosen meanwhile)
                self._loop(pyglet.media.load(wav, streaming=True))
        talking = self.talking()
        if self.voice_player is not None and not talking:
            self.voice_player.delete()
            self.voice_player = None
        target = self.DUCKED if talking else self.MUSIC_VOLUME
        self.level += (target - self.level) * (1 - math.exp(-dt * self.DUCK_EASE))
        self.fade_t += dt
        k = min(1.0, self.fade_t / self.FADE_IN)
        self.music.volume = self.level * self.music_gain * k * k * (3 - 2 * k)      # smoothstep
        if self.voice_player is not None:
            self.voice_player.volume = self.VOICE_VOLUME * self.voice_gain
