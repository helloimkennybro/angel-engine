"""
Touching her: the mouse or touchpad on the head (a pat) or the chest (a poke), between main.py's input and the
controller's reactions. Two halves:

  Touch       in the app (main thread). Turns input into events: where it landed (Model.touch_region: the hair above
              her eyes as a hull in the head bone's frame; the chest as the two jiggle circles), the point in the head
              bone's frame, and when (time.monotonic). Applies the commands that come back: react / react_end /
              pat_stroke / pat_mood / the blush / pokes / lines. Its own work per event is a hit test (microseconds).
  TouchLogic  the decisions: pats and their grace, strokes, pokes in a row, heat (escalation), counting toward lines,
              picking and cancelling lines. It runs in its own process (touch_worker.py) on its own clock, so nothing
              it does can cost the render loop a frame, and a slow frame can't delay its timers (events carry their
              time). Headless (tests) it runs inline, driven by update(dt).

  pat       press on the head, or press anywhere and slide onto it (natural on a touchpad), and hold; moving strokes
            (each stroke the head gives a little under the hand); the blush deepens as it goes on. Lifting the
            finger, sliding off her head or leaving the window pauses it; it ends after the grace unless the hand
            comes back (a click, or sliding back on while still pressed): taps in a row and strokes that slip past
            the edge are one pat. The grace adapts: 0.3 s after a held stroke (her eyes open soon after you let go),
            0.8 s after a tap (another tap is likely), and once taps have a rhythm, 1.6 x the longest recent gap
            (0.3 - 0.9 s).
  poke      a click on the chest: the bounce (jiggle) and a fluster; pokes in a row (within POKE_RUN s) escalate,
            flustered -> concerned -> annoyed. A poke during a pat ends the pat first.
  lines     head and chest are counted apart (a poke 1, a click / stroke / moment of held patting 0.5), each
            toward its own random threshold. The one that reaches it is what she talks about (touch_lines.py: 100
            head lines, 100 chest lines), from a tier that rises with each line about it she said recently.
            Lines come from shuffle bags (no repeats until a tier is used up), never while she is answering, and
            not more often than COOLDOWN. If the other place is touched before a line starts playing (the voice
            takes a moment to generate it), that line is cancelled and the new place gets its turn. The counts fade
            when the touching stops.
  spam      rapid clicks (SPAM: 5 within 1.2 s, on her head or chest) are spamming, for as long as clicks keep coming
            (SPAM_GAP). Every click still lands (a bounce, a flinch, a dip of the head); she reacts to the spamming
            itself: a little head shake and an impatient look (a pat jumps to annoyed), and a line about it (SPAM
            lines) at once, past the count, with a shorter wait (SPAM_COOLDOWN), and again every SPAM_MORE clicks
            while it goes on (never over herself: not while she is speaking).
  scaling   a pat escalates from the first click (pat_level, from `heat`: 1 per click, 0.4 per stroke, 0.3 per
            second held, capped at 10, cooling 0.25 per second without patting): content (small smile) -> flustered
            (worried brows, wavy mouth, sweat) -> annoyed (the closed furrow, a pout). Her eyes stay closed
            throughout. A head line said during a pat gets its emotion's brows and mouth from the moment it is asked
            for; the pat's end shows the level it reached.

Wire format (JSON lines, worker <-> app): events ['press', t, region, pos, local], ['drag', t, region, local],
['release', t], ['leave', t], ['status', t, busy, flustered, generating], ['said', t, token, ok], ['cancelled', t, token, ok];
commands ['react'], ['hand'] (a paused pat's hand back down), ['mood', level], ['stroke', direction], ['end'], ['poke', pos, level], ['flush', amount],
['spam', place, level], ['spam_end'], ['say', token, place, line, face_emotion or None], ['cancel', token].
"""

import json
import logging
import math
import os
import queue
import random
import re
import subprocess
import sys
import threading
import time

from engine import pack

log = logging.getLogger('yuuka.touch')
TAG = re.compile(r'\[\s*([A-Za-z_]+)(?:\s+([0-9.]+))?\s*\]')
VOICE_FACE = None  # character.json touch: as voice_worker.FACE
PLACES = None  # character.json touch
HERE = os.path.dirname(os.path.abspath(__file__))



def configure(character):
    """The character's touch places, voice-tag faces and touch tuning (character.json "touch", "touch_tuning");
    lines come from its lines.json."""
    global PLACES
    pack.configure(sys.modules[__name__], character.get('touch'))
    pack.configure(TouchLogic, character.get('touch_tuning'))
    if not is_adult(character):                      # chest touch is only for a character its package marks as an adult
        PLACES = [p for p in (PLACES or ()) if p != 'chest']


def is_adult(character):
    """character.json "adult": true. Chest touch and chest physics run only for such a character; anything else (no key, false, a
    typo) is treated as not adult."""
    cfg = getattr(character, 'cfg', character)           # (a character pack, or its character.json as a dict)
    return isinstance(cfg, dict) and cfg.get('adult') is True


class TouchLogic:
    STROKE = None  # character.json touch_tuning: mouse travel across her head (head-bone units) that counts as one stroke
    STROKE_TURN = None  # character.json touch_tuning: ...or a change of direction after this much travel
    HOLD_COUNT = None  # character.json touch_tuning: seconds of still patting that count as one more pat
    GRACE_HELD = None  # character.json touch_tuning: grace after lifting from a held pat (s)
    GRACE_TAP = None  # character.json touch_tuning: ...after a tap (pressed < TAP s): another one is likely
    TAP = None  # character.json touch_tuning
    GRACE_RANGE = None  # character.json touch_tuning: with a rhythm of taps: 1.6 x the longest of the last 3 gaps, within this
    THRESHOLD = None  # character.json touch_tuning: touches before she says something (per place, drawn again after its line)
    COOLDOWN = None  # character.json touch_tuning: at least this long between two lines (s)
    BURST_WAIT = None  # character.json touch_tuning: clicks coming this fast: a plain line waits for a pause (it may turn into a spam, whose
                                 # own line then comes at once; a poke line at the 3rd fast click held it off 3 s)
    FRESH = None  # character.json touch_tuning: a line still due (she was busy) is dropped once nothing has touched that place
                                 # for this long: it came seconds after the clicking had stopped (2026-12-10)
    DECAY = None  # character.json touch_tuning: without touching, each count drops by one every this many seconds
    RECENT = None  # character.json touch_tuning: lines about the same place within this long raise its tier
    POKE_RUN = None  # character.json touch_tuning: pokes closer together than this are "in a row"
    HEAT_LEVELS = None  # character.json touch_tuning: pat heat for level 1 (flustered) and 2 (annoyed)
    HEAT_CLICK, HEAT_STROKE = 1.0, 0.4    # per click on her head, per stroke (rubbing makes ~3 a second)
    HEAT_HOLD = None  # character.json touch_tuning: heat per second of patting, on top of the clicks and strokes
    HEAT_MAX = None  # character.json touch_tuning: (so it cools off in half a minute, however long the pat was)
    HEAT_COOL = None  # character.json touch_tuning: heat lost per second while she isn't patted
    SPAM = None  # character.json touch_tuning: this many clicks within this long (s) is spamming
    SPAM_GAP = None  # character.json touch_tuning: ...until no click comes for this long
    SPAM_COOLDOWN = None  # character.json touch_tuning: a spam line may come this soon after the last line (s)
    SPAM_MORE = None  # character.json touch_tuning: clicks of spamming before the next spam line
    SPAM_RUN = None  # character.json touch_tuning: spamming again within this long is "again" (her reaction escalates)

    def __init__(self, seed=None, now=0.0):
        self.rng = random.Random(seed)
        self.clock = now                             # seconds (time.monotonic in the worker)
        self.out = []                                # commands for the app
        self.down = False                            # the button is down (pressed in the window, not on a panel)
        self.on_head = False                         # ...and the pointer is on her head
        self.down_at = 0.0
        self.patting = False                         # a pat is on (hand on her head, or paused within the grace)
        self.release_left = 0.0                      # grace left while paused (s)
        self.released_at = None
        self.gaps = []                               # pauses bridged in this pat (s): the tapping rhythm
        self.pat_time = 0.0
        self.last_local = None                       # last pointer point on her head (head-bone frame)
        self.travel, self.heading = 0.0, None
        self.still = 0.0
        self.count = dict.fromkeys(PLACES, 0.0)
        self.need = {p: self.rng.randint(*self.THRESHOLD) for p in PLACES}
        self.due = None                              # the place she is about to talk about
        self.touched_at = dict.fromkeys(PLACES, -1e9)    # when each place was last touched
        self.waiting = None                          # (place, token, when): a line asked for, maybe not playing yet
        self.tokens = 0
        self.idle = 0.0                              # seconds since the last touch
        self.pokes, self.last_poke = 0, -1e9
        self.said = {p: [] for p in PLACES}          # times of recent lines, per place
        self.last_line = -1e9
        self.bags = {}
        self.heat = 0.0                              # how worked up the patting has made her (pat_level)
        self.busy = False                            # she is answering / her voice is playing (status from the app)
        self.generating = False                      # the brain is writing a reply: she is patted without a word (no touch line, none kept for later)
        self.flustered = False                       # a poke's fluster is on (its blush wins over the pat's)
        self.level_sent = None
        self.flush_sent = None
        self.clicks = []                             # times of recent clicks (spam)
        self.spamming = False
        self.spam_clicks = 0                         # clicks of spamming since its last line
        self.spam_runs, self.spam_last = 0, -1e9
        self.spam_place = None

    def take(self):
        out, self.out = self.out, []
        return out

    # ---- events (each brings the clock up to its time first)

    def handle(self, ev):
        kind, t = ev[0], ev[1]
        if kind == 'status':                         # (before the tick: a line came out in the very tick that
            self.busy, self.flustered = bool(ev[2]), bool(ev[3])   # told it she had started talking)
            self.generating = bool(ev[4]) if len(ev) > 4 else False
            if self.generating:
                self._drop_lines()
        self.tick(t)
        if kind == 'press':
            self.press(ev[2], ev[3], ev[4])
        elif kind == 'drag':
            self.drag(ev[2], ev[3])
        elif kind in ('release', 'leave'):
            self.release()
        elif kind == 'status':
            self.busy, self.flustered = bool(ev[2]), bool(ev[3])
            self.generating = bool(ev[4]) if len(ev) > 4 else False
        elif kind == 'said':
            if not ev[3] and self.waiting is not None and self.waiting[1] == ev[2]:
                self.waiting = None                  # nothing to cancel (no voice)
        elif kind == 'cancelled':
            if ev[3]:
                self.last_line = -1e9                # it never played: the new place may speak soon
        else:
            raise ValueError('unknown touch event %r' % kind)

    def press(self, region, pos, local):
        self.down, self.down_at = True, self.clock
        self.on_head = region == 'head'
        if region == 'head':
            self._hand_on(local, self.HEAT_CLICK)
            self._touched('head', 0.5)
        elif region == 'chest':
            self._end_pat()
            self.pokes = self.pokes + 1 if self.clock - self.last_poke < self.POKE_RUN else 1
            self.last_poke = self.clock
            self.out.append(['poke', list(pos), min(2, self.pokes - 1)])
            self._touched('chest', 1.0)
        if region is not None:
            self._click(region)

    def _click(self, where):
        """Clicks in quick succession are spamming (SPAM)."""
        now = self.clock
        self.clicks = [t for t in self.clicks if now - t < self.SPAM[1]] + [now]
        if not self.spamming and len(self.clicks) >= self.SPAM[0]:
            self.spamming = True
            self.spam_clicks = self.SPAM_MORE        # its first line is due at once
            self.spam_runs = self.spam_runs + 1 if now - self.spam_last < self.SPAM_RUN else 1
            if where == 'head':
                self.heat = max(self.heat, self.HEAT_LEVELS[1])   # a pat jumps to annoyed
                if self.patting:
                    self._send_level()
            self.out.append(['spam', where, min(2, self.spam_runs - 1)])
            if self.waiting is not None:             # a plain line not playing yet gives way to the spam's own (it
                self.out.append(['cancel', self.waiting[1]])   # came first, the spam line 3 s behind it)
                self.waiting = None
        if self.spamming:
            self.spam_place, self.spam_last = where, now
            self.spam_clicks += 1

    def drag(self, region, local):
        if not self.down:
            return
        if region != 'head':
            if self.on_head:                         # slid off her head: a pause, not the end
                self.on_head = False
                self._pause()
            return
        if not self.on_head:                         # slid (back) onto her head with the button down
            self.on_head = True
            self._hand_on(local, self.HEAT_STROKE)
            self._touched('head', 0.5)
            return
        dx, dy = local[0] - self.last_local[0], local[1] - self.last_local[1]
        self.last_local = local
        step = math.hypot(dx, dy)
        if step < 0.5:
            return
        self.still = 0.0
        heading = (dx / step, dy / step)
        turned = self.heading is not None and heading[0] * self.heading[0] + heading[1] * self.heading[1] < -0.2
        self.travel += step
        if self.travel >= self.STROKE or (turned and self.travel >= self.STROKE_TURN):
            # across her head is the bone's y axis; the head tilts a little toward the stroke
            self.out.append(['stroke', -heading[1]])
            self._heat(self.HEAT_STROKE)
            self._touched('head', 0.5)
            self.travel = 0.0
        self.heading = heading

    def release(self):
        """The button came up (or the pointer left the window): a pat pauses, and ends after the grace."""
        was_on = self.down and self.on_head
        self.down = self.on_head = False
        if was_on:
            self._pause()

    def _hand_on(self, local, heat):
        """The hand is on her head: a pat starts, or a paused one goes on."""
        self.still, self.last_local, self.travel, self.heading = 0.0, local, 0.0, None
        self._heat(heat)
        if self.patting:
            if self.release_left > 0 and self.released_at is not None:
                self.gaps = (self.gaps + [self.clock - self.released_at])[-3:]
            if self.release_left > 0:
                self.out.append(['hand'])            # the hand comes back down: she flinches again
            self.release_left = 0.0
            self.out.append(['stroke', 0.0])
        else:
            self.patting, self.pat_time, self.gaps, self.release_left = True, 0.0, [], 0.0
            self.out.append(['react'])
            self._send_level(force=True)             # from the first frame: a pat after a pat starts worked up

    def _pause(self):
        if not self.patting:
            return
        if self.gaps:
            g = min(self.GRACE_RANGE[1], max(self.GRACE_RANGE[0], 1.6 * max(self.gaps)))
        else:
            g = self.GRACE_TAP if self.clock - self.down_at < self.TAP else self.GRACE_HELD
        self.release_left, self.released_at = g, self.clock

    def _end_pat(self):
        self.release_left = 0.0
        if self.patting:
            self.patting = False
            self.level_sent = self.flush_sent = None
            self.out.append(['end'])

    # ---- clock

    def tick(self, now):
        dt = now - self.clock
        if dt <= 0:
            return
        self.clock = now
        self.idle += dt
        if self.waiting is not None and self.clock - self.waiting[2] > self.COOLDOWN:
            self.waiting = None                      # long started (or failed): nothing left to cancel
        if self.spamming and self.clock - self.clicks[-1] > self.SPAM_GAP:
            self.spamming = False
            self.out.append(['spam_end'])
        if self.patting:
            self.idle = 0.0
            self.pat_time += dt
            self._heat(self.HEAT_HOLD * dt)
            if self.release_left > 0:
                self.release_left -= dt
                if self.release_left <= 0:
                    self._end_pat()
            elif self.down and self.on_head:
                self.still += dt
                if self.still >= self.HOLD_COUNT:    # holding still on her head still counts, slowly
                    self.still = 0.0
                    self._touched('head', 0.5)
            if self.patting:
                self._send_level()
                if not self.flustered:               # the blush deepens as it goes on, and as she gets flustered
                    f = round(min(0.9, 0.3 + 0.12 * self.pat_time + 0.1 * self.pat_level()), 2)
                    if f != self.flush_sent:
                        self.flush_sent = f
                        self.out.append(['flush', f])
        else:
            self.heat = max(0.0, self.heat - self.HEAT_COOL * dt)
        if not self.patting and self.idle > self.DECAY:
            self.idle -= self.DECAY
            for p in PLACES:
                self.count[p] = max(0.0, self.count[p] - 1.0)
        self._maybe_speak()

    def _send_level(self, force=False):
        level = self.pat_level()
        if force or level != self.level_sent:
            self.level_sent = level
            self.out.append(['mood', level])

    def _heat(self, amount):
        self.heat = min(self.HEAT_MAX, self.heat + amount)

    def pat_level(self):
        """How far a pat has escalated (controller.PAT_MOOD): 0 content, 1 flustered, 2 annoyed, from the heat: every
        click and stroke from the first one, and the time held; it cools off when the patting stops."""
        return sum(self.heat >= h for h in self.HEAT_LEVELS)

    # ---- lines

    def _touched(self, where, amount):
        self.idle = 0.0
        self.touched_at[where] = self.clock
        self.count[where] += amount
        if self.due is not None and self.due != where:
            self.due = None                          # a line about the other place is stale now
        w = self.waiting
        if w is not None and w[0] != where:
            self.waiting = None
            self.out.append(['cancel', w[1]])
        if self.count[where] >= self.need[where]:
            self.due = where

    def _drop_lines(self):
        """The brain started writing: every touch line is dropped (the one waiting to play is cancelled), and the counts start again, so no
        pat quote comes out during the reply or right after it. The pat itself (her hand, her face) goes on."""
        if self.waiting is not None:
            self.out.append(['cancel', self.waiting[1]])
            self.waiting = None
        self.due = None
        self.spam_clicks = 0
        for p in self.count:
            self.count[p] = 0.0

    def _maybe_speak(self):
        if self.generating:
            self._drop_lines()                       # (a touch counted while she writes is thrown away at once)
            return
        where, now = self.due, self.clock
        spam = self.spamming and self.spam_clicks >= self.SPAM_MORE
        if spam:
            where = self.spam_place
        elif where is not None and not (where == 'head' and self.patting) and \
                now - self.touched_at[where] > self.FRESH:
            self.due = None                          # stale: you stopped touching her (count kept: the next touch
            return                                   # there brings it back)
        if where is None or self.busy or now - self.last_line < (self.SPAM_COOLDOWN if spam else self.COOLDOWN):
            return
        if not spam and len(self.clicks) >= 2 and now - self.clicks[-1] < self.BURST_WAIT:
            return                                   # (a burst of clicks: wait to see if it is a spam)
        said = self.said[where] = [t for t in self.said[where] if now - t < self.RECENT]
        tier = min(3, 1 + len(said))
        line = self.pick(where, 'spam' if spam else tier)
        if line is None:
            self.spam_clicks = 0
            self.due = None
            self.count[where] = 0.0
            self.need[where] = self.rng.randint(*self.THRESHOLD)
            return
        self.spam_clicks = 0
        said.append(now)
        self.last_line = now
        self.due = None
        self.count[where] = 0.0
        self.need[where] = self.rng.randint(*self.THRESHOLD)
        face = None
        if where == 'head' and self.patting:         # her face takes the line's emotion now, not when the voice
            m = TAG.search(line)                     # starts (it takes a moment to make)
            face = m.group(1) if m else None
        self.tokens += 1
        self.waiting = (where, self.tokens, now)
        self.out.append(['say', self.tokens, where, line, face])

    def pick(self, where, tier):
        """A line from the shuffle bag of (where, tier); tier 'spam': the SPAM lines."""
        bag = self.bags.get((where, tier))
        if not bag:
            lines = pack.current().lines
            source = (lines.get('SPAM', {}).get(where, ()) if tier == 'spam'
                      else lines.get('LINES', {}).get(where, {}).get(tier, ()))
            if not source:
                return None
            bag = list(source)
            self.rng.shuffle(bag)
            self.bags[(where, tier)] = bag
        return bag.pop()


class Touch:
    """The app's half (see the module doc). process=True: the logic runs in touch_worker.py; False (headless,
    tests), or if the worker can't start: inline, on update()'s clock."""
    SHARED = ('need', 'count', 'heat', 'last_line', 'said', 'patting', 'waiting', 'COOLDOWN', 'pokes', 'spamming')
    MAKING_MAX = 30.0                                # a line her voice no longer holds and that never started: forgotten after this (s)

    def __init__(self, model, ctrl, say, cancel=None, seed=None, process=False, pending=None):
        """say(line) -> a token for the spoken line (or None); cancel(token) -> True if it hadn't started yet;
        pending(rid) -> True while her voice is still making that line (a slow PC takes longer than MAKING_MAX)."""
        self.model, self.ctrl, self.say, self.cancel, self.pending = model, ctrl, say, cancel, pending
        self.logic, self.proc = None, None
        self.inbox = queue.Queue()                   # commands from the worker (its relay thread)
        self.rids = {}                               # line token -> the app's response id
        self.making = None                           # (rid, since): a touch line asked for that has not started playing yet
        self.status_sent = None
        self.pressed = False                         # (mirror) a press is down
        self.touched_at = -1e9                       # time.monotonic() of the last press or drag on her
        self.patting_now = False                     # (mirror) a pat is on, as the commands said
        self.last_input = -1e9
        self.t_inline = 0.0                          # the inline logic's clock (update's dt)
        if process:
            try:
                self.proc = subprocess.Popen([sys.executable, os.path.join(HERE, 'touch_worker.py'), str(seed or '')],
                                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                             encoding='utf-8', bufsize=1)
                threading.Thread(target=self._relay, name='touch-relay', daemon=True).start()
            except OSError:
                log.exception('touch worker failed to start: touch runs inline')
                self.proc = None
        if self.proc is None:
            self.logic = TouchLogic(seed)

    def __getattr__(self, name):                     # (headless: the logic's state, for tests)
        logic = self.__dict__.get('logic')
        if name in Touch.SHARED and logic is not None:
            return getattr(logic, name)
        raise AttributeError(name)

    def __setattr__(self, name, value):
        logic = self.__dict__.get('logic')
        if name in Touch.SHARED and logic is not None:
            setattr(logic, name, value)
        else:
            object.__setattr__(self, name, value)

    # ---- input (main thread)

    def press(self, pos):
        """A left press at pos (skeleton units). Returns True if it touched her."""
        region = self.model.touch_region(*pos)
        self.pressed = True
        if region is not None:
            self.touched_at = time.monotonic()
        self._send(['press', self._now(), region, [float(pos[0]), float(pos[1])], self._local(pos)])
        return region is not None

    def drag(self, pos):
        """The pointer moved with the button down."""
        if self.pressed:
            region = self.model.touch_region(*pos)
            if region is not None:
                self.touched_at = time.monotonic()
            self._send(['drag', self._now(), region, self._local(pos)])

    def release(self):
        if self.pressed:
            self.pressed = False
            self._send(['release', self._now()])

    def leave(self):
        """The pointer left the window: a pat pauses (and ends after its grace)."""
        self.pressed = False
        self._send(['leave', self._now()])

    def active(self, within=3.0):
        """She is being touched, or was within `within` seconds."""
        return self.patting_now or self.pressed or time.monotonic() - self.last_input < within

    def ask_quit(self):
        """Tell the worker to quit; returns its process to wait for (None: nothing running)."""
        if self.proc is None or self.proc.poll() is not None:
            return None
        try:
            self.proc.stdin.write('["quit"]\n')
            self.proc.stdin.flush()
        except (OSError, ValueError):
            pass
        return self.proc

    def close(self):
        p = self.ask_quit()
        if p is not None:
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                p.kill()

    def _local(self, pos):
        lx, ly = self.model.head.world_to_local(*pos)
        return [float(lx), float(ly)]

    def _now(self):
        self.last_input = time.monotonic()
        return self._clock()

    # ---- per frame (main thread)

    def update(self, dt):
        if self.logic is not None:
            self.t_inline += dt
        c = self.ctrl                                # answering, or her voice still playing
        m = self.making                              # or a line of hers still being made: her voice takes a moment (seconds on a
        if m is not None:                            # slow PC), and lines asked for meanwhile piled up and all played (2027-01-02)
            if self.pending is not None and self.pending(m[0]):
                m = self.making = (m[0], time.monotonic())          # (still in her voice: however long it takes)
            sp = c.speech
            if (sp is not None and sp.get('rid') == m[0]) or m[0] in c.retired or time.monotonic() - m[1] > self.MAKING_MAX:
                m = self.making = None
        busy = m is not None or c.state in ('THINKING', 'SPEAKING') or bool(c.chunks) or bool(c.audio and c.audio.talking())
        generating = c.state == 'THINKING' or (c.state == 'REACTING' and getattr(c, 'prev', None) == 'THINKING')
        status = (busy, c.fluster_left > 0, generating)
        if status != self.status_sent:
            self.status_sent = status
            self._send(['status', self._clock(), busy, status[1], generating])
        if self.logic is not None:
            self.logic.tick(self.t_inline)
            self._apply(self.logic.take())
        else:
            if self.proc.poll() is not None:         # the worker died: carry on inline
                log.error('touch worker exited (%s): touch runs inline', self.proc.returncode)
                self._go_inline()
                return
            while True:
                try:
                    cmds = self.inbox.get_nowait()
                except queue.Empty:
                    break
                self._apply(cmds)

    def _clock(self):
        return time.monotonic() if self.logic is None else self.t_inline

    def _go_inline(self):
        self.proc, self.t_inline = None, 0.0
        self.logic = TouchLogic()
        self.pressed = self.patting_now = False
        self.ctrl.react_end('pat')                   # (a pat the worker had on can't be ended by it any more)

    def _send(self, ev):
        if self.logic is not None:
            self.logic.handle(ev)
            self._apply(self.logic.take())
            return
        try:
            self.proc.stdin.write(json.dumps(ev) + '\n')
            self.proc.stdin.flush()
        except (OSError, ValueError):
            log.error('touch worker unreachable: touch runs inline')
            self._go_inline()

    def _relay(self):
        for line in self.proc.stdout:
            try:
                self.inbox.put(json.loads(line))
            except json.JSONDecodeError:
                log.error('touch worker sent a bad line: %r', line[:120])

    def _apply(self, cmds):
        c = self.ctrl
        for cmd in cmds:
            op = cmd[0]
            if op == 'react':
                self.patting_now = True
                c.react('pat')
            elif op == 'end':
                self.patting_now = False
                c.react_end('pat')
            elif op == 'mood':
                c.pat_mood(cmd[1])
            elif op == 'stroke':
                c.pat_stroke(cmd[1])
            elif op == 'hand':
                c.pat_hand()
            elif op == 'flush':
                if c.fluster_left <= 0 and self.patting_now:
                    c.set_features('reaction', flush=cmd[1])
            elif op == 'poke':
                self.model.jiggle.poke(*cmd[1])
                c.react('poke', tuple(cmd[1]), level=cmd[2])
            elif op == 'spam':
                c.react('spam', level=cmd[2], place=cmd[1])
            elif op == 'spam_end':
                c.react_end('spam')
            elif op == 'say':
                token, place, line, face = cmd[1:]
                if face is not None:
                    c.pat_line_face(face)
                rid = self.say(line)
                if rid is not None:
                    self.rids[token] = rid
                    self.making = (rid, time.monotonic())
                    for old in [k for k in self.rids if k < token - 8]:
                        del self.rids[old]           # (long played: nothing left to cancel)
                self._send(['said', self._clock(), token, rid is not None])
            elif op == 'cancel':
                rid = self.rids.pop(cmd[1], None)
                ok = rid is not None and self.cancel is not None and bool(self.cancel(rid))
                self._send(['cancelled', self._clock(), cmd[1], ok])
            else:
                log.error('unknown touch command %r', op)


def feel_of(line):
    """The face emotion and intensity of a line's first tag (for when there is no voice to carry it)."""
    m = TAG.search(line)
    if not m:
        return None
    name = VOICE_FACE.get(m.group(1), m.group(1))
    return name, float(m.group(2) or 0.6)
