"""A Live2D Cubism (VTuber) character in the app: the model, its animation players and its behaviour.

VTuberModel   the actor (stands where rig.Model stands for a Spine character): CubismModel + physics + expressions +
              blinking + breathing + the GL renderer, hit areas for touch, and the per-frame parameter pipeline.
VTuberController   the same command surface as behavior.controller.AnimationController (think, speak_begin, play_audio,
              react, feel, cursor ...), so the voice worker, the touch logic and the chat code drive it unchanged.
              What a Spine character does with animation clips, this one does with parameters: head and body angles
              follow the gaze, emotions blend into mouth / brow / eye parameters and expression files, the mouth
              follows the voice, a pat bows the head.

Everything the character looks like is data in character.json ("rig", "vtuber"); see docs/CUBISM.md."""
import itertools
import logging
import math
import os
import queue
import random
import numpy as np

from engine import pack
from engine.behavior import lipsync
from engine.behavior.controller import (IDLE, LISTENING, THINKING, SPEAKING, REACTING, INTERRUPTED, COMMANDS,
                                        RESPONSE_COMMANDS)
from engine.rig import cubism_anim as CA
from engine.rig.cubism import CubismModel
from engine.rig.cubism_gl import CubismGL
from engine.rig.cubism_physics import Physics

log = logging.getLogger('vtuber')


def _hull(p, bins=72):
    """Convex hull of a point cloud (an edge-only touch area is enough): the farthest point per angle bin first, so a
    big mesh costs a few numpy operations, then the monotone chain on those few points."""
    p = np.asarray(p, float)
    if len(p) > bins * 3:
        c = p.mean(0)
        d = p - c
        k = ((np.arctan2(d[:, 1], d[:, 0]) + np.pi) / (2 * np.pi) * bins).astype(int) % bins
        r = d[:, 0] ** 2 + d[:, 1] ** 2
        order = np.lexsort((r, k))                       # per bin, ascending radius: the last of each bin is the farthest
        last = np.r_[k[order][1:] != k[order][:-1], True]
        p = p[order[last]]
    p = sorted(set(map(tuple, p.round(2))))
    if len(p) < 3:
        return np.array(p)
    cross = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, hi = [], []
    for q in p:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], q) <= 0:
            lo.pop()
        lo.append(q)
    for q in reversed(p):
        while len(hi) >= 2 and cross(hi[-2], hi[-1], q) <= 0:
            hi.pop()
        hi.append(q)
    return np.array(lo[:-1] + hi[:-1])


def _in_hull(h, x, y):
    if len(h) < 3:
        return False
    a, b = h, np.roll(h, -1, axis=0)
    c = (b[:, 0] - a[:, 0]) * (y - a[:, 1]) - (b[:, 1] - a[:, 1]) * (x - a[:, 0])
    return bool((c >= -1e-6).all())


def _hull_distance(h, x, y):
    """Distance from (x, y) to the convex hull's outline (0 inside). Lets a touch just outside the drawn head still count."""
    if len(h) < 3:
        return float('inf')
    if _in_hull(h, x, y):
        return 0.0
    a, b = h, np.roll(h, -1, axis=0)
    ab = b - a
    t = np.clip(((x - a[:, 0]) * ab[:, 0] + (y - a[:, 1]) * ab[:, 1]) / np.maximum((ab * ab).sum(1), 1e-9), 0.0, 1.0)
    return float(np.hypot(a[:, 0] + t * ab[:, 0] - x, a[:, 1] + t * ab[:, 1] - y).min())


class _Spring:
    """Critically damped spring toward a target (exact step, any dt)."""
    __slots__ = ('x', 'v')

    def __init__(self, x=0.0):
        self.x, self.v = x, 0.0

    def step(self, target, omega, dt):
        e = self.x - target
        k = math.exp(-omega * dt)
        j = (self.v + omega * e) * dt
        self.v = (self.v - omega * j) * k
        self.x = target + (e + j) * k
        return self.x


class _HeadFrame:
    """What touch.py wants of model.head: world -> a frame centred on the head."""

    def __init__(self):
        self.cx = self.cy = 0.0

    def world_to_local(self, x, y):
        return x - self.cx, y - self.cy


class _Bone:
    def __init__(self, head):
        self.head = head

    world_x = property(lambda self: self.head.cx)
    world_y = property(lambda self: self.head.cy)


class _Skel:
    """Where the speech card asks for its anchor bone: the head."""

    def __init__(self, model):
        self.m = model

    def find_bone(self, name):
        return _Bone(self.m.head)


class _NoJiggle:
    def poke(self, *a):
        pass

    def hit(self, *a):
        return None


class _Bounce:
    """An adult Live2D character's chest poke (character.json vtuber.bounce): a sideways push on the pendulums of the model's own
    chest physics, which swing it out and settle it the way the creator tuned them (her physics3.json). Nothing is drawn or moved
    that her physics don't already move.
      y, x     output parameters of the vertical and the sideways chest physics
      kick     the push on the vertical ones; side: share of it on the sideways ones"""

    def __init__(self, physics, cfg):
        self.physics = physics
        self.y = set(cfg.get('y', ()))
        self.x = set(cfg.get('x', ()))
        self.kick = float(cfg.get('kick', 1.5))
        self.side = float(cfg.get('side', 0.35))

    def poke(self, x=0.0, y=0.0):
        self.physics.kick(self.y, self.kick)
        if self.x:
            self.physics.kick(self.x, self.kick * self.side)
        return True

    def hit(self, *a):
        return None


class _Feelings:
    """What main.py reaches through ctrl.expr: feel / calm and the dominant emotion."""

    def __init__(self, ctrl):
        self.c = ctrl

    def feel(self, name, intensity=0.6, hold=None, source='cue'):
        self.c.feel(name, intensity, hold, source)

    def calm(self, source=None):
        self.c.calm(source)

    @property
    def dominant(self):
        return self.c.dominant()

    def notice(self):
        pass


class _Lips(lipsync.Lips):
    """The voice-driven mouth opening; the rig's own mouth drawings are not used here, so no style table is needed."""

    def start(self, path, transcript, style='calm'):
        saved = lipsync.STYLES
        lipsync.STYLES = {style: None}
        try:
            return super().start(path, transcript, style)
        finally:
            lipsync.STYLES = saved


# ----------------------------------------------------------------------------------------------------------------
DEFAULT_PARAMS = {                       # which parameter does what (standard Cubism ids); character.json vtuber.params overrides
    'angle_x': 'ParamAngleX', 'angle_y': 'ParamAngleY', 'angle_z': 'ParamAngleZ',
    'body_x': 'ParamBodyAngleX', 'body_y': 'ParamBodyAngleY', 'body_z': 'ParamBodyAngleZ',
    'eye_x': 'ParamEyeBallX', 'eye_y': 'ParamEyeBallY',
    'eye_open_l': 'ParamEyeLOpen', 'eye_open_r': 'ParamEyeROpen',
    'mouth_open': 'ParamMouthOpenY', 'mouth_form': 'ParamMouthForm',
    'brow_l': 'ParamBrowLY', 'brow_r': 'ParamBrowRY', 'brow_form_l': 'ParamBrowLForm', 'brow_form_r': 'ParamBrowRForm',
}

# emotion -> parameter targets and expression files at full intensity (character.json vtuber.emotions replaces any)
DEFAULT_EMOTIONS = {
    'happy': {'mouth_form': 0.8, 'brow_l': 0.25, 'brow_r': 0.25},
    'warm': {'mouth_form': 0.5, 'brow_l': 0.1, 'brow_r': 0.1},
    'amused': {'mouth_form': 0.9, 'brow_l': 0.35, 'brow_r': -0.1},
    'playful': {'mouth_form': 0.9, 'brow_l': 0.4, 'brow_r': -0.15, 'angle_z': 4},
    'confident': {'mouth_form': 0.4, 'brow_l': -0.15, 'brow_r': -0.15, 'angle_y': 2},
    'relieved': {'mouth_form': 0.5, 'brow_l': 0.3, 'brow_r': 0.3},
    'curious': {'brow_l': 0.5, 'brow_r': 0.3, 'angle_z': 5, 'eye_y': 0.1},
    'concentrating': {'brow_l': -0.35, 'brow_r': -0.35, 'mouth_form': -0.1},
    'confused': {'brow_l': 0.5, 'brow_r': -0.2, 'mouth_form': -0.3, 'angle_z': -5},
    'skeptical': {'brow_l': 0.5, 'brow_r': -0.4, 'mouth_form': -0.2, 'angle_z': 4},
    'surprised': {'brow_l': 0.9, 'brow_r': 0.9, 'angle_y': 4},
    'embarrassed': {'mouth_form': -0.1, 'brow_l': 0.3, 'brow_r': 0.3, 'eye_x': -0.35, 'eye_y': -0.25, 'expressions': {'脸红': 1.0}},
    'shy': {'mouth_form': 0.1, 'brow_l': 0.3, 'brow_r': 0.3, 'eye_x': -0.35, 'eye_y': -0.3, 'angle_y': -3, 'expressions': {'脸红': 0.8}},
    'concerned': {'brow_l': 0.5, 'brow_r': 0.5, 'mouth_form': -0.45, 'angle_z': 4},
    'disappointed': {'brow_l': 0.2, 'brow_r': 0.2, 'mouth_form': -0.6, 'angle_y': -4},
    'frustrated': {'brow_l': -0.7, 'brow_r': -0.7, 'mouth_form': -0.35, 'expressions': {'黑脸': 0.5}},
    'impatient': {'brow_l': -0.45, 'brow_r': -0.45, 'mouth_form': -0.25, 'angle_z': -3},
    'stern': {'brow_l': -0.6, 'brow_r': -0.6, 'mouth_form': -0.2, 'angle_y': 2},
    'sad': {'brow_l': 0.4, 'brow_r': 0.4, 'mouth_form': -0.7, 'angle_y': -5, 'expressions': {'哭': 0.7}},
    'neutral': {},
}


# How she answers a pat at each level (heat: 0 content, 1 flustered, 2 annoyed) and a spam of clicks. character.json vtuber.pat_levels replaces any of
# these per level ({"0": {...}, "1": {...}, "2": {...}, "spam": {...}}), so every character escalates in her own way:
#   eye_close 0..1 (how shut the eyes are), bow (head down, degrees, negative = down), roll (head tilt into the hand), turn (head turn, + right),
#   mouth_form, brow (both brows), eye_x / eye_y (where the eyes go), shake (head shake, degrees, spam), expressions {file name: level}.
DEFAULT_PAT_LEVELS = {
    '0': {'eye_close': 0.93, 'bow': -7.5, 'roll': 3.5, 'mouth_form': 0.55},
    '1': {'eye_close': 0.5, 'bow': -9.5, 'roll': 4.5, 'mouth_form': 0.25, 'brow': 0.3, 'eye_x': -0.3, 'eye_y': -0.25},
    '2': {'eye_close': 0.1, 'bow': -3.0, 'roll': 2.0, 'turn': -9.0, 'mouth_form': -0.3, 'brow': -0.6},
    'spam': {'shake': 8.0, 'brow': -0.4, 'mouth_form': -0.3},
}


def pat_levels(v):
    """The pat table: the defaults with the character's own per-level values laid over them."""
    out = {k: dict(spec) for k, spec in DEFAULT_PAT_LEVELS.items()}
    for k, spec in (v.get('pat_levels') or {}).items():
        if k in out and isinstance(spec, dict):
            out[k] = {**out[k], **{a: b for a, b in spec.items() if not str(a).startswith('_')}}
    return out


class VTuberController:
    """Behaviour and the command surface of the app's controller, on a Cubism rig."""

    intro = False
    retired_limit = 64

    def __init__(self, model, seed=7):
        self.model = model
        self.audio = None
        self.voice = None
        self.rng = random.Random(seed)
        self.queue = queue.SimpleQueue()
        self._ids = itertools.count(1)
        self.active_rid, self.retired = None, set()
        self.dropped = 0
        self.state = IDLE
        self.prev = IDLE
        self.speech = None
        self.chunks, self.chunk_last = [], False
        self.lips = _Lips(None)
        self.expr = _Feelings(self)
        self.emotions = {}                       # name -> [level, hold_left or None, source, shown]
        self.cursor_pos = None
        self.directed = None
        self.glance = None
        self.patting = self.spamming = False
        self.pat_level = 0
        self.pat_line = None
        self.fluster_left = 0.0
        self.afterglow_left = 0.0
        self.interrupt_left = 0.0
        self.think_t = 0.0
        self.listen_left = 0.0
        self.pulses = {}                         # name -> [value, decay_s, left]
        self.layers = {}
        self.deferred = []
        self.on_complete = lambda *a, **k: None
        self.mouth_level_now = 0.0

    # ------------------------------------------------------------------ worker interface (thread-safe)
    def new_response(self):
        return next(self._ids)

    def post(self, cmd, *args, rid=None, **kwargs):
        self.queue.put((cmd, args, kwargs, rid))

    def drain(self):
        while True:
            try:
                cmd, args, kwargs, rid = self.queue.get_nowait()
            except queue.Empty:
                return
            if cmd not in COMMANDS:
                log.error('unknown command %r', cmd)
                continue
            if rid is not None:
                if rid in self.retired:
                    self.dropped += 1
                    continue
                if cmd in ('think', 'speak_begin') and rid != self.active_rid:
                    if self.active_rid is not None:
                        self._retire(self.active_rid)
                        self._silence()
                    self.active_rid = rid
                elif rid != self.active_rid:
                    self.dropped += 1
                    continue
            if cmd in RESPONSE_COMMANDS:
                kwargs['rid'] = rid
            fn = getattr(self, cmd, None)
            if fn is None:
                log.debug('command %s is not used by this rig', cmd)
                continue
            fn(*args, **kwargs)

    def cancel_pending(self, rid):
        if rid is None or (self.speech is not None and self.speech.get('rid') == rid):
            return False
        self._retire(rid)
        self.pat_line = None
        return True

    def _retire(self, rid):
        self.retired.add(rid)
        if self.voice is not None:
            self.voice.cancel(rid)

    def end_intro(self):
        pass

    # ------------------------------------------------------------------ states
    def enter(self, state, force=False):
        if state == self.state:
            return True
        old, self.state = self.state, state
        if state == REACTING:
            self.prev = old
        if state != SPEAKING:
            self.speech = None
        self.glance = None
        self.think_t = 0.0
        self.listen_left = 0.0
        if state in (LISTENING, SPEAKING):
            self._maybe_blink('blink_on_state')
        return True

    def _leave(self, dest=LISTENING):
        return self.enter(dest if dest in (IDLE, LISTENING, THINKING) else IDLE)

    def think(self, rid=None):
        if self.patting:
            return True
        return self.enter(THINKING)

    def speak_begin(self, rid=None, gesture=True):
        self.speech = {'rid': rid}
        if not self.enter(SPEAKING):
            self.speech = None
            return False
        return True

    def speak_end(self, rid=None):
        if self.speech is None or self.speech['rid'] != rid:
            return False
        self.mouth_level_now = 0.0
        self.lips.set_level(None)
        self.lips.stop()
        self.chunks.clear()
        self.chunk_last = False
        self.calm('cue')
        return self._leave(LISTENING)

    def interrupt(self):
        if self.active_rid is not None:
            self._retire(self.active_rid)
            self.active_rid = None
        self._silence()
        if self.state in (THINKING, SPEAKING):
            self.enter(INTERRUPTED)
            self.interrupt_left = 0.5
        return True

    def _silence(self):
        if self.audio:
            self.audio.stop_voice()
        self.chunks.clear()
        self.chunk_last = False
        self.lips.set_level(None)
        self.lips.stop()
        self.calm('cue')

    def gesture(self, name=None):
        self.nod(1, 0.6)

    def play_clip(self, names, mix=0.3):
        """Motion files by name: returns how many were found (the Studio's play buttons)."""
        return self.model.play_motions(list(names))

    # ------------------------------------------------------------------ feelings
    def feel(self, name, intensity=0.6, hold=None, source='cue'):
        if name not in self.model.emotions:
            name = self.model.emotion_alias.get(name, 'neutral')
        self.emotions[(name, source)] = [max(0.0, min(1.0, float(intensity))), hold, source, self.emotions.get((name, source), [0, 0, 0, 0.0])[3]]

    def calm(self, source=None):
        for k, e in self.emotions.items():
            if source in (None, e[2]):
                e[1] = 0.0

    def dominant(self):
        best, level = None, 0.0
        for (name, _), e in self.emotions.items():
            if e[3] > level:
                best, level = name, e[3]
        return best

    def pulse(self, name, value, seconds):
        self.pulses[name] = [value, seconds, seconds]

    def emphasis(self, strength=1.0):
        self.pulse('angle_y', -2.5 * strength, 0.3)

    def nod(self, times=1, strength=1.0):
        self.pulse('nod', 5.0 * strength, 0.5 * max(1, times))

    def _maybe_blink(self, key):
        """A forced blink with a per-character chance (character.json vtuber.<key>, default 1.0 = always): a face that blinks after every
        reaction reads as a tic, so a character can turn these down."""
        if self.rng.random() < float(self.model.cfg.get(key, 1.0)):
            self.model.blink.blink_now()

    def acknowledge(self):
        self.nod(1, 0.7)
        self._maybe_blink('blink_on_ack')

    def phrase_end(self):
        if self.rng.random() < self.model.cfg.get('blink_phrase_end', 0.6):
            self.model.blink.blink_now()

    def set_mouth_level(self, level, vowel=None):
        self.lips.set_level(level, vowel)

    def set_mouth(self, name):
        pass

    def set_features(self, layer='cue', hold=None, **features):
        if 'flush' in features and features['flush']:
            self.feel('embarrassed', min(1.0, float(features['flush'])), hold or 1.0, 'touch')

    def express(self, name, layer='cue', hold=None, **extra):
        self.feel(name, extra.get('intensity', 0.7), hold)

    def release_features(self, *names, layer='cue'):
        pass

    def gaze_at(self, x, y):
        self.directed = (x, y)

    def release_gaze(self):
        self.directed = None

    # ------------------------------------------------------------------ touch
    def react(self, kind, pos=None, level=0, place=None):
        if kind == 'pat':
            self.patting = True
            self.afterglow_left = 0.0
            if self.state != SPEAKING:
                self.enter(REACTING)
            self.feel('shy', 0.8, None, 'touch')
            return True
        if kind == 'poke':
            self.fluster_left = 1.6
            self.pulse('flinch', 1.0, 0.7)
            self.feel('embarrassed', (0.7, 0.8, 0.9)[min(level, 2)], 1.6, 'touch')
            if level >= 2:
                self.feel('frustrated', 0.6, 1.8, 'touch')
            if pos is not None:
                self.glance = (pos, 0.5)
            return True
        if kind == 'spam':
            self.spamming = True
            self.feel('impatient', (0.5, 0.6, 0.7)[min(level, 2)], None, 'spam')
            return True
        raise ValueError('unknown reaction %r' % kind)

    def pat_mood(self, level):
        level = max(0, min(2, int(level)))
        if level != self.pat_level:
            self.pat_level = level
            self.feel(('shy', 'embarrassed', 'frustrated')[level], (0.8, 1.0, 0.6)[level], None, 'touch')

    def pat_line_face(self, emotion):
        self.pat_line = emotion
        if emotion:
            self.feel(emotion, 0.7, 3.0, 'touch')

    def line_unspoken(self):
        self.pat_line = None

    def pat_hand(self):
        if self.patting:
            self.pulse('pat_bow', 1.0, 0.35)

    def pat_stroke(self, direction=0.0):
        if self.patting:
            self.pulse('stroke', max(-1.0, min(1.0, direction)), 0.4)

    def react_end(self, kind):
        if kind == 'spam':
            self.spamming = False
            self.calm('spam')
            return
        if kind != 'pat' or not self.patting:
            return
        self.patting = False
        self.afterglow_left = 2.0
        self.calm('touch')
        if self.state == REACTING:
            self._leave(self.prev if self.prev in (IDLE, LISTENING, THINKING) else IDLE)   # back to what she was doing (still writing a reply: still thinking)

    # ------------------------------------------------------------------ audio
    def play_audio(self, name, transcript=None, queued=False, last=False, feel=None, on_start=None):
        if not self.audio:
            return
        if queued and (self.audio.talking() or self.chunks):
            self.chunks.append((name, transcript, last, feel, on_start))
            return
        self.chunk_last = last
        if not self.audio.voice(name):
            log.warning('voice clip %r not found', name)
            return
        if on_start is not None:
            try:
                on_start()
            except Exception:
                log.exception('on_start of a speech chunk failed')
        if transcript is None:
            log.error('play_audio(%r) without a transcript: no lip-sync', name)
            return
        sp = self.speech
        if sp is not None and feel is not None and sp.get('feel') != tuple(feel):
            self.calm('cue')
            self.feel(feel[0], float(feel[1]), None, 'cue')
            sp['feel'] = tuple(feel)
        self.lips.start(self.audio.find_voice(name), transcript, 'calm')

    def _next_chunk(self):
        if self.chunks:
            name, transcript, last, feel, on_start = self.chunks.pop(0)
            self.play_audio(name, transcript, last=last, feel=feel, on_start=on_start)
            return
        self.chunk_last = False
        if self.speech is not None:
            self.phrase_end()
            self.speak_end(self.speech['rid'])

    # ------------------------------------------------------------------ attention
    def cursor(self, pos):
        had = self.cursor_pos is not None
        self.cursor_pos = pos
        if (pos is not None) != had and pos is not None and self.state in (IDLE, LISTENING):
            self._maybe_blink('blink_on_cursor')

    def gaze_target(self):
        if self.directed is not None:
            return self.directed
        if self.glance is not None:
            return self.glance[0]
        if self.state in (INTERRUPTED, SPEAKING):
            return None                                                  # (THINKING keeps following the pointer)
        return self.cursor_pos

    # ------------------------------------------------------------------ per frame
    def update(self, dt):
        for k in list(self.emotions):
            e = self.emotions[k]
            if e[1] is not None:
                e[1] -= dt
            want = e[0] if (e[1] is None or e[1] > 0) else 0.0
            rate = 4.0 if want > e[3] else 1.6
            e[3] += (want - e[3]) * (1 - math.exp(-rate * dt))
            if want == 0.0 and e[3] < 0.01:
                del self.emotions[k]
        for k in list(self.pulses):
            p = self.pulses[k]
            p[2] -= dt
            if p[2] <= 0:
                del self.pulses[k]
        self.fluster_left = max(0.0, self.fluster_left - dt)
        self.afterglow_left = max(0.0, self.afterglow_left - dt)
        if self.glance is not None:
            point, left = self.glance
            left -= dt
            self.glance = (point, left) if left > 0 else None
        if self.state == INTERRUPTED:
            self.interrupt_left -= dt
            if self.interrupt_left <= 0:
                self._leave(LISTENING)
        if self.state == THINKING:
            self.think_t += dt
        player = getattr(self.audio, 'voice_player', None) if self.audio else None
        self.lips.update(dt, player.time if player is not None and self.lips.track is not None else None)
        if self.audio and not self.audio.talking() and (self.chunks or self.chunk_last):
            self._next_chunk()
        self.mouth_level_now = self.lips.opening

    def pulse_value(self, name):
        p = self.pulses.get(name)
        if p is None:
            return 0.0
        x = 1.0 - p[2] / p[1]
        return p[0] * math.sin(math.pi * x) ** 2                              # up and back, smoothly

    def apply_overrides(self):
        pass


class VTuberModel:
    """The Cubism character as the viewer sees it (same surface as engine.app.main.Model)."""
    kind = 'cubism'
    WORLD = 1000.0                           # world (screen) units per canvas unit
    show_bg = True
    custom_bg = False

    def __init__(self, ctx):
        cfg = pack.current()
        rig = cfg.get('rig')
        v = cfg.cfg.get('vtuber', {})
        self.cfg = v
        self.WORLD = float(v.get('world_scale', 1000.0))
        self.cm = CubismModel(cfg.path(rig['model']))
        from engine.rig.vtuber_presence import Presence
        self.presence = Presence(v.get('presence'))                   # the VTuber-only 'someone is there' layer
        self.cm.draw_after(v.get('draw_after'))              # the character's own draw-order fixes
        self.gl = CubismGL(ctx, self.cm)
        self.params = {**DEFAULT_PARAMS, **v.get('params', {})}
        self.emotions = {**DEFAULT_EMOTIONS, **v.get('emotions', {})}
        self.pat_table = pat_levels(v)
        self._lvl = [0.0, 0.0, 0.0]                                       # eased weight of each pat level while she is patted
        self._spam_w = 0.0
        self.emotion_alias = {**{'excited': 'happy', 'reassuring': 'warm', 'annoyed': 'frustrated', 'angry': 'frustrated',
                                 'blushing': 'embarrassed', 'worried': 'concerned', 'proud': 'confident', 'tired': 'disappointed',
                                 'calm': 'neutral'}, **v.get('emotion_alias', {})}
        self.physics = None
        if rig.get('physics') and os.path.exists(cfg.path(rig['physics'])):
            self.physics = Physics(self.cm, cfg.path(rig['physics']))
            self.physics.out_scale = dict(v.get('physics_scale', {}))
        exps = []
        folder = rig.get('expressions')
        if folder and os.path.isdir(cfg.path(folder)):
            exps = [os.path.join(cfg.path(folder), f) for f in sorted(os.listdir(cfg.path(folder))) if f.endswith('.exp3.json')]
        self.expressions = CA.Expressions(exps)
        self.motions = {}
        for name, path in (rig.get('motions') or {}).items():
            if os.path.exists(cfg.path(path)):
                self.motions[name] = CA.Motion(cfg.path(path))
        self.motion = None
        self.motion_t = 0.0
        self.motion_w = 0.0
        self.motion_queue = []
        self.blink = CA.Blink(self.params['eye_open_l'], self.params['eye_open_r'], seed=3)
        self.breath = CA.Breath()
        self.breath.scale = float(v.get('breath', 1.0))
        self.head = _HeadFrame()
        from engine.behavior.touch import is_adult
        bounce = v.get('bounce')
        self.jiggle = (_Bounce(self.physics, bounce) if is_adult(cfg.cfg) and isinstance(bounce, dict) and self.physics is not None
                       else _NoJiggle())                              # (chest physics: adult characters only)
        self.skel = _Skel(self)
        self.pat_area = None
        self.base = self.cm.pdef.copy()
        self.sp = {k: _Spring() for k in ('x', 'y', 'ex', 'ey', 'z', 'bx', 'by')}
        self.look_offset = np.zeros(2)
        self.look_want = np.zeros(2)
        self.ctrl = VTuberController(self)
        self._hulls = {}
        self.max_fps = int(self.cfg.get('max_fps', 60))                    # character.json vtuber.max_fps: the frame rate this rig runs at most
        self._pat_eye = self._pat_w = 0.0                                   # eased pat envelopes (eyes fast, head slower)
        self._pat_release = False
        self._hull_age = 99
        self._t = 0.0
        self._fit_head()
        self.start_idle()

    def apply_config(self):
        """Re-read character.json + the user's overrides into the live model (the Studio's Live2D editor and undo call this through
        Viewer.reload_config): the tracking values, the emotion table, the breath and the frame cap change without a restart."""
        v = pack.current().cfg.get('vtuber', {})
        self.cfg = v
        self.presence.c = {**self.presence.DEFAULTS, **(v.get('presence') or {})}
        if self.physics is not None:
            self.physics.out_scale = dict(v.get('physics_scale', {}))
        self.emotions = {**DEFAULT_EMOTIONS, **v.get('emotions', {})}
        self.pat_table = pat_levels(v)
        self.breath.scale = float(v.get('breath', 1.0))
        self.max_fps = int(v.get('max_fps', 60))

    # -- Viewer compatibility
    def enter_idle(self):
        self.ctrl.enter(IDLE)
        self.start_idle()

    def start_idle(self):
        if 'idle' in self.motions:
            self.play_motions(['idle'])

    def play_motions(self, names):
        found = [n for n in names if n in self.motions]
        if found:
            self.motion_queue = found[1:]
            self.motion, self.motion_t, self.motion_w = self.motions[found[0]], 0.0, 0.0
        return len(found)

    def bg_outlines(self):
        return None

    def gaze_rest(self):
        return np.array([self.head.cx, self.head.cy])

    def gaze_settled(self):
        return True

    # -- hit areas (world units)
    def _part_hull(self, part_ids):
        cm = self.cm
        want = {cm.part_ids.index(p) for p in part_ids if p in cm.part_ids}
        pts = [cm.pos[i] for i in range(cm.n_meshes) if cm.mesh_vc[i] and cm.mesh_visible_part[i] in want and cm.opacity[i] > 0.05]
        return _hull(np.concatenate(pts) * self.WORLD) if pts else np.zeros((0, 2))

    def _fit_head(self):
        self.cm.update()
        self._refresh_hulls()

    def _refresh_hulls(self):
        v = self.cfg
        self._hulls = {'head': self._part_hull(v.get('head_parts', [])), 'body': self._part_hull(v.get('body_parts', []))}
        h = self._hulls['head']
        if len(h):
            c = h.mean(0)
            self.head.cx, self.head.cy = float(c[0]), float(c[1])
        self._hull_age = 0

    def on_head(self, x, y):
        pad = float(self.cfg.get('touch_pad', 30.0))                      # world units: a touch just outside the drawn hair still counts (the head moves under the pointer)
        return _hull_distance(self._hulls['head'], x, y) <= pad

    def region_at(self, x, y):
        return None

    def on_chest(self, x, y):
        """character.json vtuber.chest: circles (dx, dy from the head centre, r) over the bust, in the model's world units."""
        return any(math.hypot(x - (self.head.cx + c['dx']), y - (self.head.cy + c['dy'])) < c['r'] for c in self.cfg.get('chest', []))

    def touch_region(self, x, y):
        if self.on_head(x, y):
            return 'head'
        from engine.behavior import touch
        if 'chest' in (touch.PLACES or ()) and self.on_chest(x, y):
            return 'chest'
        return None

    # -- per frame
    def update(self, dt):
        c, cm = self.ctrl, self.cm
        self._t += dt
        c.drain()
        c.update(dt)
        P = self.params
        v = self.base.copy()
        idx = cm.param_index
        # animation
        if self.motion is not None:
            self.motion_t += dt
            self.motion_w = min(1.0, self.motion_w + dt / 0.6)
            for (tg, pid), val in self.motion.sample(self.motion_t).items():
                i = idx.get(pid)
                if tg == 'Parameter' and i is not None:
                    v[i] = v[i] + (val - v[i]) * self.motion_w
            if self.motion.finished(self.motion_t):
                if self.motion_queue:
                    self.motion, self.motion_t, self.motion_w = self.motions[self.motion_queue.pop(0)], 0.0, 0.0
                else:
                    self.motion = None
        add = {}                                                           # parameter key -> additive offsets

        def put(key, val):
            add[key] = add.get(key, 0.0) + val
        # emotions
        ex_targets = {}
        for (name, _), e in c.emotions.items():
            w = e[3]
            if w <= 0.001:
                continue
            spec = self.emotions.get(name, {})
            for key, val in spec.items():
                if key == 'expressions':
                    for en, lv in val.items():
                        ex_targets[en] = max(ex_targets.get(en, 0.0), lv * w)
                else:
                    put(key, val * w)
        self.expressions.clear()
        for en, lv in ex_targets.items():
            self.expressions.set(en, True, min(1.0, lv))
        # state posture and gaze
        st = c.state
        look_x = look_y = 0.0
        target = c.gaze_target()
        reach = float(self.cfg.get('look_reach', 900.0))
        if target is not None:
            dx, dy = target[0] - self.head.cx, target[1] - self.head.cy
            d = math.hypot(dx, dy)
            if d > 1e-6:
                k = math.tanh(d / reach) / d
                look_x, look_y = dx * k, dy * k
        if st == LISTENING:
            put('angle_y', 1.5); put('angle_z', 1.5)
        if st == INTERRUPTED:
            put('angle_y', -3.0)
        # a pat is eased in and out, never switched: the eyes close like a blink (fast) and open slowly with a blink after;
        # the head leans into the hand a little later (slower), and the smile and blush ride the same envelope
        self._pat_eye += ((1.0 if c.patting else 0.0) - self._pat_eye) * (1.0 - math.exp(-(26.0 if c.patting else 5.5) * dt))
        self._pat_w += ((1.0 if c.patting else 0.0) - self._pat_w) * (1.0 - math.exp(-(4.5 if c.patting else 2.6) * dt))
        if c.patting:
            self._pat_release = True
        elif self._pat_release and self._pat_eye < 0.2:
            self._pat_release = False
            if self.cfg.get('blink_after_pat', True):
                self.blink.blink_now()                                     # eyes open, then one soft blink, as a person does
        w, we = self._pat_w, self._pat_eye
        # her answer to the pat depends on how worked up it has made her (c.pat_level): the weights of the three levels ease into each other,
        # so content turns into flustered turns into annoyed without a cut
        for k in range(3):
            goal = 1.0 if (c.patting and c.pat_level == k) else (self._lvl[k] if not c.patting else 0.0)
            self._lvl[k] += (goal - self._lvl[k]) * (1.0 - math.exp(-5.0 * dt))
        tot = max(sum(self._lvl), 1e-6)
        mix = {}
        for k in range(3):
            for key, val in self.pat_table[str(k)].items():
                if key == 'expressions':
                    for en, lv in val.items():
                        mix.setdefault('ex', {})[en] = mix.get('ex', {}).get(en, 0.0) + lv * self._lvl[k] / max(tot, 1.0)
                else:
                    mix[key] = mix.get(key, 0.0) + val * self._lvl[k] / max(tot, 1.0)
        if w > 0.002:
            put('angle_y', (mix.get('bow', 0.0) - 2.5 * c.pulse_value('pat_bow')) * w)    # the head presses down under the hand
            put('angle_z', mix.get('roll', 0.0) * w)                                      # and tilts into it
            put('angle_x', (8.0 * c.pulse_value('stroke') + mix.get('turn', 0.0)) * w)
            put('mouth_form', mix.get('mouth_form', 0.0) * w)
            if mix.get('brow'):
                put('brow_l', mix['brow'] * w); put('brow_r', mix['brow'] * w)
            if mix.get('eye_x') or mix.get('eye_y'):
                put('eye_x', mix.get('eye_x', 0.0) * w); put('eye_y', mix.get('eye_y', 0.0) * w)
            for en, lv in (mix.get('ex') or {}).items():
                if en in self.expressions.target:
                    self.expressions.target[en] = max(self.expressions.target[en], min(1.0, lv * w))
        if we > 0.002:
            ec = mix.get('eye_close', 0.93) * we
            put('eye_open_l', -ec); put('eye_open_r', -ec)                 # eyes shut as far as this level has them, eased
        # spam: a head shake and a frown for as long as the clicks keep coming
        self._spam_w += ((1.0 if c.spamming else 0.0) - self._spam_w) * (1.0 - math.exp(-(8.0 if c.spamming else 4.0) * dt))
        sw = self._spam_w
        if sw > 0.01:
            sp = self.pat_table['spam']
            put('angle_x', sp.get('shake', 0.0) * math.sin(self._t * 14.0) * sw)
            if sp.get('brow'):
                put('brow_l', sp['brow'] * sw); put('brow_r', sp['brow'] * sw)
            put('mouth_form', sp.get('mouth_form', 0.0) * sw)
            for en, lv in (sp.get('expressions') or {}).items():
                if en in self.expressions.target:
                    self.expressions.target[en] = max(self.expressions.target[en], min(1.0, lv * sw))
        flinch = c.pulse_value('flinch')
        if flinch:
            put('angle_y', 8.0 * flinch); put('angle_x', -5.0 * flinch); put('body_y', -3.0 * flinch)
        put('angle_y', -c.pulse_value('nod'))
        if c.pulses.get('angle_y'):
            put('angle_y', c.pulse_value('angle_y'))
        # mouth follows the voice
        mo = c.mouth_level_now
        if st == SPEAKING or mo > 0.01:
            put('angle_y', -2.0 * mo)                                      # a slight dip with the open vowels
            put('angle_x', 1.2 * math.sin(self._t * 1.3) * (1.0 if st == SPEAKING else 0.0))
        # springs for head / eyes / body toward (gaze + offsets)
        W = float(self.cfg.get('look_omega', 9.0))
        R = self.cfg.get('look', {'angle_x': 26.0, 'angle_y': 18.0, 'eye_x': 0.9, 'eye_y': 0.7, 'body_x': 8.0, 'body_y': 5.0})
        glance = -1.0 if (add.get('eye_x', 0.0) < 0) else (1.0 if add.get('eye_x', 0.0) > 0 else 0.0)
        pr = self.presence.update(dt, target, (look_x, look_y), st, c.patting, st == SPEAKING, 0.0)
        if pr['blink']:
            self.blink.blink_now()
        hx, hy = pr['head']; fx, fy = pr['eye']; bx_u, by_u = pr['body']
        ax = self.sp['x'].step(hx * R['angle_x'] + add.get('angle_x', 0.0), W * 1.6, dt)
        ay = self.sp['y'].step(hy * R['angle_y'] + add.get('angle_y', 0.0), W * 1.6, dt)
        ex = self.sp['ex'].step(fx * R['eye_x'] + add.get('eye_x', 0.0), W * 2.4, dt)
        ey = self.sp['ey'].step(fy * R['eye_y'] + add.get('eye_y', 0.0), W * 2.4, dt)
        bx = self.sp['bx'].step(bx_u * R['body_x'] + add.get('body_x', 0.0), W * 0.6, dt)
        by = self.sp['by'].step(by_u * R['body_y'] + add.get('body_y', 0.0), W * 0.6, dt)
        # head roll: AngleZ is only an INPUT on this model (its physics turn it into the body-Z roll with inertia):
        # presence roll + the emotions' tilts
        az = self.sp['z'].step(pr['roll'] * 6.0 + add.get('angle_z', 0.0), W * 0.8, dt)       # (the physics scale it down)
        self.look_offset = np.array(pr['look'])
        self.look_want = self.look_offset

        def setp(key, val, mode='set'):
            i = idx.get(P.get(key, ''))
            if i is not None:
                v[i] = min(max(val if mode == 'set' else v[i] + val, cm.pmin[i]), cm.pmax[i])
        setp('angle_x', ax, 'add'); setp('angle_y', ay, 'add'); setp('angle_z', az, 'add')
        setp('eye_x', ex, 'add'); setp('eye_y', ey, 'add')
        setp('body_x', bx, 'add'); setp('body_y', by, 'add')
        for key in ('brow_l', 'brow_r', 'brow_form_l', 'brow_form_r'):
            if key in add:
                setp(key, add[key], 'add')
        setp('mouth_form', add.get('mouth_form', 0.0), 'add')
        setp('mouth_open', mo, 'add')
        for key in ('eye_open_l', 'eye_open_r'):
            if key in add:
                setp(key, add[key], 'add')
        # write into the model (only what changed), then the players that act on the live values
        changed = np.nonzero(v != cm.value)[0]
        if len(changed):
            cm.value[changed] = v[changed]
            cm._dirty.update(int(i) for i in changed)
        self.expressions.update(dt)
        self.expressions.apply(cm)
        self.blink.update(dt, cm)
        self.breath.update(dt, cm)
        if self.physics is not None:
            self.physics.evaluate(dt)
        cm.update()
        self._hull_age += 1
        if self._hull_age >= 6 or c.patting:
            self._refresh_hulls()

    def draw(self, view):
        """view = (sx, sy, ox, oy): world units -> NDC (the viewer's frame_view); the model is drawn in canvas units."""
        self.gl.draw((view[0] * self.WORLD, view[1] * self.WORLD, view[2], view[3]))
