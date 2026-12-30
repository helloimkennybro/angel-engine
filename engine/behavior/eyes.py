"""
Procedural eyes, under expression.py: where the irises point between the big gaze moves, how the pupils breathe,
where the highlights sit. Rig parts (images/19, eye close-ups): per eye, *_eye_01_2 is the iris, *_eye_01_4 its
pupil, *_eye_01_5 the big white catchlight, *_eye_01_6 the small sparkle (Idle_01 twinkles the last two).

  saccades   the irises flick between fixation points on a stiff underdamped spring: a 30-40 ms jump that
             overshoots a touch and settles back (the glissade), never a slow ease. What they flick between depends
             on what she is doing:
               scan     attending to you (listening, speaking, the cursor in the window): small hops between your
                        eyes and mouth, 0.4-1.4 s each
               wander   idle: still for a few seconds, now and then an eyes-only glance aside and back
               recall   thinking: quicker hops, up and to the side
               dart     embarrassed / shy (a strong urge to look away): short fixations, quick hops, mostly down
                        and away, now and then a peek back at you
             A surprise (low saccade behavior) freezes them wide open; a big one may bring a blink.
  drift      between saccades the eyes drift a little (a slow random walk), as real fixations do.
  lead       on a big gaze shift (the head turning) the eyes get there first.
  pupils     dilate with interest, pleasure and surprise (and a head pat), narrow with anger and focus; a slow
             ~0.3 Hz hippus. Dilation is slow, narrowing quicker, as in people.
  highlights the catchlights move less than the iris (a reflection of the room's light stays put), so the eyes
             read as wet glass; they shimmer when she is flustered and grow a little when she is happy.
"""

import math

import sys

import numpy as np

from engine import pack

# fixation pattern per mode: hop size (world units), fixation time (s)
MODES = None  # character.json eyes
# pupil size per emotion at full weight (share of its size: + dilates)
PUPIL = None  # character.json eyes
SPARKLE = None  # character.json eyes: catchlight growth
SHIMMER = None  # character.json eyes: catchlight quiver



def configure(character):
    """Gaze modes, pupil / catchlight per emotion and tuning (character.json "eyes", "eyes_tuning")."""
    pack.configure(sys.modules[__name__], character.get('eyes'))
    pack.configure(Eyes, character.get('eyes_tuning'))


class Eyes:
    OMEGA, ZETA = 55.0, 0.55     # saccade spring (rad/s, damping ratio): a fast flick with a slight overshoot
    LIMIT = None  # character.json eyes_tuning: iris offset cap (world units): the iris stays inside the eye white
    EYE_LEAD = None  # character.json eyes_tuning: eyes cover this share of a gaze shift before the head catches up
    EYE_LEAD_MAX = None  # character.json eyes_tuning
    DRIFT = None  # character.json eyes_tuning: fixation drift (world units, rms-ish)
    PARALLAX = None  # character.json eyes_tuning: the catchlights keep this share of their place as the iris moves
    BIG = None  # character.json eyes_tuning: a saccade this big may bring a blink...
    BIG_BLINK = None  # character.json eyes_tuning: ...with this probability
    PUPIL_RATE = None  # character.json eyes_tuning: dilate, narrow (1/s)

    def __init__(self, rng, on_big_saccade=None):
        self.rng = rng
        self.on_big = on_big_saccade
        self.target = np.zeros(2)                    # fixation point (world units, relative to the gaze)
        self.pos = np.zeros(2)                       # the saccade spring
        self.vel = np.zeros(2)
        self.drift = np.zeros(2)
        self.timer = 1.0                             # until the next saccade
        self.mode = 'wander'
        self.away = False                            # wander: on an eyes-only glance (comes back after it)
        self.scan_spot = 0
        self.offset = np.zeros(2)                    # iris offset (world units), what apply() uses
        self.pupil = 1.0
        self.sparkle = 1.0
        self.shine = np.zeros(2)                     # catchlight offset (world units), relative to the iris
        self.t = rng.uniform(0, 50)

    # ---- fixation targets

    def _hop(self, mode, bias, still):
        """The next fixation point and how long to hold it."""
        spec, r = MODES[mode], self.rng
        amp = r.uniform(*spec['amp'])
        hold = r.uniform(*spec['fix'])
        if still:                                    # a surprise: hold the eyes where they are
            return self.target, hold
        if mode == 'scan':                           # your eyes and mouth: a small triangle
            spots = ((-1.0, 0.35), (1.0, 0.35), (0.0, -0.9))
            if r.random() < 0.65 and self.scan_spot < 2:
                self.scan_spot = 1 - self.scan_spot  # eye to eye, most often
            else:
                self.scan_spot = r.choice((0, 1, 2))
            sx, sy = spots[self.scan_spot]
            return np.array([sx, sy]) * amp * 0.6 + r.gauss(0, 0.6), hold
        if mode == 'wander':
            if self.away:                            # back to centre after a glance
                self.away = False
                return np.array([r.gauss(0, 1.0), r.gauss(0, 1.0)]), hold
            if r.random() < spec['chance']:
                self.away = True
                a = r.uniform(0, 2 * math.pi)
                return np.array([math.cos(a), 0.6 * math.sin(a)]) * amp, r.uniform(*spec['away'])
            return self.target + np.array([r.gauss(0, 1.2), r.gauss(0, 1.0)]), hold
        if mode == 'recall':
            base = bias * 8.0
            a = r.uniform(0, 2 * math.pi)
            return base + np.array([math.cos(a), math.sin(a)]) * amp * 0.6, hold
        # dart: mostly down and away, sometimes a quick peek back
        if r.random() < spec['peek']:
            return np.array([r.gauss(0, 1.5), r.gauss(0, 1.5)]), hold * 0.6
        a = r.gauss(0, 0.5)
        d = np.array([bias[0] * math.cos(a) - bias[1] * math.sin(a), bias[0] * math.sin(a) + bias[1] * math.cos(a)])
        return d * amp, hold

    # ---- per frame

    def update(self, dt, mode, bias, rate, lead_world, weights, shut=False):
        """mode: MODES key; bias: unit direction for recall / dart (world, y up); rate: saccade behavior (x);
        lead_world: how far the gaze still has to go (world units); weights: emotion -> weight (0..1)."""
        r = self.rng
        self.t += dt
        if mode != self.mode:
            self.mode, self.away = mode, False
            self.timer = min(self.timer, r.uniform(0.05, 0.25))   # the new pattern starts soon
        lead = np.asarray(lead_world, float) * self.EYE_LEAD
        n = float(np.hypot(*lead))
        if n > self.EYE_LEAD_MAX:
            lead *= self.EYE_LEAD_MAX / n
        self.timer -= dt * max(0.3, rate)
        if self.timer <= 0:
            if n > 6.0:                              # the head is still turning: the lead does the looking
                self.target, self.timer = np.zeros(2), 0.2
            else:
                old = self.target
                self.target, self.timer = self._hop(mode, bias, still=rate < 0.5)
                jump = float(np.hypot(*(self.target - old)))
                if jump > self.BIG and not shut and self.on_big and r.random() < self.BIG_BLINK:
                    self.on_big()
        steps = max(1, math.ceil(dt * 480))          # stiff spring: small steps
        h, w, z = dt / steps, self.OMEGA, self.ZETA
        for _ in range(steps):
            a = -w * w * (self.pos - self.target) - 2 * z * w * self.vel
            self.vel += a * h
            self.pos += self.vel * h
        # fixation drift: a slow random walk pulled back to the target
        self.drift += (-1.5 * self.drift) * dt + np.array([r.gauss(0, 1), r.gauss(0, 1)]) * self.DRIFT * math.sqrt(3 * dt)
        off = lead + self.pos + self.drift
        n = float(np.hypot(*off))
        if n > self.LIMIT:
            off *= self.LIMIT / n
        self.offset = off

        dil = sum(w_ * PUPIL.get(k, 0.0) for k, w_ in weights.items())
        want = 1.0 + max(-0.12, min(0.18, dil)) + 0.015 * math.sin(2 * math.pi * 0.3 * self.t)
        rate_p = self.PUPIL_RATE[0] if want > self.pupil else self.PUPIL_RATE[1]
        self.pupil += (want - self.pupil) * (1 - math.exp(-dt * rate_p))
        sp = 1.0 + min(0.15, sum(w_ * SPARKLE.get(k, 0.0) for k, w_ in weights.items()))
        self.sparkle += (sp - self.sparkle) * (1 - math.exp(-dt * 3.0))
        quiver = min(1.0, sum(w_ * SHIMMER.get(k, 0.0) for k, w_ in weights.items()))
        jitter = np.array([math.sin(self.t * 41.0) + 0.6 * math.sin(self.t * 67.0 + 1.3),
                           math.cos(self.t * 37.0 + 0.4) + 0.5 * math.sin(self.t * 59.0)]) * 0.55 * quiver
        self.shine = -self.PARALLAX * self.offset + jitter
