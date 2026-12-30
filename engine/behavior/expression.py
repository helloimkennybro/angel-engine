"""
Emotion and procedural face / head motion, under the AnimationController (controller.py).

  emotions  feel('curious', 0.7, hold=3): a weight that rises quickly and recovers slowly once its hold
            ends. Weights blend: together they set continuous dials (brow height per side, iris size,
            head tilt and drop) and behavior (blink rate and length, gaze aversion and where to, saccade
            amount, gesture energy). The strongest emotion also picks the discrete face art (brows, lids,
            mouth) once it is intense enough, and every emotion adds overlay alpha (blush, sweat) in
            proportion to its weight.
  motion    the blink with Idle_01's own shape (lash travels down, brows dip, closed, back up), a slow head
            drift with still periods, pulses (nod, emphasis, notice, flinch, lean). The eyes (saccades, drift,
            lead, pupils, catchlights) live in eyes.py, lip-sync in lipsync.py.

Everything is written onto bones after AnimationState.apply() resets them, so nothing outlives its source.
Only the art and bone ranges the rig itself uses are driven (images/04-18; Idle_01 / Talk_0N_M keys).
"""

import math

import numpy as np

import sys

from engine import pack
from engine.behavior import eyes as eyes_module
from engine.behavior.eyes import Eyes

# Each emotion: face art at full intensity (a value, or [(min intensity, value), ...]), dials (brow lift
# per side in bone units, + is up; iris 0..1 shrinks the irises like Talk_04_M's 0.85; tilt degrees; drop
# units, + lowers the head), and behavior: blink (rate x), blink_len (x), avert (0..1 share of looking
# away), look (where to, relative to her gaze rest, skeleton units: x right, y up), saccade (x), energy
# (0..1 body gesture energy), rise / recover (1/s).
EMOTIONS = None  # character.json expression
THRESHOLD = None  # character.json expression: intensity at which plain face values switch in
DIALS = ('brow_l', 'brow_r', 'iris', 'tilt', 'drop')
JOINTS = ANIMS = None    # the rig's joints and animations (character.json "joints", "animations")


def configure(character):
    """The character's emotions, dial limits and tuning (character.json "expression", "expression_tuning")."""
    global JOINTS, ANIMS
    pack.configure(sys.modules[__name__], character.get('expression'))
    pack.configure(Expression, character.get('expression_tuning'))
    JOINTS, ANIMS = character.get('joints'), character.get('animations')
    eyes_module.configure(character)
DIAL_RATE = None  # character.json expression: easing (1/s)
DIAL_LIMIT = None  # character.json expression


class Expression:
    NECK_TILT = None             # character.json expression_tuning: the neck takes this share of a head tilt
    BLINK_LASH = None  # character.json expression_tuning: Idle_01's blink: the lash bones travel this far (local x) ...
    BLINK_BROW = None  # character.json expression_tuning: ... and the brows dip this much
    IRIS_SHRINK = None  # character.json expression_tuning: iris dial 1 = scale 0.85 (Talk_04_M)
    DRIFT = None  # character.json expression_tuning: head drift amplitude (degrees / units, before the state's share)
    DRIFT_SHARE = None  # character.json expression_tuning

    def __init__(self, ctrl):
        self.ctrl, sk = ctrl, ctrl.skel
        J = JOINTS                                   # the bones by role (character.json "joints")
        roles = {'head': J['head_bone'], 'neck': J['neck_bone'], 'face_frame': J['face_frame_bone']}
        for S in ('L', 'R'):
            roles.update({'brow_' + S: J['brow_bone'][S], 'lash_' + S: J['lash_bone'][S],
                          'iris_' + S: J['iris_bone'][S], 'pupil_' + S: J['pupil_bone'][S]})
            roles.update({'shine_%s_%d' % (S, i): n for i, (n, _) in enumerate(J['catchlight_bones'][S])})
        self.bones = {role: sk.find_bone(n) for role, n in roles.items()}
        self.shine = {S: [('shine_%s_%d' % (S, i), k) for i, (_, k) in enumerate(J['catchlight_bones'][S])]
                      for S in ('L', 'R')}
        names = [roles[r] for r in self.bones]
        missing = [roles[r] for r, b in self.bones.items() if b is None]
        if missing:
            raise RuntimeError('rig is missing bones: ' + ', '.join(missing))
        for name, e in EMOTIONS.items():             # every face value must be real art
            for k, v in e['face'].items():
                for _, val in (v if isinstance(v, (list, tuple)) else [(0, v)]):
                    for kk, vv in _sides(k, val):
                        ctrl._check(kk, vv)
        # animations that move the lash / brow bones themselves (their blink): leave those bones to them
        lash = {self.bones[r].index for r in ('brow_L', 'brow_R', 'lash_L', 'lash_R')}
        self.keys_lash = {n for n, a in sk.data.animations.items() if n != ANIMS['idle']
                          and any(t.kind == 'translate' and t.target in lash for t in a.timelines)}
        self.rng = ctrl.rng
        self.emotions = {}                           # name -> [weight, target, hold, source]
        self.dial = dict.fromkeys(DIALS, 0.0)
        self.pulses = []                             # [dial, amplitude, start delay, duration, elapsed]
        self.dominant = None
        self.t = self.rng.uniform(0, 100)            # head drift phase
        self.eyes = Eyes(self.rng, on_big_saccade=lambda: None if getattr(ctrl, 'touch', False) else ctrl.blink_soon())
        # (a big saccade's blink: not while touched, controller.TOUCH_SOURCES)
        self.lean = 0.0                              # sustained head lean (a pat presses it down), eased into the drop dial

    # ---- emotions

    def feel(self, name, intensity=1.0, hold=None, source='cue'):
        if name not in EMOTIONS:
            raise ValueError('unknown emotion %r (have: %s)' % (name, ', '.join(sorted(EMOTIONS))))
        if not 0.0 <= intensity <= 1.0:
            raise ValueError('intensity must be 0..1, got %r' % intensity)
        e = self.emotions.get(name)
        if e is None:
            if intensity <= 0:
                return
            e = self.emotions[name] = [0.0, 0.0, None, source]
            self._onset(name, intensity, source)
        e[1], e[2], e[3] = intensity, hold, source

    def calm(self, source=None):
        """Every emotion (or those from one source) recovers from now on, at its own pace."""
        for e in self.emotions.values():
            if source is None or e[3] == source:
                e[1], e[2] = 0.0, None

    def _onset(self, name, intensity, source='cue'):
        c = self.ctrl
        if source in ('reaction', 'touch', 'spam'):  # touch never closes her eyes (controller.TOUCH_SOURCES)
            if name == 'surprised':
                self.pulse('drop', -3.0 * intensity, 0.0, 0.35)
            return
        if name == 'surprised':                      # eyes held wide, then a blink once it lands
            c.hold_blink(0.5)
            self.pulse('drop', -3.0 * intensity, 0.0, 0.35)
        elif name == 'relieved':
            c.start_blink(scale=2.6)                 # a long, slow close: the exhale
            self.pulse('drop', 4.0 * intensity, 0.1, 0.9)
        elif name == 'playful' and intensity >= 0.7:
            c.start_blink(scale=1.8, sides=('r',))   # a wink (her right = screen left)
        elif name in ('embarrassed', 'shy'):
            c.blink_soon()

    def weight(self):
        return min(1.0, sum(e[0] for e in self.emotions.values()))

    def behavior(self, key, neutral):
        """Weight-blended behavior parameter (neutral where no emotion is felt)."""
        total = 0.0
        acc = 0.0
        for name, e in self.emotions.items():
            acc += e[0] * EMOTIONS[name].get(key, neutral)
            total += e[0]
        if total <= 0:
            return neutral
        w = min(1.0, total)
        return neutral * (1 - w) + acc / total * w

    def look(self):
        """Where emotions would look away to (weighted), or None."""
        best, v = 0.0, None
        for name, e in self.emotions.items():
            p = EMOTIONS[name].get('look')
            if p is not None and e[0] > best:
                best, v = e[0], p
        return v

    def face_layer(self):
        """Discrete features for the controller's 'emotion' layer."""
        out = {}
        dom = self.dominant
        if dom is not None:
            w = self.emotions[dom][0]
            for k, v in EMOTIONS[dom]['face'].items():
                if k in ('flush', 'sweat'):
                    continue
                val = _pick(v, w, THRESHOLD[k.rstrip('s').split('_')[0]])
                if val is not None:
                    out.update(_sides(k, val))
        for k in ('flush', 'sweat'):                 # overlays: every emotion contributes
            a = 0.0
            for name, e in self.emotions.items():
                v = EMOTIONS[name]['face'].get(k)
                if v is not None:
                    v = _pick(v, e[0], 0.0)
                    if v is not None:
                        a = max(a, v * e[0])
            if a > 0.02:
                out[k] = round(min(a, 1.0), 3)
        return out

    # ---- pulses and gestures of the face/head

    def pulse(self, dial, amplitude, delay, duration):
        self.pulses.append([dial, amplitude, delay, duration, 0.0])

    def nod(self, times=1, strength=1.0):
        for i in range(times):
            self.pulse('drop', 7.0 * strength, i * 0.42, 0.38)
            self.pulse('tilt', -0.6 * strength, i * 0.42, 0.38)

    def emphasis(self, strength=1.0):
        self.pulse('brow_l', 7.0 * strength, 0.0, 0.32)
        self.pulse('brow_r', 7.0 * strength, 0.0, 0.32)
        self.pulse('drop', 3.0 * strength, 0.04, 0.3)

    def notice(self):
        self.pulse('brow_l', 4.0, 0.0, 0.5)
        self.pulse('brow_r', 4.0, 0.0, 0.5)

    def flinch(self, brows=True):
        if brows:
            self.pulse('brow_l', 9.0, 0.0, 0.28)
            self.pulse('brow_r', 9.0, 0.0, 0.28)
        self.pulse('drop', -5.0, 0.0, 0.3)
        self.pulse('iris', 0.8, 0.0, 0.35)

    # ---- per frame

    def update(self, dt, state, talking):
        rise_default, recover_default = 6.0, 1.0
        for name in list(self.emotions):             # weights: quick onset, slow natural recovery
            e = self.emotions[name]
            if e[2] is not None:
                e[2] -= dt
                if e[2] <= 0:
                    e[1], e[2] = 0.0, None
            spec = EMOTIONS[name]
            rate = spec.get('rise', rise_default) if e[1] > e[0] else spec.get('recover', recover_default)
            e[0] += (e[1] - e[0]) * (1 - math.exp(-dt * rate))
            if e[1] == 0.0 and e[0] < 0.01:
                del self.emotions[name]
        best = max(self.emotions, key=lambda n: self.emotions[n][0], default=None)
        if best is None:
            self.dominant = None
        elif self.dominant not in self.emotions or self.emotions[best][0] > self.emotions[self.dominant][0] + 0.1:
            self.dominant = best                     # hysteresis: no flicker between close emotions
        target = dict.fromkeys(DIALS, 0.0)
        target['drop'] += self.lean
        for name, e in self.emotions.items():
            for k, v in EMOTIONS[name]['dials'].items():
                target[k] += e[0] * v
        for p in self.pulses:                        # pulses ride on top: sin bump over their duration
            p[4] += dt
            x = (p[4] - p[2]) / p[3]
            if 0 <= x <= 1:
                target[p[0]] += p[1] * math.sin(math.pi * x)
        self.pulses = [p for p in self.pulses if p[4] - p[2] < p[3]]
        self.t += dt                                 # slow drift with still periods (stillness is natural)
        t, share = self.t, self.DRIFT * self.DRIFT_SHARE.get(state, 0.0)
        env = (0.5 + 0.5 * math.sin(2 * math.pi * 0.037 * t + 1.3)) ** 2
        target['tilt'] += share * env * (0.5 * math.sin(2 * math.pi * 0.13 * t) + 0.3 * math.sin(2 * math.pi * 0.071 * t + 2.1))
        target['drop'] += share * env * 1.2 * math.sin(2 * math.pi * 0.09 * t + 0.7)
        for k in DIALS:
            lo, hi = DIAL_LIMIT[k]
            want = min(hi, max(lo, target[k]))
            self.dial[k] += (want - self.dial[k]) * (1 - math.exp(-dt * DIAL_RATE[k]))

    def eye_update(self, dt, lead_world):
        """The eyes' pattern for what she is doing now (eyes.py), then one step of it."""
        c = self.ctrl
        look = self.look()
        bias = np.zeros(2)
        if self.behavior('avert', 0.0) > 0.45 and look is not None:
            mode, bias = 'dart', np.asarray(look, float)
        elif c.state in ('LISTENING', 'SPEAKING', 'THINKING') or c.cursor_pos is not None:   # thinking: her eyes stay alive
            mode = 'scan'
        else:
            mode = 'wander'
        n = float(np.hypot(*bias))
        bias = bias / n if n > 0 else bias
        weights = {k: e[0] for k, e in self.emotions.items()}
        self.eyes.update(dt, mode, bias, self.behavior('saccade', 1.0), lead_world, weights, shut=c.shut)

    def apply(self, blink_curve, cancel_idle_lash, brow_dip=(0.0, 0.0)):
        """Bones, after AnimationState.apply(). blink_curve: (amount 0..1 per side) of the controller's blink;
        brow_dip: its brow offset per side (bone x)."""
        b = self.bones
        if cancel_idle_lash:                         # Idle_01's own blink motion is replaced by ours
            for n in ('brow_L', 'brow_R', 'lash_L', 'lash_R'):
                bone = b[n]
                bone.x, bone.y = bone.data.x, bone.data.y
        cl, cr = blink_curve
        # Our blink and an animation's own (Talk_0N_A starting with one) don't stack: the deeper of the two wins.
        deeper = lambda bone, want: min(0.0, want - min(0.0, bone.x - bone.data.x))
        b['lash_L'].x += deeper(b['lash_L'], self.BLINK_LASH * cl)
        b['lash_R'].x += deeper(b['lash_R'], self.BLINK_LASH * cr)
        b['brow_L'].x += self.dial['brow_l'] + deeper(b['brow_L'], brow_dip[0])
        b['brow_R'].x += self.dial['brow_r'] + deeper(b['brow_R'], brow_dip[1])
        s = 1.0 - self.IRIS_SHRINK * self.dial['iris']
        eyes = self.eyes
        lx, ly = _to_local(b['face_frame'], eyes.offset)          # iris offset: world -> the face frame's local
        for side in ('L', 'R'):
            iris = b['iris_' + side]
            iris.x += lx
            iris.y += ly
            iris.scale_x *= s
            iris.scale_y *= s
            pupil = b['pupil_' + side]
            pupil.scale_x *= eyes.pupil
            pupil.scale_y *= eyes.pupil
            hx, hy = _to_local(iris, eyes.shine)                  # catchlights: world -> the iris' local frame
            for n, k in self.shine[side]:
                hl = b[n]
                hl.x += hx * k
                hl.y += hy * k
                hl.scale_x *= eyes.sparkle
                hl.scale_y *= eyes.sparkle
        b['head'].rotation += self.dial['tilt']
        b['neck'].rotation += self.NECK_TILT * self.dial['tilt']
        b['head'].x -= self.dial['drop']             # the head bone's local x points up the neck


def _to_local(bone, v):
    """A world-space offset -> the bone's local frame (last frame's matrix)."""
    det = bone.a * bone.d - bone.b * bone.c
    return (v[0] * bone.d - v[1] * bone.b) / det, (v[1] * bone.a - v[0] * bone.c) / det


def _pick(v, intensity, threshold):
    if isinstance(v, (list, tuple)):
        out = None
        for t, val in v:
            if intensity >= t:
                out = val
        return out
    return v if intensity >= threshold else None


def _sides(k, v):
    if k == 'lids':
        return (('lid_l', v), ('lid_r', v))
    if k == 'brows':
        return (('brow_l', v), ('brow_r', v))
    return ((k, v),)
