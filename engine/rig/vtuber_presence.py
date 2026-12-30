"""Presence: the VTuber-only "someone is really there" behaviour layer (Live2D characters; Yuuka's Spine state machine is
untouched).

A tracked streamer does not move like a camera on a gimbal. This layer sits between "where is the user's attention"
(the cursor, or nothing) and the model's head / eyes / body parameters, and gives that signal the habits of a person:

  * the EYES lead and the HEAD follows later: the head only turns once the eyes are well off centre (a dead zone), and then
    settles a little short of the eyes, like a relaxed neck;
  * micro-saccades: the eyes are never perfectly still;
  * four attention modes, chosen from how long it has been since the cursor last moved:
        track   the cursor moved a moment ago: she follows it
        attend  the cursor is still but she is engaged: eye contact, drifting a little around the screen
        drift   a while without input: her gaze wanders between points of interest and comes back to the user
        away    a long quiet: relaxed, eyes a little low, now and then a slow head tilt
  * a blink goes with a big gaze shift (people blink as they look across a room);
  * a soft lean into the direction of a turn, and a slow body sway, on the roll parameter this model actually has;
  * a thinking tilt toward the side she glances to.

Pure Python (no GL, no model): `update()` returns plain numbers, so it is easy to test headless. Tunable from the
character's own `vtuber.presence` section (character.json); every value has a default here."""
import math
import random

TRACK, ATTEND, DRIFT, AWAY = 'track', 'attend', 'drift', 'away'


class _Spring:
    """Critically damped spring (exact step); `zeta` < 1 lets it overshoot a hair, like a head settling."""
    __slots__ = ('x', 'v')

    def __init__(self, x=0.0):
        self.x, self.v = x, 0.0

    def step(self, target, omega, dt, zeta=1.0):
        # semi-implicit integration in sub-steps: stable for any frame time
        n = max(1, int(dt * 240) + 1)
        h = dt / n
        for _ in range(n):
            a = omega * omega * (target - self.x) - 2.0 * zeta * omega * self.v
            self.v += a * h
            self.x += self.v * h
        return self.x


class Presence:
    DEFAULTS = {
        'track_hold': 4.0,        # s after the last cursor movement she still counts as "tracking"
        'drift_after': 14.0,      # s without cursor movement before her gaze starts to wander
        'away_after': 70.0,       # s without input before she relaxes
        'dead_zone': 0.10,        # the head ignores gaze offsets smaller than this (0..1): the eyes do that part alone
        'head_follow': 0.85,      # how much of a gaze offset the head takes up once past the dead zone
        'head_omega': 9.0,        # how fast the head turns (rad/s): ~0.15 s to start, ~0.5 s to settle, like a real neck
        'focus_omega': 16.0,      # how fast her attention jumps to a new spot while she tracks (the eyes ride on it)
        'speak_follow': 0.65,     # how much of the pointer's direction she follows while she talks (1 = fully)
        'saccade': 0.045,         # micro-saccade size (eye range fraction)
        'sway': 1.1,              # degrees of slow body sway (roll)
        'lean': 0.9,              # degrees of body roll into a look
        'blink_on_shift': 0.55,   # chance a big gaze shift brings a blink
        'wander': 0.55,           # how far a wandering gaze goes (0..1 of the look range)
        'think_tilt': 2.2,        # degrees of roll toward the glance while she thinks
        'tilt': 1.0,              # scale of the occasional slow head tilt when relaxed (0 = never)
    }

    def __init__(self, cfg=None, seed=11):
        self.c = {**self.DEFAULTS, **(cfg or {})}
        self.rng = random.Random(seed)
        self.t = 0.0
        self.mode = ATTEND
        self.idle_for = 0.0                       # s since the cursor last moved
        self._last_target = None
        self.focus = [0.0, 0.0]                   # where her attention is (unit look vector), before the head / eye split
        self._wander_to = [0.0, 0.0]
        self._wander_left = 0.0
        self._next_wander = self.rng.uniform(2.0, 5.0)
        self._sacc = [0.0, 0.0]
        self._sacc_left = 0.0
        self._sp = {k: _Spring() for k in ('hx', 'hy', 'ex', 'ey', 'roll', 'bx', 'by', 'foc_x', 'foc_y')}
        self._head = [0.0, 0.0]                   # head target (after the dead zone), unit look vector
        self._blink_cd = 0.0
        self._prev_focus = [0.0, 0.0]
        self._tilt_t = self.rng.uniform(20.0, 40.0)
        self._tilt = 0.0
        self._tilt_hold = 0.0
        self.blink_request = False
        self._shifting = False

    # ---------------------------------------------------------------------------------------------------------- modes
    def _choose_mode(self, moved, busy):
        if moved or busy:
            self.idle_for = 0.0
        if self.idle_for < self.c['track_hold'] and self._last_target is not None:
            return TRACK
        if self.idle_for < self.c['drift_after']:
            return ATTEND
        if self.idle_for < self.c['away_after']:
            return DRIFT
        return AWAY

    def _wander(self, dt, calm):
        """Points of interest: hold a spot, return to the user, pick another, at human intervals."""
        self._next_wander -= dt
        if self._wander_left > 0.0:
            self._wander_left -= dt
            if self._wander_left <= 0.0:
                self._wander_to = [0.0, -0.03]            # back to the user
                self._next_wander = self.rng.uniform(2.5, 6.0) * (1.6 if calm else 1.0)
        elif self._next_wander <= 0.0:
            r = self.c['wander']
            ang = self.rng.uniform(0, 2 * math.pi)
            rad = self.rng.uniform(0.25, 1.0) * r
            self._wander_to = [math.cos(ang) * rad, math.sin(ang) * rad * 0.7 + 0.05]
            self._wander_left = self.rng.uniform(1.2, 3.5)
        return self._wander_to

    # ---------------------------------------------------------------------------------------------------------- frame
    def update(self, dt, target, look, state='IDLE', patting=False, speaking=False, glance=0.0):
        """target: the cursor's position or None; look: the unit look vector toward it ((0, 0) if none);
        state: the controller's state name; glance: sign of the side she looks to while thinking (-1 left, +1 right, 0 none).
        Returns a dict: look (x, y), eye (x, y), head (x, y), roll, body (x, y), blink (bool), mode."""
        c = self.c
        dt = min(dt, 0.1)
        self.t += dt
        moved = False
        if target is not None:
            moved = self._last_target is None or abs(target[0] - self._last_target[0]) + abs(target[1] - self._last_target[1]) > 2.0
        self.idle_for += dt
        mode = self._choose_mode(moved, state in ('THINKING', 'SPEAKING', 'LISTENING') or patting)
        if target is None and mode == TRACK:
            mode = ATTEND
        self._last_target = target
        self.mode = mode

        # ---- where her attention is
        if target is not None and mode == TRACK:
            want = [look[0], look[1]]
        elif mode == ATTEND:
            w = self._wander(dt, True) if target is None else [look[0] * 0.5, look[1] * 0.5]
            slow = 0.18 * math.sin(self.t * 0.31), 0.1 * math.sin(self.t * 0.23 + 1.3)
            want = [w[0] * 0.35 + slow[0], w[1] * 0.35 + slow[1] - 0.02]
        elif mode == DRIFT:
            w = self._wander(dt, False)
            want = [w[0], w[1]]
        else:                                                               # AWAY: relaxed, eyes a little low, sluggish
            w = self._wander(dt, True)
            want = [w[0] * 0.6, w[1] * 0.4 - 0.12]
        if state == 'SPEAKING':
            want = [look[0] * c['speak_follow'], look[1] * c['speak_follow'] - 0.02]   # while she talks: mostly eye contact, a good part of the follow
        elif patting:
            want = [look[0] * 0.5, look[1] * 0.5 - 0.02]                    # a hand on her head: she keeps looking at the user
        # (LISTENING and THINKING track the pointer fully, like idle: after a reply her head must keep turning with it)
        fo = c['focus_omega'] if (mode == TRACK or state in ('SPEAKING', 'LISTENING') or patting) else 3.2
        fx = self._sp['foc_x'].step(want[0], fo, dt, 0.85)
        fy = self._sp['foc_y'].step(want[1], fo, dt, 0.85)
        self.focus = [fx, fy]

        # ---- the eyes lead, the head follows past the dead zone
        mag = math.hypot(fx, fy)
        dz = c['dead_zone']
        if mag > dz:
            k = (mag - dz) / mag * c['head_follow'] / max(1e-6, 1.0 - dz)
            self._head = [fx * k, fy * k * 0.9]
        else:
            self._head = [self._head[0] * (1 - min(1.0, 2.0 * dt)), self._head[1] * (1 - min(1.0, 2.0 * dt))]
        hx = self._sp['hx'].step(self._head[0], c['head_omega'], dt, 0.85)
        hy = self._sp['hy'].step(self._head[1], c['head_omega'], dt, 0.85)

        # ---- micro-saccades
        self._sacc_left -= dt
        if self._sacc_left <= 0.0:
            s = c['saccade']
            self._sacc = [self.rng.uniform(-s, s), self.rng.uniform(-s, s) * 0.6]
            self._sacc_left = self.rng.uniform(0.35, 1.8)
        ex = self._sp['ex'].step(fx + self._sacc[0], 30.0, dt)
        ey = self._sp['ey'].step(fy + self._sacc[1], 30.0, dt)

        # ---- a blink goes with a big gaze shift
        self._blink_cd -= dt
        shift = math.hypot(fx - self._prev_focus[0], fy - self._prev_focus[1]) / max(dt, 1e-3)
        self._prev_focus = [fx, fy]
        self.blink_request = False
        big = shift > 1.6
        if big and not self._shifting and self._blink_cd <= 0.0 and self.rng.random() < c['blink_on_shift']:
            self.blink_request = True                                       # decided once per gaze shift, not every frame of it
            self._blink_cd = 1.6
        self._shifting = big

        # ---- body: lean into the look, slow sway, thinking tilt, an occasional slow head tilt when relaxed
        self._tilt_t -= dt
        if self._tilt_t <= 0.0:
            self._tilt = self.rng.choice((-1, 1)) * self.rng.uniform(1.2, 2.6) * c['tilt'] if mode in (DRIFT, AWAY) else 0.0
            self._tilt_hold = self.rng.uniform(3.0, 6.0)
            self._tilt_t = self._tilt_hold + self.rng.uniform(12.0, 30.0)
        elif self._tilt_hold > 0.0:
            self._tilt_hold -= dt
            if self._tilt_hold <= 0.0:
                self._tilt = 0.0
        sway = c['sway'] * (0.6 * math.sin(self.t * 0.37) + 0.4 * math.sin(self.t * 0.91 + 2.0))
        roll_t = sway + c['lean'] * hx * 2.2 + self._tilt
        if state == 'THINKING':
            roll_t += c['think_tilt'] * glance
        roll = self._sp['roll'].step(roll_t, 3.0, dt)
        bx = self._sp['bx'].step(hx * 0.5 + 0.12 * math.sin(self.t * 0.43), 2.2, dt)
        by = self._sp['by'].step(hy * 0.4 + 0.1 * math.sin(self.t * 0.52 + 0.7), 2.2, dt)
        return {'look': (fx, fy), 'eye': (ex, ey), 'head': (hx, hy), 'roll': roll, 'body': (bx, by),
                'blink': self.blink_request, 'mode': mode}
