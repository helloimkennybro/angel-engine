"""
Background music and her voice.

The music loops quietly and ducks (fades lower) while she talks. Her voice is the speech the voice server
generates: short WAV files played by full path, decoded fully up front (a few ms) so the audio never runs dry
mid-word under the render load. WAV and the MP3 music play with pyglet's own decoders on macOS and Windows.
(Her recordings in characters/<id>/voices are only the voice's cloning references; the app doesn't play them.)
"""

import math
import os

import pyglet

from engine import pack


class Audio:
    MUSIC = None                 # the character's music (character.json "music"); a path overrides it
    MUSIC_VOLUME = 0.25          # quiet, under everything
    DUCKED = 0.08                # music volume while she talks
    DUCK_EASE = 4.0              # how fast the music fades down / back (1/s)
    VOICE_VOLUME = 1.0
    FADE_IN = 1.6                # the music rises from silence over this many seconds at start / on a track change

    def __init__(self):
        self.music = pyglet.media.Player()
        music = pack.current().cfg.get('music')      # (a character may have none)
        path = (pack.current().path(music) if music else '') if self.MUSIC is None else self.MUSIC
        if path and os.path.isfile(path):
            self.music.queue(pyglet.media.load(path, streaming=True))
            self.music.loop = True
            self.music.volume = 0.0                  # silent first: the saved sliders arrive a moment after this object exists
            self.music.play()
        self.voice_player = None
        self.level = self.MUSIC_VOLUME
        self.music_gain = self.voice_gain = 1.0      # the settings panel's sliders (0..1)
        self.fade_t = 0.0                            # seconds since the music started; it fades in over FADE_IN

    @staticmethod
    def find_voice(path):
        """The file to play, or None if it's missing."""
        return path if path and os.path.exists(path) else None

    def voice(self, path, volume=1.0):
        """Plays a generated speech file (stops the previous one). Returns False if the file is missing."""
        if self.find_voice(path) is None:
            return False
        self.stop_voice()
        self.voice_player = pyglet.media.load(path, streaming=False).play()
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
            self.music.queue(pyglet.media.load(path, streaming=True))
            self.music.loop = True
            self.music.volume = 0.0
            self.fade_t = 0.0
            self.music.play()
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
