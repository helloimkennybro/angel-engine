"""
Yuuka's behavior and face controller.

Behavior (what she is doing) and face (how she looks) are separate:

  state     IDLE, LISTENING, THINKING, SPEAKING, REACTING, INTERRUPTED. Decides track 1/2 animations
            (body gestures, authored face animations) and autonomous gaze. Changes follow TRANSITIONS.
  features  brow_l, brow_r, lid_l, lid_r, mouth, flush, sweat. Each is resolved on its own, highest
            layer first: reaction > cue > emotion > base (the state's default) > the animations.
            Setting one never touches the others; releasing one hands it back to the layer below.
  emotions  expression.py: blended emotion weights with intensity drive the 'emotion' layer, continuous
            dials (brows, irises, head), blink / gaze behavior and gesture energy; plus the authored-shape
            blink, eye lead and micro-saccades, head drift and pulses, and lip-sync.

Ownership in the frame (main.py Model.update):
  drain()            worker commands, on the main thread
  update(dt)         timers: feature staging, overlay fades, blinks, glances, interruption beat
  AnimationState     update + apply (apply resets to the setup pose, then plays tracks 0-2)
  apply_overrides()  features, blink and mouth onto the slots, every frame (apply() just wiped them)
  gaze               Model's look math, aimed at gaze_target()
  update_world()

Track 0 (Start_Idle_01 -> Idle_01) is never touched here. Background threads may only call post() and
new_response(); every other method runs on the main thread.
"""

import itertools
import logging
import math
import queue
import random
import sys

from engine import pack
from engine.behavior import expression, lipsync
from engine.behavior.expression import EMOTIONS, Expression
from engine.behavior.lipsync import CURVE, STYLES, Lips
from engine.rig.spine import Animation, Track, _bezier_percent

log = logging.getLogger('yuuka.controller')

IDLE, LISTENING, THINKING, SPEAKING, REACTING, INTERRUPTED = (
    'IDLE', 'LISTENING', 'THINKING', 'SPEAKING', 'REACTING', 'INTERRUPTED')
TRANSITIONS = {
    IDLE: {LISTENING, THINKING, SPEAKING, REACTING},
    LISTENING: {IDLE, THINKING, SPEAKING, REACTING},
    THINKING: {IDLE, LISTENING, SPEAKING, REACTING, INTERRUPTED},
    SPEAKING: {IDLE, LISTENING, THINKING, REACTING, INTERRUPTED},   # THINKING: a newer response took over
    REACTING: {IDLE, LISTENING, THINKING, SPEAKING, INTERRUPTED},   # a new behavior cuts a reaction short
    INTERRUPTED: {IDLE, LISTENING, THINKING, SPEAKING},
}
STATES = (IDLE, LISTENING, THINKING, SPEAKING, REACTING, INTERRUPTED)
DEFAULT_TRANSITIONS = {k: set(v) for k, v in TRANSITIONS.items()}      # what a character gets that sets none of its own


def normalize_transitions(table):
    """{state: set of states} from whatever character.json holds: unknown names are dropped, a state the data does not
    mention keeps its shipped row. (The Studio's States tab edits character.json controller.TRANSITIONS.)"""
    out = {}
    for s in STATES:
        row = table.get(s) if isinstance(table, dict) else None
        out[s] = {x for x in row if x in STATES and x != s} if isinstance(row, (list, tuple, set)) else set(DEFAULT_TRANSITIONS[s])
    return out

# Verified attachments (images/04-18). L_ = her left = screen right.
# The *_Eyebrows_1 slots hold the lash/lid line; the real eyebrows are *_T_Eyebrows_1.
LASH = None  # character.json controller
LID = None  # character.json controller
BROWS = None  # character.json controller: *_T_Eyebrows_1 .. _7
MOUTHS = None  # character.json controller
OVERLAYS = None  # character.json controller
FEATURES = ('brow_l', 'brow_r', 'lid_l', 'lid_r', 'mouth', 'flush', 'sweat')

# Starting points taken from the authored face combinations (images/18); free to mix and override.
EXPRESSIONS = None  # character.json controller
STATE_FACE = None  # character.json controller: base layer per state (empty: animations decide)

GESTURES = None  # character.json controller: Talk_06_M swaps face art
LID_SLOTS = None  # character.json controller
FACE_GROUPS = None  # character.json controller
FACE_SLOTS = None                                    # (from FACE_GROUPS, in configure)
# The rig's joints and animations the controller drives (character.json "joints", "animations"), set by configure:
JOINTS = None            # slot / bone / drawing names, per eye side 'L' (the character's left) and 'R'
ANIMS = None             # animation names: idle, intro, look, look_end, pat, pat_end (pairs: body, face), talk prefix
COMMANDS = {'enter', 'think', 'speak_begin', 'speak_end', 'interrupt', 'gesture', 'set_features',
            'express', 'release_features', 'gaze_at', 'release_gaze', 'set_mouth', 'react', 'play_audio',
            'feel', 'calm', 'emphasis', 'nod', 'acknowledge', 'set_mouth_level', 'phrase_end'}
STATE_BLINK = None  # character.json controller: blink rate per state (x)
BLINK_SHAPE = None  # character.json controller: Idle_01's blink: lash travels down, closed, back open (s)
# Face changes go through a blink, as the presets do (Talk_01_M 8.43 s): lash down 0.067 s, closed until 0.233,
# open by 0.300; the brows dip -34.2 with it, hold until 0.133 and return by 0.300. Drawings swap while closed.
TRANSITION_SHAPE = None  # character.json controller
FLINCH_SHAPE = None  # character.json controller: a pat's flinch: shut as fast as a blink, squeezed a moment, opens slower (s)
# (0.23 s squeezed read as a plain blink on screen: 0.33 s reads as a flinch)
SHAPES = None                                        # (from the shapes, in configure)
TRANSITION_BROW = None  # character.json controller: brow dip (bone x) and when it starts back up (s)
# Mouth changes as in Start_Idle_01 (3.37 s / 5.57 s), on the drawing's own bone: an open drawing enters narrow and
# widens past full (sx 0.54 -> 1.10 in 0.2 s), then settles (0.567 s); an open mouth squeezes (sx -> 0.40 in 0.1 s)
# before it cuts to a closed drawing. Closed drawings cut between each other, as in Talk_0N_A.
MOUTH_IN = None  # character.json controller
MOUTH_OUT = None  # character.json controller
MOUTH_REST = None  # character.json controller
MOUTH_BONE = None  # character.json controller
# A held pat's face as it escalates (touch.py's level: how much she has been patted, from the first click). Her eyes
# stay open under the hand (the user's choice, 2026-12-10: no eye closing for touch): the pat poses' closed-eye keys
# are removed at load (PAT_EYES), she blinks as usual. Brows, mouth, sweat and blush carry it.
# Her brows are frustrated (the furrow, drawing 4) under the hand at every level, lines included (the user's ask,
# 2026-12-10: Pat_01_A's soft brows and the worried 2/1 read as her brows drooping)
FRUSTRATED_BROWS = None  # character.json controller
PAT_MOOD = None  # character.json controller
PAT_FEEL = None  # character.json controller: below the art thresholds: dials, pupils
AFTERGLOW = None  # character.json controller
AFTERGLOW_FEEL = None  # character.json controller: (not embarrassed: its onset blink came as the eyes opened)
# a line she says while being patted (eyes still closed): the brows and resting mouth of its emotion (voice tag)
LINE_FACE = None  # character.json controller
PAT_KEYS = ('mouth', 'brow_l', 'brow_r', 'sweat')
# Touch never closes her eyes (the user's choice, 2026-12-10): while a touch is on, or a feeling it started leads
# her face, her lid drawings stay as they are (no face-change blink), brow drawings fade (BROW_FADE), her blink rate
# is the plain one and a glance brings no blink; feelings from these sources start no blink (expression._onset)
TOUCH_SOURCES = ('reaction', 'touch', 'spam')
PAT_FACE = None  # character.json controller: a pat while she answers (eyes left open)
PAT_EYES = None  # character.json controller: their lash / lid / brow-offset keys removed
# brows changing other than inside a blink's closed frames (eyes held closed: a pat): they fade out, change, fade
# back in (s each way). (A dip like the presets' did nothing there: Pat_01_M already holds the brows 28 lower.)
BROW_FADE = None  # character.json controller
BLINK_HELD = None  # character.json controller: eyes closed longer than this are held closed, not blinking
POKE_MOUTH = None  # character.json controller: a poke's mouth by level (content, flustered, annoyed)
RESPONSE_COMMANDS = {'think', 'speak_begin', 'speak_end'}   # these take the response id themselves


def configure(character):
    """Take the character's rig vocabulary, faces and tuning (character.json "controller", "controller_tuning")."""
    global FACE_SLOTS, SHAPES, JOINTS, ANIMS, EMOTIONS, CURVE, STYLES, TRANSITIONS, STATE_FACE
    TRANSITIONS = {k: set(v) for k, v in DEFAULT_TRANSITIONS.items()}      # (a tweak that was removed gives these back)
    expression.configure(character)                  # (and the eyes)
    lipsync.configure(character)
    EMOTIONS, CURVE, STYLES = expression.EMOTIONS, lipsync.CURVE, lipsync.STYLES
    pack.configure(sys.modules[__name__], character.get('controller'))
    pack.configure(AnimationController, character.get('controller_tuning'))
    TRANSITIONS = normalize_transitions(TRANSITIONS)
    STATE_FACE = {s: {k: v for k, v in (STATE_FACE.get(s) or {}).items() if v is not None} for s in STATES} if STATE_FACE else {s: {} for s in STATES}   # (null: no feature)
    FACE_SLOTS = sum(FACE_GROUPS.values(), ())
    SHAPES = {'transition': TRANSITION_SHAPE, 'flinch': FLINCH_SHAPE}
    JOINTS, ANIMS = character.get('joints'), character.get('animations')


def _closed(name):
    """An eye drawing is the closed one."""
    return (name or '').endswith(JOINTS['closed_lid'])


def _face_of(body):
    """A body animation's face partner (they play as a pair: body on track 1, face on track 2)."""
    return body[:-len(ANIMS['body_suffix'])] + ANIMS['face_suffix']


def _ease_inv(f):
    """p with _ease(p) == f (by halving)."""
    lo, hi = 0.0, 1.0
    for _ in range(20):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _ease(mid) < f else (lo, mid)
    return (lo + hi) / 2


def _ease(p):
    """The presets' curve (0.25, 0, 0.75, 1) at p in 0..1."""
    return _bezier_percent(CURVE, min(max(p, 0.0), 1.0))


def _expand(features):
    """lids= / brows= shorthands -> per-side features."""
    out = {}
    for k, v in features.items():
        if k == 'lids':
            out['lid_l'] = out['lid_r'] = v
        elif k == 'brows':
            out['brow_l'] = out['brow_r'] = v
        elif k in FEATURES:
            out[k] = v
        else:
            raise ValueError('unknown face feature %r' % k)
    return out


# Response ids are unique for the whole app run, not per controller: each outfit has its own controller, and ids that
# started again at 1 after a switch met the old outfit's lines still in her voice (a line shown again and again, 2027-01-02).
_IDS = itertools.count(1)

class AnimationController:
    FADE_IN, FADE_OUT = 3.0, 1.5  # overlay alpha per second
    LASH_STEP = None  # character.json controller_tuning: the lash's fastest travel (units/s): the presets' fastest (Talk_02_A, 28.7 a frame)
    BLINK_GAP = None  # character.json controller_tuning: seconds between blinks at rate 1 (Idle_01 blinks every 3.33 s)
    GAZE_BLINK = None  # character.json controller_tuning: a gaze jump this big (units) brings a blink with this probability
    DOUBLE_BLINK = None  # character.json controller_tuning
    DOUBLE_GAP = None  # character.json controller_tuning: open between the two blinks of a double (s): shorter read as a flutter
    SKIP_MAX = None  # character.json controller_tuning: an animation's own blink skipped (it came too soon) for at most this long (s)
    FLUTTER_GAP = None  # character.json controller_tuning: no blink (but a planned double's second) until the eyes were open this long (s)
    INTERRUPT_BEAT = None  # character.json controller_tuning: pause after an interruption before listening again (s)
    AFTER_SPEECH = LISTENING  # character.json controller_tuning: the state she goes to when a response ends (IDLE / LISTENING)
    AFTER_INTERRUPT = LISTENING  # character.json controller_tuning: ... when the beat after an interruption is over
    AFTER_REACTION = 'previous'  # character.json controller_tuning: ... when a touch reaction ends (previous / IDLE / LISTENING)
    LISTEN_TIMEOUT = 0.0  # character.json controller_tuning: seconds of LISTENING before she settles to IDLE (0: never)
    LIVELY = None  # character.json controller_tuning: energy above which an answer speaks with Talk_05/06's mouth pair (05 / 08)
    GESTURE_MIX = None  # character.json controller_tuning: crossfade into / between / out of speech gestures (s, eased): a whole-body change
    POKE_HOLD = None  # character.json controller_tuning: a poke's fluster (blush, wavy mouth) lasts this long
    PAT_FLINCH = None  # character.json controller_tuning: a pat's flinch: head duck, brow squeeze (dial units), over (s)
    PAT_TAP = None  # character.json controller_tuning: a click on her head between flinches: a quick duck (drop units, s)
    FLINCH_EVERY = None  # character.json controller_tuning: at most one pat flinch this often (s): taps slower than this all flinch
    PAT_LEAN = None  # character.json controller_tuning: the head presses down under a patting hand (drop dial units)
    WARY = None  # character.json controller_tuning: a pat right after a poke: she stays wary (worried brows) this long first
    EYE_GAP = None  # character.json controller_tuning: a face-change blink waits until the eyes have been open this long (s)
    SOFT_OPEN = None  # character.json controller_tuning: eyes held closed (a pat) open with a blink's opening half this much slower (~0.2 s)
    SOFT_OPEN_AFTER = None  # character.json controller_tuning: ...when they were closed at least this long (never an ordinary blink)
    SOFT_OPEN_LEAD = None  # character.json controller_tuning: a pat's end: closed this long first (PatEnd_01_A's lids cut open at ~0.07 s)
    BLINK_GAP_MIN = None  # character.json controller_tuning: ... and a spontaneous blink this long (a planned double blink excepted)
    GATHER = None  # character.json controller_tuning: releases wait this long for each other: lids and brows go back in one blink
    AUTHORED_JOIN = None  # character.json controller_tuning: closed eyes stay closed into the animation's own blink if it's this near (s)
    AUTHORED_WAIT = None  # character.json controller_tuning: a face change waits for the animation's own blink if one comes within this (s)
    # glance targets, relative to her face's rest point (skeleton units; x right, y up on screen)
    THINK_SPOTS = None  # character.json controller_tuning
    SPEAK_ASIDE = None  # character.json controller_tuning
    # How she moves while she talks. Default (POSTURE_SPEECH false): the rig's Talk_0N gestures one after another (body and face).
    # POSTURE_SPEECH true: no talk gestures and no talk faces; her face stays on the user and her body only now and then adjusts
    # its posture, one of POSTURE_CLIPS (animations of the character: body bones only, e.g. made in the Studio's Pose tab).
    POSTURE_SPEECH = False  # character.json controller_tuning: true = the posture style above
    POSTURE_CLIPS = ()  # character.json controller_tuning: animation names, one is played now and then while she speaks
    POSTURE_FIRST = (2.5, 5.0)  # character.json controller_tuning: the first adjustment comes after this many seconds (min, max)
    POSTURE_GAP = (9.0, 18.0)  # character.json controller_tuning: seconds between adjustments, measured from the end of one (min, max)
    POSTURE_MIX = 0.6  # character.json controller_tuning: blend into / out of an adjustment (s, eased)
    SPEAK_GLANCES = True  # character.json controller_tuning: false = while she speaks she never looks away from the user
    DESK = None  # character.json controller_tuning

    def __init__(self, model, audio=None, seed=7):
        self.model, self.audio = model, audio
        self.skel, self.anim = model.skel, model.state
        self.rng = random.Random(seed)               # deterministic variation
        self.queue = queue.SimpleQueue()
        self._ids = _IDS
        self.active_rid, self.retired = None, set()
        self.state, self.prev = IDLE, IDLE
        self.listen_left = 0.0
        self.intro, self.deferred = True, []
        self.expect = {1: None, 2: None}             # animation each track should be playing
        self.speech = None                           # {'rid', 'gesture'}
        self.chunks = []                             # queued speech chunks (path, transcript, last, feel, on_start) of the response
        self.chunk_last = False                      # the playing chunk is the response's last: end speech after it
        self.gesture_turn = 0
        self.posture_left = None                     # seconds to her next posture adjustment while speaking (None: not in use)
        self.last_posture = None
        self.cursor_pos = None
        self.directed = None                         # explicit gaze target (command)
        self.glance = None                           # (point, seconds left): autonomous glance
        self.glance_timer = 0.0
        self.think_spot = 0
        self.layers = {'reaction': {}, 'cue': {}, 'emotion': {}, 'base': {}}
        self.expiry = {}                             # (layer, feature) -> seconds left
        self.shown = dict.fromkeys(FEATURES)         # what is applied (after staging)
        self.pending = {}                            # lid / brow feature -> value, applied in the next blink's closed frames
        self.mouth_now, self.mouth_tw = None, None   # mouth drawing on screen; its transition ['in'|'out', t]
        self.shut, self.since_open = False, 9.0      # eyes closed on screen last frame (anyone's doing); open for (s)
        self.shut_for = 0.0                          # ...and closed for (s)
        self.pending_age = 0.0
        self.held = {}                               # lid/brow drawings the animation changed with the eyes open
        self.last_anim = {}                          # the animation's drawings last frame, per group
        self.double_due = False
        self.queued_wink = None
        self.queued_flinch = False                   # a pat's flinch waiting for the blink in progress to open
        self.spam_place = None                       # where the spam is (touch.py)
        self.flinch_ago = 9.0                        # seconds since the last pat flinch
        self.alpha = dict.fromkeys(OVERLAYS, 0.0)    # each overlay's alpha on screen (whoever asks for it)
        self.dt = 0.0
        self.mouth_override = None                   # lip-sync channel, above every layer
        self.blink, self.blink_timer, self.blink_again, self.blink_hold = None, 2.0, False, 0.0
        self.last_gaze = None
        self.last_gesture = None
        self.interrupt_left = 0.0
        self.patting = False                         # the user is holding a head pat (touch.py)
        self.fluster_left = 0.0                      # a poke's fluster still showing (s)
        self.afterglow_left = 0.0                    # the calm after a pat (s): a poke now startles her more
        self.wary_left = 0.0                         # a pat right after a poke: wary this long before the pat face
        self.pat_level = 0                           # how far the pat has escalated (PAT_MOOD)
        self.pat_line = None                         # the face of a line she is about to say / saying while patted
        self.pat_line_left = 0.0
        self.blink_join = 0.0                        # a blink joined part way (an animation's own): where it joined
        self.open_brow = None                        # brow bones' pose when a soft opening began (they rise with it)
        self.spamming = False                        # being spammed (rapid clicks, touch.py)
        self.dropped = 0                             # stale commands discarded (for tests / debugging)
        self._verify()
        self.expr = Expression(self)
        self.lips = Lips(self.skel)                  # generated speech mouth (transcript + audio, or live level)
        self.voice = None                            # the TTS service (voice.VoiceService), when running
        # Talk_0N_M (body gestures) also key mouth flaps on these bones; generated speech replaces them
        self.mouth_bones = [self.skel.find_bone(n) for n in JOINTS['mouth_bones']]
        self.mouth_bone = {b.data.name: b for b in self.mouth_bones}
        self.brow_bones = [self.skel.find_bone(JOINTS['brow_bone'][S]) for S in ('L', 'R')]
        self.lash_bones = {S: self.skel.find_bone(JOINTS['lash_bone'][S]) for S in ('L', 'R')}
        # optional (rigs whose blink moves more than one lash bone, in x and y, by a different amount per side):
        # per side [bone, kx, ky] at a nominal lash travel v (expression_tuning BLINK_LASH units); the first is
        # lash_bone. The controller works on v alone (the lash bone's x); the bones get it back as offsets.
        axis = JOINTS.get('lash_axis')
        self.lash_axis = None if axis is None else \
            {S: [(self.skel.find_bone(n), kx, ky) for n, kx, ky in axis[S]] for S in ('L', 'R')}
        # optional: slots that always show what another one shows (semi-transparent copies over the hair)
        self.mirror_slots = [(self.skel.find_slot(a), self.skel.find_slot(b))
                             for a, b in JOINTS.get('mirror_slots', {}).items()]
        self.eye_state = {}                          # per eye: the lash and drawings on screen (_eyes_as_presets)
        self.anim_closed = False                     # the animations' own lids are shut (last frame)
        self.last_src = None
        self.mouth_drawn = None                      # the mouth drawing on screen last frame
        self.curve = (0.0, 0.0)                      # this frame's blink lash travel per side (0 open .. 1 closed)
        self.authored_close = False                  # this frame's lids are a blinking animation's own (not ours)
        self.blink_needed = False                    # an open-eye lid change is held for a blink (_eyes_as_presets)
        self.touch = False                           # this frame: a touch leads her face (_touch_face)
        data = self.skel.data                        # body energy of each speech gesture (head/neck/torso motion)
        moving = {self.skel.find_bone(n).index for n in JOINTS.get('gesture_bones', ('Neck', 'Head', 'Torso', 'Torso2'))}
        self.gesture_energy = {}
        for g in GESTURES:
            e = 0.0
            for t in data.animations[g].timelines:
                if t.kind == 'rotate' and t.target in moving:
                    e += max(t.values) - min(t.values)
            self.gesture_energy[g] = e / max(1.0, data.animations[g].duration)
        # animations that key the eyelids: those that change them blink by themselves (Talk_A, LookEnd,
        # the intro); the rest hold one frozen face (Look_01_A) and need blinks from here
        # Idle_01's own fixed blink (every 3.33 s) is replaced by ours everywhere: its keys are removed, so it can't
        # show through a blend (a track that keys the brows but not the lash, Look_01_M, let its lash dip over open
        # eyes; a track fading out let part of it through)
        data = self.skel.data
        blink_bones = {self.skel.find_bone(n).index for n in (JOINTS['lash_bone']['L'], JOINTS['lash_bone']['R'],
                                                              JOINTS['brow_bone']['L'], JOINTS['brow_bone']['R'])}
        blink_slots = {self.skel.find_slot(n).index for n in LID_SLOTS}
        # the pat poses close her eyes (lash down, closed lids, brows 28 lower; PatEnd opens them): removed too,
        # so a pat leaves her eyes open (their brow drawings stay, and fade in: BROW_FADE)
        for name in (ANIMS['idle'],) + PAT_EYES:
            a = data.animations[name]
            a.timelines = [t for t in a.timelines if not ((t.kind == 'translate' and t.target in blink_bones) or
                                                          (t.kind == 'attachment' and t.target in blink_slots))]
        data, self.keys_lids, self.blinks_itself, self.closes = self.skel.data, set(), set(), {}
        for name, a in data.animations.items():
            for t in a.timelines:
                if t.kind == 'attachment' and data.slots[t.target].name in LID_SLOTS:
                    self.keys_lids.add(name)
                    if len(set(t.values)) > 1:
                        self.blinks_itself.add(name)
                    if data.slots[t.target].name == JOINTS['lid_slot']['L']:   # when its own blinks close the eyes
                        self.closes[name] = [tm for tm, v, pv in zip(t.times, t.values, [None] + list(t.values))
                                             if _closed(v) and not _closed(pv)]

    def _verify(self):
        """Every slot and attachment used here must exist in the rig (no invented names)."""
        sk, missing = self.skel, []
        J = JOINTS
        need = {J['lash_slot']['L']: {LASH[k][0] for k in LASH}, J['lash_slot']['R']: {LASH[k][1] for k in LASH},
                J['lid_slot']['L']: {J['lid_drawing']['L'] % v for v in LID.values()},
                J['lid_slot']['R']: {J['lid_drawing']['R'] % v for v in LID.values()},
                J['brow_slot']['L']: {J['brow_drawing']['L'] % i for i in BROWS},
                J['brow_slot']['R']: {J['brow_drawing']['R'] % i for i in BROWS},
                J['mouth_slot']: set(MOUTHS), **{v: {v} for v in OVERLAYS.values()}}
        self.slots = {}
        for name, atts in need.items():
            slot = sk.find_slot(name)
            have = set(sk.skin['attachments'].get(slot.index, {})) if slot else set()
            missing += ['%s/%s' % (name, a) for a in atts - have]
            self.slots[name] = slot
        for name in FACE_SLOTS:                      # (a rig's extra face slots: copies, mirror_slots)
            if name not in self.slots:
                self.slots[name] = sk.find_slot(name)
                if self.slots[name] is None:
                    missing.append('slot ' + name)
        for name in list(GESTURES) + [_face_of(g) for g in GESTURES] + [ANIMS['idle'], ANIMS['intro']] + \
                [n for k in ('look', 'look_end', 'pat', 'pat_end') for n in ANIMS[k]]:
            if name not in sk.data.animations:
                missing.append('animation ' + name)
        if missing:
            raise RuntimeError('rig is missing: ' + ', '.join(missing))

    # ------------------------------------------------------------------ worker interface (thread-safe)

    def new_response(self):
        """A fresh response id (safe from any thread)."""
        return next(self._ids)

    def post(self, cmd, *args, rid=None, **kwargs):
        """Queue a command for the main thread (safe from any thread). Response-scoped commands carry rid."""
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
                    log.debug('dropped %s from retired response %s', cmd, rid)
                    continue
                if cmd in ('think', 'speak_begin') and rid != self.active_rid:
                    if self.active_rid is not None:          # a newer response replaces the old one
                        self._retire(self.active_rid)
                        self._silence()
                    self.active_rid = rid
                elif rid != self.active_rid:
                    self.dropped += 1
                    log.debug('dropped %s from inactive response %s', cmd, rid)
                    continue
            if cmd in RESPONSE_COMMANDS:
                kwargs['rid'] = rid
            if self.intro and cmd != 'interrupt':
                self.deferred.append((cmd, args, kwargs, rid))   # held until the opening cutscene ends
                continue
            getattr(self, cmd)(*args, **kwargs)

    def cancel_pending(self, rid):
        """Drop a response that hasn't started speaking yet (True); one already speaking is left alone (False)."""
        if rid is None or (self.speech is not None and self.speech.get('rid') == rid):
            return False
        self._retire(rid)
        self.pat_line = None
        if self.state != SPEAKING:
            self.expr.calm('cue')                    # its emotion, felt ahead of the voice, recovers
        return True

    def _retire(self, rid):
        """A response is over for good: its late commands are dropped and its voice stops being generated."""
        self.retired.add(rid)
        if self.voice is not None:
            self.voice.cancel(rid)

    def end_intro(self):
        """The opening cutscene is over: held commands run (unless their response was retired meanwhile)."""
        self.intro = False
        from engine.app import timeline
        timeline.mark('intro end')
        deferred, self.deferred = self.deferred, []
        for cmd, args, kwargs, rid in deferred:
            if rid is not None and rid in self.retired:
                self.dropped += 1
                continue
            getattr(self, cmd)(*args, **kwargs)
        self._present()

    # ------------------------------------------------------------------ behavior

    def enter(self, state, force=False):
        """Behavior change along TRANSITIONS. Invalid requests are refused with a warning (force: her own exits skip the
        table, so an edited table can never leave her stuck)."""
        if state == self.state:
            return True
        if not force and state not in TRANSITIONS.get(self.state, ()):
            log.warning('refused transition %s -> %s', self.state, state)
            return False
        old = self.state
        self.state = state
        self.listen_left = self.LISTEN_TIMEOUT if state == LISTENING else 0.0
        if state == REACTING:
            self.prev = old
        self.layers['base'] = _expand(STATE_FACE[state])
        if state != SPEAKING:
            self.speech = None
        self.glance, self.glance_timer = None, self._glance_gap()
        if state in (LISTENING, SPEAKING):
            self.blink_soon()                                # a small sign of attention
        if state == LISTENING and old != REACTING:
            self.expr.notice()
        if state == THINKING:
            self.think_spot = 0
        self._present()
        return True

    def _leave(self, dest):
        """Her own exit from a state (a response ended, a reaction ended...): to dest if the table allows it, else to IDLE,
        else to IDLE regardless: an edited table cannot trap her."""
        if dest not in STATES:
            dest = IDLE
        if self.enter(dest) or self.enter(IDLE):
            return True
        log.warning('state table blocks every exit from %s: going to IDLE anyway', self.state)
        return self.enter(IDLE, force=True)

    def _pat_pose(self):
        return self.patting and self.expect[1] == ANIMS['pat'][0]

    def _touch_face(self):
        """A touch is on, or a feeling it started leads her face: her eyes don't close for it (TOUCH_SOURCES)."""
        if self.patting or self.spamming or self.fluster_left > 0 or self.afterglow_left > 0:
            return True
        dom = self.expr.dominant
        e = self.expr.emotions.get(dom) if dom is not None else None
        return e is not None and e[3] in TOUCH_SOURCES

    def think(self, rid=None):
        if self._pat_pose():
            return True                              # a line while being patted: she stays in the pat
        return self.enter(THINKING)

    def reply_read(self):
        """A reply that is read, not spoken (a text in her messenger dock): she stops thinking, as after a spoken reply."""
        if self.state == THINKING:
            return self._leave(self.AFTER_SPEECH)
        return False

    def speak_begin(self, rid=None, gesture=True):
        """Generated speech starts: body gestures (their voice events muted), composed face, eyes on the
        user. Audio playback and mouth movement are driven separately (set_mouth)."""
        held = self._pat_pose()                      # being patted: she talks from the pat pose, no gestures
        if held:
            gesture = False
        posture = self.POSTURE_SPEECH and bool(self._posture_clips())
        gesture = gesture and not posture            # (the posture style plays no talk gestures)
        self.speech = {'rid': rid, 'gesture': gesture}
        self.posture_left = self.rng.uniform(*self.POSTURE_FIRST) if posture and not held else None
        if not self.enter(SPEAKING):
            self.speech = None
            return False
        if gesture:
            self._next_gesture()
        elif not held:
            self._clear(1, 0.4)
            self._clear(2, 0.3)
        if not held and self.SPEAK_GLANCES and self.rng.random() < 0.6:   # glance aside while the first words form
            rx, ry = self.model.gaze_rest()
            self.glance = ((rx + 0.7 * self.SPEAK_ASIDE[0], ry + 0.7 * self.SPEAK_ASIDE[1]), self.rng.uniform(0.6, 1.0))
        return True

    def speak_end(self, rid=None):
        if self.speech is None or self.speech['rid'] != rid:
            log.warning('speak_end for %s, but speaking %s', rid, self.speech and self.speech['rid'])
            return False
        self.posture_left = None
        self.pat_line = None                         # said: a held pat's own face comes back
        self.mouth_override = None
        self.lips.set_level(None)
        self.lips.stop()                             # a player timer that reset at end-of-source must not replay the mouth
        self.chunks.clear()
        self.chunk_last = False
        self._mouth_back()
        if not self._pat_pose():                     # (a line spoken while patted leaves the pat pose alone)
            self._clear(1, self.GESTURE_MIX)
        self.expr.calm('cue')                        # the response's emotion fades once she is done (it used to
        return self._leave(self.AFTER_SPEECH)        # stay forever: an embarrassed line left her flushed for good)

    def interrupt(self):
        """Stop the current response now; late commands for it are discarded."""
        if self.active_rid is not None:
            self._retire(self.active_rid)
            self.active_rid = None
        self._silence()
        if self.state in (THINKING, SPEAKING) or (self.state == REACTING and self.prev in (THINKING, SPEAKING)):
            self.enter(INTERRUPTED)
            self.interrupt_left = self.INTERRUPT_BEAT
        return True

    def _silence(self):
        """Voice, mouth and the response's face cues stop (the body is left to the next state)."""
        if self.audio:
            self.audio.stop_voice()
        self.chunks.clear()
        self.chunk_last = False
        self.mouth_override = None
        self.lips.set_level(None)
        self.lips.stop()
        self._mouth_back()
        self.expr.calm('cue')                        # the response's emotions recover naturally, no snap
        self.layers['cue'].clear()
        self.expiry = {k: v for k, v in self.expiry.items() if k[0] != 'cue'}

    def gesture(self, name=None):
        """Another body gesture while speaking (name from GESTURES, or the next in turn)."""
        if self.state != SPEAKING:
            log.warning('gesture %s refused in %s', name, self.state)
            return False
        if name is not None and name not in GESTURES:
            raise ValueError('not a speech gesture: %r' % name)
        self._next_gesture(name)
        return True

    def react(self, kind, pos=None, level=0, place=None):
        """'pat' (held: call react_end), or 'poke' (a flinch and a fluster that leave body and state alone;
        pos: where she was poked, she glances at it; level 0-2: pokes in a row, flustered -> concerned -> annoyed),
        or 'spam' (rapid clicks, held: react_end; level 0-2: how many times in a row lately).
        Touches interrupt each other: a pat right after a poke starts wary, a poke during a pat's afterglow
        startles her out of it."""
        if kind == 'pat':
            wary = self.fluster_left > 0
            self.patting = True
            self.afterglow_left = 0.0
            if self.state == SPEAKING or not self.enter(REACTING):
                self.set_features('reaction', **PAT_FACE)   # face only while speaking
            else:
                # (from a talk gesture the body can be ~40 units away: 0.15 s eased jolted the head, 6D/T² = 1.1/frame²)
                mix = 0.22 if self._gesture_on() else 0.15
                self._play(1, ANIMS['pat'][0], True, mix)
                self._play(2, ANIMS['pat'][1], True, mix)
            self.glance = None
            self._pat_flinch()
            self.expr.lean = self.PAT_LEAN
            if wary:                                 # just poked: worried brows, the wavy mouth
                self.set_features('reaction', hold=self.WARY, **FRUSTRATED_BROWS)
                self.wary_left = self.WARY
            self._pat_face()
            return True
        if kind == 'poke':
            startled = self.afterglow_left > 0 or self.expect[1] in (ANIMS['pat'][0], ANIMS['pat_end'][0])
            if startled:                             # the calm is gone at once
                self.expr.calm('reaction')
                self.expr.calm('touch')
                self.afterglow_left = 0.0
            mouth = POKE_MOUTH[min(level, 2)]
            face = dict(flush=0.8 + 0.1 * min(level, 2), sweat=1.0)
            if level >= 2:
                face.update(FRUSTRATED_BROWS)        # annoyed
            if self.state != SPEAKING:
                face['mouth'] = mouth
            self.set_features('reaction', hold=self.POKE_HOLD, **face)
            self.fluster_left = self.POKE_HOLD
            self.expr.flinch(brows=not self.spamming)   # (brows jumping at every click of a spam: a twitch)
            # (no squeeze blink: the user's choice, 2026-12-10, touch never closes her eyes)
            if startled or level == 0:
                self.expr.feel('surprised', 0.6 if startled else 0.4, hold=0.3, source='reaction')
            self.expr.feel('embarrassed', (0.7, 0.6, 0.45)[min(level, 2)], hold=1.2, source='reaction')
            if level == 1:
                self.expr.feel('concerned', 0.45, hold=1.5, source='reaction')
            elif level >= 2:
                self.expr.feel('frustrated', 0.55, hold=1.8, source='reaction')
            if pos is not None and not self.intro:
                self.glance = (pos, 0.45)            # a look at where it happened, then away (embarrassed)
                self.glance_timer = 0.5
            return True
        if kind == 'spam':
            # rapid clicking: a huff (head up) and an impatient, half-lidded look away that holds while it goes on;
            # under a pat the pat's own annoyed face carries it (touch.py raises its level)
            self.spamming, self.spam_place = True, place
            self.expr.pulse('drop', -4.0, 0.0, 0.35)
            if not self.patting:
                self.expr.feel('impatient', (0.5, 0.55, 0.6)[min(level, 2)], source='spam')
                self.glance_timer = min(self.glance_timer, 0.3)
            return True
        raise ValueError('unknown reaction %r' % kind)

    def pat_mood(self, level):
        """How far a pat has escalated (touch.py): 0 content, 1 embarrassed, 2 annoyed (PAT_MOOD)."""
        level = max(0, min(2, int(level)))
        if level != self.pat_level:
            self.pat_level = level
            self.expr.calm('touch')                  # the last level's feeling recovers; _pat_face sets the new one

    def pat_line_face(self, emotion):
        """A line is coming while she is being patted (the voice takes a moment to make it): her face takes the
        line's emotion now, so it is not frozen, then cut, when the voice starts."""
        face = LINE_FACE.get(emotion)
        if face is not None and self.patting:
            self.pat_line = dict(face)
            self.pat_line_left = 8.0             # (dropped if the line never comes)

    LINE_FACE_UNSPOKEN = None  # character.json controller_tuning: s: a pat line's face when no voice will say it

    def line_unspoken(self):
        """The line pat_line_face announced won't be spoken (no voice, or it is still waking up): its face answers
        the pat for a moment, then the pat's own mood comes back (it held 8 s, waiting for a voice that never came)."""
        if self.pat_line is not None:
            self.pat_line_left = min(self.pat_line_left, self.LINE_FACE_UNSPOKEN)

    def _pat_face(self):
        """A held pat's face on the reaction layer, every frame: the level's mood, or the face of the line she is
        saying. Lid / brow changes are staged by the usual transitions."""
        if not self.patting or self.wary_left > 0:
            return
        want = {} if self._pat_pose() else _expand(PAT_FACE)   # (face only while answering)
        want.update(PAT_MOOD[self.pat_level])
        if self.pat_line is not None:
            want.update(self.pat_line)
        want.update(FRUSTRATED_BROWS)                # (a line's own brows too: frustrated under the hand)
        layer = self.layers['reaction']
        for k in PAT_KEYS:
            v = want.get(k)
            if layer.get(k) != v:
                if v is None:
                    layer.pop(k, None)
                else:
                    layer[k] = v
                self.expiry.pop(('reaction', k), None)
        name, k = PAT_FEEL[self.pat_level]
        e = self.expr.emotions.get(name)
        if e is None or e[1] != k:
            self.expr.feel(name, k, source='touch')

    def pat_hand(self):
        """The hand lands again on a pat that was paused (a tap, sliding back on): she flinches again; a click too
        soon after the last flinch, or in a spam, still ducks her head (each click of a head spam showed nothing)."""
        if not self.patting:
            return
        if not self.spamming and not self.intro and self.flinch_ago >= self.FLINCH_EVERY:
            self._pat_flinch()
        else:
            self.expr.pulse('drop', self.PAT_TAP[0], 0.0, self.PAT_TAP[1])

    def _pat_flinch(self):
        """The hand lands: she flinches like a cat patted out of nowhere (the user's ask, 2026-12-10): ducks under
        it, brows squeezed down, eyes squeezed shut for a moment, then open for the rest of the pat. Every landing,
        at most one per FLINCH_EVERY (taps in a quick row, a spam: one, not a flutter)."""
        if self.intro or self.flinch_ago < self.FLINCH_EVERY:
            return
        self.flinch_ago = 0.0
        self.expr.pulse('drop', self.PAT_FLINCH[0], 0.0, self.PAT_FLINCH[2])
        self.expr.pulse('brow_l', self.PAT_FLINCH[1], 0.0, self.PAT_FLINCH[2])
        self.expr.pulse('brow_r', self.PAT_FLINCH[1], 0.0, self.PAT_FLINCH[2])
        self.start_blink(kind='flinch')

    def pat_stroke(self, direction=0.0):
        """One stroke of a held pat (direction -1..1 across her head): the head gives a little under the hand."""
        if not self.patting:
            return
        self.expr.pulse('drop', 2.2, 0.0, 0.32)
        self.expr.pulse('tilt', 0.9 * max(-1.0, min(1.0, direction)), 0.0, 0.4)

    def react_end(self, kind):
        if kind == 'spam':
            self.spamming = False                    # the look lingers a moment, then recovers
            if self.spam_place == 'chest' and not self.patting:
                for k in FRUSTRATED_BROWS:           # (its frustrated brows go back with the look)
                    self.layers['reaction'].pop(k, None)
                    self.expiry.pop(('reaction', k), None)
            for e in self.expr.emotions.values():
                if e[3] == 'spam' and e[2] is None and e[1] > 0:
                    e[2] = 1.2
            return
        if kind != 'pat' or not self.patting:
            return
        self.patting = False
        self.expr.lean = 0.0
        self.expr.calm('touch')
        if self.expect[1] == ANIMS['pat'][0]:        # (also when she spoke a line from the pat pose)
            self._play(1, ANIMS['pat_end'][0], False, 0.15)
            self._play(2, ANIMS['pat_end'][1], False, 0.15)
            if self.shut and self.blink is None and not self.intro:
                # our opening from the start: PatEnd_01_A lifts the closed line, then cuts the lids open, and an
                # opening begun at the cut started lower than the line it replaced
                self._soft_open(lead=self.SOFT_OPEN_LEAD)
        self.release_features(layer='reaction')
        self.pat_line, self.wary_left = None, 0.0
        # afterglow by how far the pat went: a soft closed smile, a flustered wavy mouth, or a pout with a frown; a
        # fading blush, then back to normal. Feelings stay below the art thresholds (warm 0.5 switched her lids to
        # half: two transition blinks after every pat); no shy (its onset blink came as the eyes opened)
        self.set_features('reaction', hold=3.0, **AFTERGLOW[self.pat_level])
        self.afterglow_left = 3.0
        self.expr.feel(AFTERGLOW_FEEL[self.pat_level], 0.28, hold=2.0, source='reaction')
        self.pat_level = 0

    # ------------------------------------------------------------------ emotion and expressive gestures

    def feel(self, name, intensity=1.0, hold=None):
        """An emotion (expression.EMOTIONS) at intensity 0..1; hold: seconds before it starts recovering.
        Emotions blend; each recovers at its own pace."""
        self.expr.feel(name, intensity, hold)
        if EMOTIONS[name].get('avert', 0) * intensity > 0.3:
            self.glance_timer = min(self.glance_timer, self.rng.uniform(0.3, 0.8))   # looks away soon

    def calm(self, source=None):
        self.expr.calm(source)

    def emphasis(self, strength=1.0):
        """A stressed word: brows flash, tiny head dip."""
        self.expr.emphasis(strength)

    def nod(self, times=1, strength=1.0):
        self.expr.nod(times, strength)

    def acknowledge(self):
        """'Mm-hm' while listening: a small nod and a blink."""
        self.expr.nod(1, 0.7)
        self.blink_soon()

    def phrase_end(self):
        """End of a spoken phrase: people often blink here."""
        if self.rng.random() < 0.6:
            self.blink_soon()

    def set_mouth_level(self, level, vowel=None):
        """Live mouth: opening 0..1 and optionally the vowel (a i u e o N), or None to hand it back. Eased like
        the authored mouth (closes before a new vowel's drawing). Below set_mouth(), above the face layers."""
        self.lips.set_level(level, vowel)

    # ------------------------------------------------------------------ face

    def set_features(self, layer='cue', hold=None, **features):
        """Set any features on a layer (None releases one). hold: seconds before they release themselves."""
        if layer not in self.layers:
            raise ValueError('unknown layer %r' % layer)
        for k, v in _expand(features).items():
            self._check(k, v)
            if v is None:
                self.layers[layer].pop(k, None)
                self.expiry.pop((layer, k), None)
            else:
                self.layers[layer][k] = v
                if hold:
                    self.expiry[(layer, k)] = hold
                else:
                    self.expiry.pop((layer, k), None)

    def express(self, name, layer='cue', hold=None, **extra):
        """A named starting point (EXPRESSIONS) plus any per-feature changes."""
        self.set_features(layer, hold, **{**EXPRESSIONS[name], **extra})

    def release_features(self, *names, layer='cue'):
        names = _expand(dict.fromkeys(names)) if names else dict.fromkeys(self.layers[layer])
        for k in names:
            self.layers[layer].pop(k, None)
            self.expiry.pop((layer, k), None)

    def play_audio(self, name, transcript=None, queued=False, last=False, feel=None, on_start=None):
        """A voice clip or speech chunk (looked up like the authored voice lines), on the main thread.
        Posted with the response id, so a chunk from an interrupted response never plays. Lip-sync needs both
        the clip (a 16-bit WAV: timing, loudness) and its transcript (kana or romaji: the vowels); without a
        transcript the clip plays and the error is logged (or drive the mouth with set_mouth_level).
        queued: wait for the chunk playing now instead of cutting it (run-by-run speech).
        last: the response's final chunk; when it has played, phrase_end + speak_end follow by themselves.
        feel: (emotion, intensity) of this sentence, or None (neutral): applied when the chunk starts playing; a
        different emotion than the previous sentence's lets that one recover (per-sentence [emotion] tags).
        on_start: called (no arguments) when this chunk's audio starts playing."""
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
        if sp is not None:
            self._sentence_feel(sp, feel)
        style = sp.get('lips') if sp else None
        if style is None:                            # one preset mouth pair per answer: Talk_05/06's when she is lively
            style = 'lively' if self.expr.behavior('energy', 0.5) > self.LIVELY else 'calm'
        if self.lips.start(self.audio.find_voice(name), transcript, style) and sp is not None:
            sp['voiced'], sp['lips'] = True, style   # from now until speak_end the lips rest between sentences

    def _sentence_feel(self, sp, feel):
        """The face follows the sentence being spoken: a new emotion takes over, the previous one recovers."""
        feel = tuple(feel) if feel else None
        if sp.get('feel', 'unset') == feel:
            return
        if 'feel' in sp or feel is None:             # the first sentence's emotion was already felt (voice_worker)
            self.expr.calm('cue')
        if feel is not None:
            self.feel(feel[0], float(feel[1]))
        sp['feel'] = feel

    def _mouth_back(self):
        """Speech over: the face's own mouth comes back widening from the closed lips, not cut in (only if the
        lip-sync was covering it)."""
        voiced = self.speech is not None and self.speech.get('voiced')
        if voiced and self.mouth_now not in MOUTH_REST and self.mouth_tw is None:
            self.mouth_tw = ['in', 0.0]

    def _next_chunk(self):
        """The voice went quiet: the next queued chunk plays, or after the last one the speech ends."""
        if self.chunks:
            name, transcript, last, feel, on_start = self.chunks.pop(0)
            self.play_audio(name, transcript, last=last, feel=feel, on_start=on_start)
            return
        self.chunk_last = False
        if self.speech is not None:
            self.phrase_end()
            self.speak_end(self.speech['rid'])

    def set_mouth(self, name):
        """Lip-sync channel: a Mouse_0N attachment above everything else, or None to hand it back."""
        if name is not None and name not in MOUTHS:
            raise ValueError('not a mouth attachment: %r' % name)
        self.mouth_override = name

    def _check(self, k, v):
        if v is None:
            return
        ok = (k.startswith('brow') and v in BROWS) or (k.startswith('lid') and v in LID) or \
             (k == 'mouth' and v in MOUTHS) or (k in OVERLAYS and 0.0 <= v <= 1.0)
        if not ok:
            raise ValueError('bad value %r for %s' % (v, k))

    def _resolve(self, k):
        if k not in OVERLAYS and self._pat_pose():  # a held pat owns her face: a cue can't change it
            return self.layers['reaction'].get(k)
        for layer in ('reaction', 'cue', 'emotion', 'base'):
            v = self.layers[layer].get(k)
            if v is not None:
                return v
        return None

    # ------------------------------------------------------------------ gaze

    def cursor(self, pos):
        """Cursor position in skeleton units, or None when it leaves the window."""
        had = self.cursor_pos is not None
        self.cursor_pos = pos
        if (pos is not None) != had and not self.intro:
            if pos is not None and self.state in (IDLE, LISTENING):
                self.expr.notice()                   # attention arrives: brows lift, a blink
                self.blink_soon()
            self._present()

    def gaze_at(self, x, y):
        self.directed = (x, y)

    def release_gaze(self):
        self.directed = None

    def gaze_target(self):
        """Explicit target > autonomous glance > cursor > none (straight ahead, at the user). Talking, she looks at
        the user, not the cursor (the user's ask, 2026-12-10)."""
        if self.intro:
            return None
        if self.directed is not None:
            return self.directed
        if self.glance is not None:
            return self.glance[0]
        if self.state in (INTERRUPTED, SPEAKING):
            return None                              # (THINKING keeps following the pointer: she is not staring into space while she writes)
        return self.cursor_pos

    def _glance_gap(self):
        r = self.rng.uniform
        gap = {IDLE: r(14, 24) if self.cursor_pos else r(7, 12), SPEAKING: r(7, 12), LISTENING: r(7, 13)}.get(self.state, 1e9)
        return gap * (1.0 - 0.75 * self.expr.behavior('avert', 0.0))

    def _glances(self, dt):
        if self.glance is not None:
            point, left = self.glance
            left -= dt
            self.glance = (point, left) if left > 0 else None
            if self.state != THINKING:
                return
        self.glance_timer -= dt
        if self.glance_timer > 0:
            return
        rx, ry = self.model.gaze_rest()
        r = self.rng.uniform
        if self.state == SPEAKING and not self.SPEAK_GLANCES:
            self.glance_timer = r(7, 12)             # she keeps her eyes on the user while she talks
            return
        if self.state == THINKING:                   # no looking away to think (it read as dead): the pointer and the look animation lead
            self.glance_timer = r(3.0, 6.0)
            return
        avert, away = self.expr.behavior('avert', 0.0), self.expr.look()
        if self.state in (IDLE, LISTENING, SPEAKING) and away is not None and self.rng.random() < avert:
            k = r(0.8, 1.2)                          # the emotion's look-away (down when shy, aside when skeptical ...)
            self.glance = ((rx + away[0] * k + r(-60, 60), ry + away[1] * k + r(-60, 60)), r(0.6, 1.6) * (1 + 1.5 * avert))
        elif self.state == SPEAKING:                 # look aside mid-sentence, then back to the user
            dx, dy = self.SPEAK_ASIDE
            self.glance = ((rx + dx, ry + dy + r(-60, 60)), r(0.8, 1.3))
        elif self.state == IDLE and self.cursor_pos is not None:
            self.glance = ((rx + self.DESK[0], ry + self.DESK[1]), r(0.9, 1.4))   # her work on the desk
        elif self.state == IDLE:
            self.glance = ((rx + r(-200, 200), ry + r(-120, 120)), r(2.0, 3.0))
        elif self.state == LISTENING:                # brief, small breaks in eye contact
            self.glance = ((rx + r(-170, 170), ry + r(-90, 60)), r(0.5, 0.9))
        self.glance_timer = self._glance_gap()

    # ------------------------------------------------------------------ tracks

    def _play(self, track, name, loop, mix):
        cur = self.anim.tracks.get(track)
        if self.expect[track] == name and cur is not None and cur.anim.name == name and not cur.done:
            return                                   # already playing: never restart
        if cur is None and mix > 0 and track > 0:    # empty track: fade in over the pose below, not a cut
            self.anim.tracks[track] = Track(Animation('<empty>', [], 0.0), False)
        # (a track fading out, or still crossfading, is mixed from as it is: spine keeps the chain playing out)
        t = self.anim.set(track, name, loop=loop, mix=mix)
        t.ease = True                                # body changes start and settle softly
        self.expect[track] = name

    def _clear(self, track, mix):
        if self.expect[track] is None and track not in self.anim.tracks:
            return
        self.expect[track] = None
        cur = self.anim.tracks.get(track)
        if cur is not None and cur.anim.name != '<empty>':
            self.anim.clear(track, mix)
            if track in self.anim.tracks:
                self.anim.tracks[track].ease = True

    def _present(self):
        """Tracks 1/2 for the current state (only what differs from what plays)."""
        if self.intro or self._pat_pose():           # a held pat keeps its pose whatever the state
            return
        s = self.state
        if s == LISTENING or (s in (IDLE, THINKING) and self.cursor_pos is not None):
            mix = self.GESTURE_MIX if (self._track_anim(1) or '').startswith(ANIMS['talk']) else 0.3   # out of a gesture: slower
            self._play(1, ANIMS['look'][0], True, mix)
            self._play(2, ANIMS['look'][1], True, mix)
        elif s in (IDLE, THINKING):
            pass                                     # the look glides home first; see update(). (THINKING moves as IDLE does)
        elif s == INTERRUPTED:
            self._clear(1, 0.4)
            self._clear(2, 0.4)

    def _posture_clips(self):
        known = self.anim.skel.data.animations
        return [n for n in self.POSTURE_CLIPS if n in known]

    def _posture(self, dt):
        """While she speaks in the posture style: now and then one adjustment of her posture (never the same twice in a row),
        body only. Her face is not touched: it stays on the user."""
        if self.posture_left is None or self.state != SPEAKING or self.speech is None or self._pat_pose():
            return
        if self.expect[1] is not None:               # one is playing (or fading): the gap starts when it ends
            return
        self.posture_left -= dt
        if self.posture_left > 0:
            return
        clips = self._posture_clips()
        if not clips:
            self.posture_left = None
            return
        if len(clips) > 1 and self.last_posture in clips:
            clips.remove(self.last_posture)
        name = self.last_posture = self.rng.choice(clips)
        self._play(1, name, False, self.POSTURE_MIX)

    def _next_gesture(self, name=None):
        """The next speech gesture: by emotional energy (calm -> gentle gestures, excited -> big ones),
        with variation, never the same one twice in a row."""
        if name is None:
            order = sorted(GESTURES, key=self.gesture_energy.get)
            n = len(order)
            i = round(self.expr.behavior('energy', 0.5) * (n - 1) + self.rng.gauss(0, 0.8))
            i = min(n - 1, max(0, i))
            if order[i] == self.last_gesture:
                i = i + 1 if i + 1 < n else i - 1
            name = order[i]
            self.gesture_turn += 1
        self.last_gesture = name
        self.speech['gesture'] = name
        self._play(1, name, False, self.GESTURE_MIX)
        self._play(2, _face_of(name), False, self.GESTURE_MIX)  # its face acting too (lids, lashes, brows); mouth is ours

    CLIP_TRACK = 5                                   # custom clips (Studio > Animations) play here, over everything
    clip_end = None

    def play_clip(self, names, mix=0.2):
        """A custom clip: these rig animations one after the other over her normal poses, then it fades out. Names the
        rig doesn't have are skipped; returns how many play."""
        known = self.anim.skel.data.animations
        names = [n for n in names if n in known]
        if not names:
            return 0
        t = self.anim.set(self.CLIP_TRACK, names[0], loop=False, mix=mix)
        t.ease = True
        for n in names[1:]:
            self.anim.add(self.CLIP_TRACK, n, loop=False, mix=mix)
        self.clip_end = names[-1]
        return len(names)

    def on_complete(self, track, name):
        if track == self.CLIP_TRACK:
            if name == self.clip_end and self.CLIP_TRACK not in self.anim.queue:
                self.clip_end = None
                self.anim.clear(self.CLIP_TRACK, 0.25)
            return
        if track == 0:
            if name == ANIMS['intro']:
                self.end_intro()
            return
        if self.expect.get(track) != name:
            log.debug('ignored stale completion of %s on track %d (expecting %s)', name, track, self.expect.get(track))
            return
        if name in ANIMS['look_end']:
            self._clear(track, 0.2)
        elif name in ANIMS['pat_end']:
            self._clear(track, 0.3)
            if track == 1 and self.state == REACTING:
                self._leave(self.prev if self.AFTER_REACTION == 'previous' else self.AFTER_REACTION)   # back to what she was doing
            elif track == 1:
                self._present()
        elif track == 1 and name in self.POSTURE_CLIPS:
            self._clear(track, self.POSTURE_MIX)     # an adjustment is over: back to her idle (it ends at its start pose)
            if self.posture_left is not None:
                self.posture_left = self.rng.uniform(*self.POSTURE_GAP)
        elif track == 1 and self.state == SPEAKING and self.speech and name == self.speech.get('gesture'):
            self._next_gesture()                     # still talking: the next gesture, not the same one
        elif track == 2 and self.state == SPEAKING and self.speech and self.speech.get('gesture') and name == _face_of(self.speech['gesture']):
            pass                                     # the face ends with its body gesture, which starts the next pair
        else:
            self._clear(track, 0.3)
            self._present()

    # ------------------------------------------------------------------ per frame

    def update(self, dt):
        self.expr.update(dt, self.state, bool(self.audio and self.audio.talking()))
        player = getattr(self.audio, 'voice_player', None) if self.audio else None
        self.lips.update(dt, player.time if player is not None and self.lips.track is not None else None)
        if self.audio and not self.audio.talking() and (self.chunks or self.chunk_last):
            self._next_chunk()
        # the authored performance owns the face during the pat pose (also while she speaks a line from it)
        self.layers['emotion'] = {} if self.state == REACTING or self._pat_pose() else self.expr.face_layer()
        self.wary_left = max(0.0, self.wary_left - dt)
        if self.pat_line is not None and self.state != SPEAKING:
            self.pat_line_left -= dt
            if self.pat_line_left <= 0:
                self.pat_line = None                 # the line never came
        self._pat_face()
        if self.spamming and self.spam_place == 'chest' and not self.patting:
            layer = self.layers['reaction']          # chest spam: frustrated brows while it goes on (the user's ask)
            for k, v in FRUSTRATED_BROWS.items():
                if layer.get(k) != v:
                    layer[k] = v
                self.expiry.pop(('reaction', k), None)
        m = self.model
        self.expr.eye_update(dt, (m.look_want[0] - m.look_offset[0], m.look_want[1] - m.look_offset[1]))
        for key in list(self.expiry):                # timed features release themselves
            self.expiry[key] -= dt
            if self.expiry[key] <= 0:
                layer, k = key
                del self.expiry[key]
                self.layers[layer].pop(k, None)
        touch = self.touch = not self.intro and self._touch_face()
        for k in FEATURES:                           # staging: lids and brows change inside a blink, as in the presets
            if k in OVERLAYS:
                continue
            want = self._resolve(k)
            if k == 'mouth':
                self.shown[k] = want                 # (_mouth_step animates the change)
            elif want != self.shown[k] and touch and k.startswith('lid') and self.shown[k] != 'closed':
                self.pending.pop(k, None)            # touched: the lids stay as they are (no blink for it, nor
                                                     # riding a blink: a second one would bring them back)
            elif want != self.shown[k]:
                self.pending[k] = want
            else:
                self.pending.pop(k, None)
        self.since_open = 0.0 if self.shut else self.since_open + dt
        self.shut_for = self.shut_for + dt if self.shut else 0.0
        waiting = bool(self.pending) or any(v is not None for v in self.held.values())
        self.pending_age = self.pending_age + dt if waiting else 0.0
        if self.pending and self.intro:              # the intro's own animation owns the face: nothing to hide
            self._swap_pending()
        elif self.shut and self.blink is None and not self.intro and \
                any(k.startswith('lid') and v != 'closed' for k, v in self.pending.items()):
            soon = self._authored_blink_in()
            if soon is None or soon > self.AUTHORED_JOIN:
                self._reopen()                       # (else they stay shut into the animation's own blink, which
                                                     # opens them: opening just before it was a flutter)                           # (the transition below waits for open eyes: they never were)
        elif self.shut and self.shut_for >= BLINK_HELD and not self.intro and self.blink is None and \
                self.pending and all(k.startswith('brow') for k in self.pending):
            self._swap_pending()                     # eyes held closed: brows fade through (_eyes_as_presets)
        elif touch and not self.shut and self.blink is None and self.pending and \
                all(k.startswith('brow') for k in self.pending) and not self._eyes_closing():
            self._swap_pending()                     # touched: brows fade through with the eyes open
        elif not self.intro and self.blink is None and (self.since_open >= self.FLUTTER_GAP or self._pat_pose()) \
                and self._closing():                 # (a new pat right after one: its pose closes them at once)
            self._swap_pending()                     # the eyes close (a pat, a closed face): that is a blink's first
                                                     # half, _eyes_as_presets plays it; brows change once they're shut
        elif waiting and not self.intro and self.blink is None and self.blink_hold <= 0 and self.since_open >= self.EYE_GAP:
            onset = any(v is not None for v in self.pending.values())
            soon = self._authored_blink_in()
            if (onset or self.pending_age >= self.GATHER) and (soon is None or soon > self.AUTHORED_WAIT) and \
                    not self._eyes_closing():
                self.start_blink(kind='transition')  # (one of the animation's own coming soon, or closing the eyes
                                                     # now, carries it instead: a second closing right after it was
                                                     # a flutter)
        if self.blink_needed and self.blink is None and not self.intro and self.since_open >= self.FLUTTER_GAP and \
                not self._eyes_closing():
            self.start_blink(kind='transition')      # carries a held open-eye lid change (_eyes_as_presets)
        self._mouth_step(dt)
        self.dt = dt                                 # (overlays fade in apply_overrides, where the animations' are known)
        self.fluster_left = max(0.0, self.fluster_left - dt)
        self.afterglow_left = max(0.0, self.afterglow_left - dt)
        self.flinch_ago += dt
        if self.interrupt_left > 0:
            self.interrupt_left -= dt
            if self.interrupt_left <= 0 and self.state == INTERRUPTED:
                self._leave(self.AFTER_INTERRUPT)
        if self.state == LISTENING and self.LISTEN_TIMEOUT > 0:
            self.listen_left -= dt
            if self.listen_left <= 0:
                self._leave(IDLE)
        if not self.intro:
            self._posture(dt)
            self._glances(dt)
            g = self.gaze_target()                   # gaze-evoked blink on big shifts
            g = tuple(self.model.gaze_rest()) if g is None else g
            if self.last_gaze is not None and math.hypot(g[0] - self.last_gaze[0], g[1] - self.last_gaze[1]) > self.GAZE_BLINK[0] \
                    and not self.touch and self.rng.random() < self.GAZE_BLINK[1]:
                self.blink_timer = min(self.blink_timer, 0.04)
            self.last_gaze = g
            if (self.state == IDLE and self.cursor_pos is None and self.expect[1] == ANIMS['look'][0]
                    and self.gaze_target() is None and self.model.gaze_settled()):
                self._play(1, ANIMS['look_end'][0], False, 0.15)   # gaze is home: now drop the look
                self._play(2, ANIMS['look_end'][1], False, 0.15)
        self._blink_step(dt)

    def blink_soon(self):
        self.blink_timer = min(self.blink_timer, 0.15)

    _blink_soon = blink_soon

    def hold_blink(self, seconds):
        """No blink for a while (eyes held wide), then one."""
        self.blink_hold = max(self.blink_hold, seconds)
        self.blink_timer = max(self.blink_timer, seconds + 0.05)

    def start_blink(self, scale=1.0, sides=('l', 'r'), kind='blink', double=False):
        """A blink now with Idle_01's shape; scale > 1 is slower; one side is a wink. kind 'transition': the
        presets' face-change blink (longer closed, deeper brow dip), which carries the pending lid/brow changes."""
        if self.intro:
            return
        if kind != 'transition' and self.shut and self.blink is None:
            return                                   # eyes already closed on screen (a pat): a blink would only
                                                     # wiggle the lashes over the closed drawing
        if self.blink is not None:
            if len(sides) == 1:                      # a wink isn't lost to a blink in progress: it follows it
                self.queued_wink = (scale, sides)
            elif kind == 'flinch':                   # a flinch isn't lost either (it read as a pat that did nothing)
                t, k, bs, bk = self.blink
                if len(bs) == 1:
                    self.queued_flinch = True        # (a wink: the flinch follows it)
                elif t < self._shape()[1]:
                    if bk == 'blink':                # still closing or shut: it squeezes on, its full length from now
                        self.blink[0], self.blink[1], self.blink[3] = min(t, FLINCH_SHAPE[0]), 1.0, 'flinch'
                else:                                # opening: the lids go back down from where they are (waiting
                    c = max(self._blink_curve()[0])  # for them to open and shutting them again was a flutter)
                    self.blink = [FLINCH_SHAPE[0] * _ease_inv(c), 1.0, ('l', 'r'), 'flinch']
                    self.blink_join = 0.0
            return
        if kind == 'blink' and not double and self.since_open < self.FLUTTER_GAP:
            return                                   # the eyes only just opened: another blink now is a flutter
        self.blink = [0.0, scale, sides, kind]
        self.blink_join = 0.0
        if len(sides) == 2 and self._eyes_closing():
            # the eyes are already going shut (the animation's own blink, or our closing travel): this one joins
            # that closing at its closed point and keeps them shut its own length (a poke's squeeze in the middle of
            # Talk_0N_A's blink closed them again 0.02 s after that one opened)
            self.blink[0] = self.blink_join = self._shape()[0]

    def _soft_open(self, lead=0.0, k=None):
        """Eyes held closed open: the lashes travel up from closed, eased, as a blink's opening half, SOFT_OPEN
        times slower (~0.2 s; k: another factor); the brows rise with them (_brows_with_lids). lead: stay closed
        this long first."""
        k = self.SOFT_OPEN if k is None else k
        self.blink = [BLINK_SHAPE[1] * k - lead, k, ('l', 'r'), 'open']

    def _finish_blink(self):
        """The animation that was blinking by itself gave the eyes back part way through a blink (a gesture ending, a
        track fading out): ours takes it over at the same point, so it finishes as a blink (faded out with the track,
        the lash hung low over open eyes for half a second)."""
        st = self.eye_state.get('L')
        if st is None:
            return
        depth, lash = self.expr.BLINK_LASH, st['lash']
        down, shut, up = BLINK_SHAPE
        if _closed(st['names'][0]):
            t = down
        elif lash > depth * 0.12:
            return                                   # not blinking
        else:
            f = min(1.0, lash / depth)
            lo, hi = 0.0, 1.0                        # the curve's inverse, by halving
            for _ in range(20):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if _ease(mid) < f else (lo, mid)
            p = (lo + hi) / 2
            t = p * down if lash <= st.get('prev', lash) else shut + (1.0 - p) * (up - shut)
        self.blink = [t, 1.0, ('l', 'r'), 'blink']
        self.blink_join = t if t > 0 else 0.0

    def _eyes_closing(self):
        """The animation's own lids are shut, or an eye is on its way down (_eyes_as_presets' closing travel)."""
        return self.anim_closed or any(st.get('move') is not None and st['move'][0] == 'close'
                                       for st in self.eye_state.values())

    def _closing(self):
        """The pending lid changes close both eyes (to our closed lids, or to the animation's, which are shut)."""
        lids = [self.pending.get('lid_' + s, self.shown['lid_' + s]) for s in 'lr']
        if not any(k.startswith('lid') for k in self.pending):
            return False
        return all(v == 'closed' or (v is None and self.anim_closed) for v in lids)

    def _reopen(self):
        """Eyes shut on screen (closed lids of ours: a pat while she answered, a closed-eye face) and the face
        wants them open: the lids change unseen now and open from closed, softly after a long close; brows fade
        through. The face-change blink can't do it: it waits until the eyes have been open a while, so they stayed
        closed for good."""
        for k in [k for k in self.pending if k.startswith('lid')]:
            self.shown[k] = self.pending.pop(k)
        self._swap_pending()                         # (brows: _eyes_as_presets fades them through)
        self._soft_open(k=None if self.shut_for >= self.SOFT_OPEN_AFTER else 1.0)   # (a blink's speed after a short
                                                     # close; a transition started closed would jump its brow dip in)

    def _shape(self):
        t, k, sides, kind = self.blink
        return [x * k for x in SHAPES.get(kind, BLINK_SHAPE)]

    def _swap_pending(self):
        for k, v in self.pending.items():
            self.shown[k] = v
        self.pending.clear()

    @property
    def blink_left(self):
        """Seconds left in the current blink (0: not blinking)."""
        return 0.0 if self.blink is None else max(0.0, self._shape()[2] - self.blink[0])

    def _mouth_step(self, dt):
        """Moves the on-screen mouth drawing toward shown['mouth'] with the presets' open / close motion."""
        want, tw = self.shown['mouth'], self.mouth_tw
        if tw is not None:
            tw[1] += dt
            if tw[0] == 'out':
                if tw[1] < MOUTH_OUT[0]:
                    return
                self.mouth_now, tw = want, None      # squeezed: cut to the drawing wanted now
                if want not in MOUTH_REST:
                    tw = ['in', 0.0]
            elif tw[1] >= MOUTH_IN[-1][0]:
                tw = None
        if want != self.mouth_now:
            if self.mouth_now not in MOUTH_REST:     # an open mouth squeezes first, from where it is now
                tw = ['out', 0.0, self._mouth_scale(tw)]
            else:                                    # from closed: cut, and an open drawing widens in
                self.mouth_now = want
                tw = ['in', 0.0] if want not in MOUTH_REST else None
        self.mouth_tw = tw

    def _mouth_scale(self, tw=None):
        """x scale on the shown drawing's bone for the transition in progress."""
        tw = self.mouth_tw if tw is None else tw
        if tw is None:
            return 1.0
        if tw[0] == 'out':
            return tw[2] + (MOUTH_OUT[1] - tw[2]) * _ease(tw[1] / MOUTH_OUT[0])
        for (t0, v0), (t1, v1) in zip(MOUTH_IN, MOUTH_IN[1:]):
            if tw[1] < t1:
                return v0 + (v1 - v0) * _ease((tw[1] - t0) / (t1 - t0))
        return MOUTH_IN[-1][1]

    def _lid_source(self):
        """Who animates the eyelids: 'idle' (Idle_01 only: its fixed blink is replaced by ours), 'frozen'
        (Look_01_A / Pat_01_A hold one pose), 'self' (Talk_A, LookEnd, PatEnd blink themselves), None (intro)."""
        if self.intro:
            return None
        t = self._lid_track()
        if t is None:
            return 'idle'
        return 'self' if t.anim.name in self.blinks_itself else 'frozen'

    def _lid_track(self):
        """The track entry whose eyelid drawings are on screen: the higher track's win, and in a crossfade the old
        animation's show until the mix is half way (spine.py switches attachments there)."""
        for i in (2, 1):
            t = self.anim.tracks.get(i)
            while t is not None:
                old = t.mix_from is not None and self.anim._mix_of(t) < 0.5
                if t.anim.name in self.keys_lids and not old:
                    return t
                t = t.mix_from if old else None
        return None

    def _blink_owner(self):
        """Spontaneous blinks are ours unless an animation that blinks by itself plays: its blinks close whatever
        lids are on screen (ours too), so ours on top of them were twice the presets' rate, and fluttered."""
        return self._lid_source() in ('idle', 'frozen')

    def _authored_blink_in(self):
        """Seconds until the playing animation's own next blink (Talk_0N_A ...), or None."""
        if self._lid_source() != 'self':
            return None
        t = self._lid_track()
        closes = self.closes.get(t.anim.name, ())
        d = t.anim.duration
        now = t.anim_time(t.time)
        ahead = [c - now for c in closes if c >= now]
        if not ahead and t.loop and closes:
            ahead = [closes[0] + d - now]
        return min(ahead) if ahead else None

    def _blink_curve(self):
        """(left, right) lash travel 0..1, whether each side is in its closed frames, and the (left, right) brow dip
        (bone x). Eased with the presets' curve."""
        if self.blink is None:
            return (0.0, 0.0), (False, False), (0.0, 0.0)
        t, k, sides, kind = self.blink
        down, shut, up = self._shape()
        c = _ease(t / down) if t < down else 1.0 if t < shut else 1.0 - _ease((t - shut) / (up - shut))
        if kind == 'transition':
            dip, hold = TRANSITION_BROW[0], TRANSITION_BROW[1] * k
            b = _ease(t / down) if t < down else 1.0 if t < hold else 1.0 - _ease((t - hold) / (up - hold))
        elif kind == 'open':
            dip, b = 0.0, 0.0                        # (starting mid-blink, a dip would jump in)
        elif kind == 'flinch':
            dip, b = self.expr.BLINK_BROW * 1.5, c   # squeezed: the brows dip deeper
        else:
            dip, b = self.expr.BLINK_BROW, c
        if self.blink_join > 0 and kind != 'open':   # joined part way: its brow dip comes in, not cut
            b *= _ease((t - self.blink_join) / down)
        closed = down <= t < shut
        side = lambda s, v: v if s in sides else 0.0
        return (side('l', c), side('r', c)), ('l' in sides and closed, 'r' in sides and closed), \
            (side('l', dip * b), side('r', dip * b))

    def _blink_step(self, dt):
        if self.blink is not None:
            self.blink[0] += dt
            down, shut, up = self._shape()
            if down <= self.blink[0] < shut and len(self.blink[2]) == 2:   # both eyes closed: changes go unseen
                if self.pending:
                    self._swap_pending()
                for g in self.held:                  # held animation drawings may show now (and are not re-held)
                    self.held[g] = None
                    self.last_anim[g] = None
            if self.blink[0] >= up:
                kind = self.blink[3]
                self.blink = None
                if self.queued_flinch:
                    self.queued_flinch = False
                    self.start_blink(kind='flinch')
                    return
                if self.queued_wink is not None:
                    scale, sides = self.queued_wink
                    self.queued_wink = None
                    self.start_blink(scale=scale, sides=sides)
                    return
                if self.blink_again:
                    self.blink_again, self.double_due = False, True
                    self.blink_timer = self.rng.uniform(*self.DOUBLE_GAP)
                elif kind in ('transition', 'open', 'flinch'):  # it was a blink too: the next one comes after a fresh gap
                    self.blink_timer = max(self.blink_timer, self.rng.uniform(*self.BLINK_GAP))
            return
        if self.blink_hold > 0:
            self.blink_hold -= dt
        if not self._blink_owner():
            self.blink_timer = max(self.blink_timer, 0.15)
            return
        if self.shown['lid_l'] == 'closed' and self.shown['lid_r'] == 'closed':
            return                                   # eyes already shut
        if self.shut and self.blink is None:
            self.double_due = self.blink_again = False   # someone else's blink came between: no second of ours
        if self.shut and not self.double_due:
            # eyes held closed (a pat): no blink is owed; the next comes a normal gap after they open (the timer ran on
            # and fired a blink, often a double, the moment a pat ended)
            self.blink_timer = max(self.blink_timer, self.BLINK_GAP[0])
            return
        rate = (1.0 if self.touch else self.expr.behavior('blink', 1.0)) * STATE_BLINK.get(self.state, 1.0)
        self.blink_timer -= dt * rate
        if self.shut or (self.since_open < self.BLINK_GAP_MIN and not self.double_due) or \
                (self.double_due and self.since_open < self.DOUBLE_GAP[0]):   # (its timer runs at the mood's rate)
            return                                   # eyes closed already, or just reopened: no flutter
        if self.blink_timer <= 0 and self.blink_hold <= 0:
            double, self.double_due = self.double_due, False
            self.start_blink(scale=self.expr.behavior('blink_len', 1.0), double=double)
            self.blink_again = self.rng.random() < self.DOUBLE_BLINK
            self.blink_timer = self.rng.uniform(*self.BLINK_GAP)

    def apply_overrides(self):
        """After AnimationState.apply(): write the resolved features onto the slots (every frame)."""
        lash_axis = self.lash_axis is not None and not self.intro      # (the intro's lashes are its own)
        if lash_axis:
            self._lash_to_axis()
        self._apply_overrides()
        if lash_axis:
            self._lash_from_axis()
        for a, b in self.mirror_slots:
            self.skel.set_attachment(b, a.attachment.name if a.attachment is not None else None)
            b.color[3] = b.data.color[3] * a.color[3] / max(a.data.color[3], 1e-6)

    def _lash_to_axis(self):
        """The animations' lash pose as the one nominal travel (lash_axis): the lash bone's x, the rest at setup."""
        for S, parts in self.lash_axis.items():
            (bone, kx, _), *rest = parts
            bone.x = bone.data.x + (bone.x - bone.data.x) / kx
            bone.y = bone.data.y
            for b, _, _ in rest:
                b.x, b.y = b.data.x, b.data.y

    def _lash_from_axis(self):
        """The nominal travel back onto the lash bones (lash_axis)."""
        for S, parts in self.lash_axis.items():
            v = parts[0][0].x - parts[0][0].data.x
            for b, kx, ky in parts:
                b.x, b.y = b.data.x + kx * v, b.data.y + ky * v

    def _apply_overrides(self):
        sk, slots = self.skel, self.slots
        anim = {n: (slots[n].attachment.name if slots[n].attachment else None) for n in FACE_SLOTS}
        src = self._lid_source()
        # the animation's own closed eyes count only where its lids are the ones on screen (Idle_01's fixed blink
        # is hidden: ours replace it; lids we own hide the animation's)
        if self.last_src == 'self' and src != 'self' and self.blink is None and not self.intro:
            self._finish_blink()
        self.last_src = src
        self.anim_closed = src not in (None, 'idle') and \
            all(_closed(anim[JOINTS['lid_slot'][S]]) for S in ('L', 'R'))
        anim_shut = self.anim_closed and self.shown['lid_l'] is None and self.shown['lid_r'] is None
        if self.pending and not self.intro and anim_shut and (self.shut or self.since_open >= self.FLUTTER_GAP):
            # the animation closes the eyes this frame (its own blink; not one too soon after they opened, which
            # _eyes_as_presets skips): swap unseen; if the lids become ours,
            # they reopen with our blink's curve
            lids = any(k.startswith('lid') and v is not None for k, v in self.pending.items())
            if lids:
                self._swap_pending()
                if self.blink is None and self.shut_for >= self.SOFT_OPEN_AFTER:
                    self._soft_open()                # held closed (a pat): open now, softly, no extra closed hold
                elif self.blink is None:
                    self.start_blink(kind='transition')
                    self.blink[0] = self.blink_join = self._shape()[0]
            else:
                self._swap_pending()                 # brows only: they fade through (_eyes_as_presets)
        if self.shut and self.shut_for >= self.SOFT_OPEN_AFTER and self.blink is None and not self.intro and \
                not anim_shut and not any(self.shown['lid_' + s] == 'closed' for s in ('l', 'r')):
            self._soft_open()                        # (PatEnd_01_A cuts its lids open in one frame: a snap)
        curve, closed, brow_dip = self._blink_curve()
        self.curve = curve
        self.authored_close = src == 'self' and self.anim_closed and not (closed[0] or closed[1]) and \
            self.shown['lid_l'] != 'closed' and self.shown['lid_r'] != 'closed'      # (not a closing of ours)
        if src == 'self' and not anim_shut and not self.intro and \
                all(_closed(anim[JOINTS['lid_slot'][S]]) for S in ('L', 'R')):
            closed = (True, True)                    # the animation's own blink closes our lids too (its lash travels:
            if self.pending:                         # without them closing, the lash dipped over open eyes)
                self._swap_pending()                 # (unseen)
        for (side, lash_i), shut in zip((('L', 0), ('R', 1)), closed):
            lid = 'closed' if shut else self.shown['lid_' + side.lower()]
            if lid is None and src == 'idle':
                lid = 'open'                         # Idle_01's own fixed blink is replaced by ours
            if lid is not None:
                sk.set_attachment(slots[JOINTS['lash_slot'][side]], LASH[lid][lash_i])
                sk.set_attachment(slots[JOINTS['lid_slot'][side]], JOINTS['lid_drawing'][side] % LID[lid])
        for side in ('l', 'r'):
            b = self.shown['brow_' + side]
            if b is not None:
                S = side.upper()
                sk.set_attachment(slots[JOINTS['brow_slot'][S]], JOINTS['brow_drawing'][S] % b)
        self._hold_animation_cuts(anim, src, closed, anim_shut)
        mouth = self.mouth_override
        if mouth is None and self.lips.active():
            self.lips.apply(sk, slots[JOINTS['mouth_slot']])   # drawing + its bone, other mouth bones at rest
        else:
            # between sentences the lips rest closed; the face's mouth (a smile...) waits for the speech to end
            between = self.state == SPEAKING and self.speech is not None and self.speech.get('voiced')
            eased = mouth is None and not between
            if mouth is None:                        # (the closed drawing of the answer's preset pair)
                mouth = STYLES[self.lips.style][6] if between else self.mouth_now
            # Talk_0N_A's own flaps belong to its recorded line: never ours (while speaking, a gesture fading out, or
            # one finishing after the speech: its flap scale multiplied a smile's widening in, which popped in)
            gesture_mouth = self.state == SPEAKING or self._gesture_on()
            if mouth is None and gesture_mouth:
                mouth = JOINTS['mouth_closed']
            if mouth is not None:
                sk.set_attachment(slots[JOINTS['mouth_slot']], mouth)
            if gesture_mouth:
                for b in self.mouth_bones:           # the gesture's own mouth flaps don't match this speech
                    b.scale_x, b.scale_y = b.data.scale_x, b.data.scale_y
            if eased and mouth not in MOUTH_REST and mouth != self.mouth_drawn and \
                    (self.mouth_tw is None or self.mouth_tw[0] == 'in'):
                self.mouth_tw = ['in', 0.0]          # first frame on screen: it widens in from here (its widening
                                                     # had run on unseen under the lip-sync's closed tail: popped in)
            if eased and self.mouth_tw is not None and mouth is not None:
                self.mouth_bone[MOUTH_BONE[mouth]].scale_x *= self._mouth_scale()
        att = slots[JOINTS['mouth_slot']].attachment
        self.mouth_drawn = att.name if att is not None else None
        for k, att in OVERLAYS.items():
            # the overlay on screen moves toward what is wanted (a layer's value, else what the animations show) at
            # most FADE_IN / FADE_OUT per second, from what was on screen: Pat_01_A's sweat cut in at 1, the blush's
            # setup alpha is 1 (a gesture's drawing without its color key popped in), a takeover jumped
            slot = slots[att]
            want = self._resolve(k)
            if want is None:
                want = slot.color[3] if slot.attachment is not None and slot.attachment.name == att else 0.0
            a = self.alpha[k]
            if self.intro:
                a = want
            elif want > a:
                a = min(want, a + self.FADE_IN * self.dt)
            else:
                a = max(want, a - self.FADE_OUT * self.dt)
            self.alpha[k] = a
            if a > 0.001:
                sk.set_attachment(slot, att)
                slot.color[3] = a
            else:
                sk.set_attachment(slot, None)
        if not self.intro:                           # brows, lashes (blink), irises, head
            own_lash = not any(self._track_anim(i) in self.expr.keys_lash for i in (1, 2))
            self._brows_with_lids(curve, own_lash)
            self.expr.apply(curve, own_lash, brow_dip)
            self._eyes_as_presets()
        self.shut = all(_closed(slots[n].attachment.name if slots[n].attachment else '')
                        for n in (JOINTS['lid_slot']['L'], JOINTS['lid_slot']['R']))

    def _eyes_as_presets(self):
        """The last word on each eye, the presets' rules whoever asked for what (an animation, a crossfade, a layer, a
        blink): the closed drawing shows only with the lash at the closed depth (BLINK_LASH); eyes close by the lash
        travelling down first (the open drawings, lids and brows, stay until it arrives) and open by the lash
        travelling up from closed, both on a blink's curve; the lash never moves faster than the presets' fastest.
        Sequences that already do this pass untouched. (A blinking animation crossfading in, LookEnd or Talk_0N_A,
        blended its lash half way while its closed drawing cut in; Pat_01_A closed the eyes in one frame; a closed
        face of ours left the lash at 0, and the eyes jumped open from there.)"""
        slots, dt, depth = self.slots, max(self.dt, 1e-4), self.expr.BLINK_LASH
        down, up = BLINK_SHAPE[0], BLINK_SHAPE[2] - BLINK_SHAPE[1]     # Idle_01: 0.067 s each way
        self.blink_needed = False
        for S in ('L', 'R'):
            lid_slot, lash_slot, brow_slot = (slots[JOINTS[k][S]] for k in ('lid_slot', 'lash_slot', 'brow_slot'))
            bone = self.lash_bones[S]
            want = bone.x - bone.data.x
            names = tuple(x.attachment.name if x.attachment else None for x in (lid_slot, lash_slot, brow_slot))
            want_closed = _closed(names[0])
            if not want_closed and self.shown['lid_' + S.lower()] is not None and want < depth * 0.63:
                # an animation's deep lash belongs to its own closed lid (Pat_01_M mixing out): over an open lid of
                # ours only our blink's lash counts (it held the lash at -74 over open eyes)
                want = depth * self.curve[S == 'R']
            st = self.eye_state.get(S)
            if st is None or self.intro:
                self.eye_state[S] = dict(lash=depth if want_closed else want, names=names, move=None, brow=names[2])
                continue
            was_closed = _closed(st['names'][0])
            lash = want
            if want_closed and not was_closed and self.authored_close and \
                    st.get('open_for', 9.0) < self.FLUTTER_GAP and st.get('skip') is None:
                st['skip'] = 0.0                     # an animation's own blink just after the eyes opened (a talk
                                                     # starting right after a blink of ours): it's skipped, not doubled
                st['move'] = ['open', 0.0, st['lash']] if st['lash'] < -1.0 else None   # (on from where it is)
            if st.get('skip') is not None:
                st['skip'] += dt
                if want_closed and st['skip'] < self.SKIP_MAX or \
                        not want_closed and want < st['lash'] - 2.0 and st['skip'] < self.SKIP_MAX + up:
                    for x, n in zip((lid_slot, lash_slot, brow_slot), st['names']):
                        self.skel.set_attachment(x, n)
                    m = st['move']
                    if m is not None and m[0] == 'open':
                        m[1] += dt
                        lash = m[2] * (1.0 - _ease(min(1.0, m[1] / up)))
                        if m[1] >= up:
                            st['move'] = None
                    else:
                        lash = st['lash']
                    step = self.LASH_STEP * dt
                    lash = max(st['lash'] - step, min(st['lash'] + step, lash))
                    bone.x = bone.data.x + lash
                    st['prev'], st['lash'] = st['lash'], lash
                    st['open_for'] = st.get('open_for', 0.0) + dt
                    self.skel.set_attachment(brow_slot, st['brow'])
                    continue
                st['skip'] = None                    # (a long close: it closes after all, from here)
            if want_closed and not was_closed:
                if st['lash'] > depth * 0.93:        # not down yet: the open face stays, the lash travels down
                    m = st['move']
                    if m is None or m[0] != 'close':        # (over the distance left: from part way, quicker)
                        m = st['move'] = ['close', 0.0, st['lash'], max(0.02, down * (1.0 - st['lash'] / depth))]
                    m[1] += dt
                    lash = m[2] + (depth - m[2]) * _ease(m[1] / m[3])
                    if lash > depth * 0.93:
                        for x, n in zip((lid_slot, lash_slot, brow_slot), st['names']):
                            self.skel.set_attachment(x, n)
                        names = st['names']
                    else:
                        lash, st['move'] = depth, None
                else:
                    lash, st['move'] = depth, None
            elif want_closed:
                lash, st['move'] = depth, None
            else:
                if not was_closed and names[0] != st['names'][0] and min(want, st['lash']) > depth * 0.63:
                    # an open-eye lid cut (half <-> open: whoever's): the old drawings hold, a blink brings the new
                    # (the presets change it only with the lash at -47 or lower: Talk_05/06)
                    for x, n in zip((lid_slot, lash_slot), st['names'][:2]):
                        self.skel.set_attachment(x, n)
                    names = (st['names'][0], st['names'][1], names[2])
                    self.blink_needed = True
                m = st['move']
                if was_closed:                       # opening: from the closed depth, on the curve
                    m = st['move'] = ['open', 0.0, depth]
                if m is not None and m[0] == 'open':
                    m[1] += dt
                    if m[1] >= up:
                        st['move'] = None
                    else:
                        lash = min(want, m[2] * (1.0 - _ease(m[1] / up)))   # (the deeper: a slower opening wins)
                elif m is not None:                  # a close that was called off: back up on the curve
                    st['move'] = ['open', 0.0, st['lash']] if st['lash'] < want - 1.0 else None
                    if st['move'] is not None:
                        lash = st['lash']
                step = self.LASH_STEP * dt           # never faster than the presets' fastest
                lash = max(st['lash'] - step, min(st['lash'] + step, lash))
            bone.x = bone.data.x + lash
            st['prev'] = st['lash']
            # brows: a new drawing cuts in a blink's closed frames (as in the presets); otherwise (eyes held closed,
            # or anything that slipped through with them open) the old one fades out, the new one fades in
            closed_now = _closed(names[0])
            brow, a = st.get('brow', names[2]), st.get('brow_a', 1.0)
            if names[2] != brow:
                if closed_now and st.get('closed_for', 0.0) < BLINK_HELD and a >= 1.0:
                    brow = names[2]
                else:
                    a -= dt / BROW_FADE[0]
                    if a <= 0.0:
                        a, brow = 0.0, names[2]
            elif a < 1.0:
                a = min(1.0, a + dt / BROW_FADE[1])
            if brow != names[2]:
                self.skel.set_attachment(brow_slot, brow)
            if a < 1.0:
                brow_slot.color[3] *= _ease(a)
            st['brow'], st['brow_a'] = brow, a
            st['closed_for'] = st.get('closed_for', 0.0) + dt if closed_now else 0.0
            st['open_for'] = 0.0 if closed_now else st.get('open_for', 9.0) + dt
            st['lash'], st['names'] = lash, (names[0], names[1], brow)

    def _hold_animation_cuts(self, anim, src, closed, anim_shut):
        """Lid/brow drawings the animations decide must not cut with the eyes open either (a track mixing out, a
        state change): the drawing on screen holds, and a transition blink lets the new one in. Authored changes
        that come with the eyes closed (Talk_0N_A, Pat, PatEnd) pass untouched."""
        for group, names in FACE_GROUPS.items():
            side = group[-1]
            owned = (self.shown[group] is not None or (group.startswith('lid') and (src == 'idle' or closed[side == 'r'])))
            want = tuple(anim[n] for n in names)
            held = self.held.get(group)
            if owned or self.intro:
                self.held[group] = None
                self.last_anim[group] = None if owned else want
                continue
            last = self.last_anim.get(group)
            if held is None:
                # an authored blink-through: the eyes are closed now, or were last frame (PatEnd_01_A opens the lids and
                # changes the brows in the same frame; holding those brows cost a transition blink 0.7 s later)
                if last is None or want == last or anim_shut or self.shut or \
                        any(_closed(x) for x in want + last):
                    self.last_anim[group] = want     # an authored blink-through, or nothing changed
                    continue
                held = self.held[group] = last       # the animation cut with the eyes open: keep what was shown
            if want == held or anim_shut:
                self.held[group] = None              # caught up, or the eyes closed: the new drawing may show
                self.last_anim[group] = want
                continue
            for n, a in zip(names, held):
                self.skel.set_attachment(self.slots[n], a)

    def _brows_with_lids(self, curve, own_lash):
        """A soft opening (kind 'open'): the brows rise with the lids, from where they were when it began.
        (Pat_01_M holds the brows 28 lower; PatEnd_01_M lifts them in a straight 0.1 s, before the lids have begun
        to open, then stops dead: a twitch.)"""
        if self.blink is None or self.blink[3] != 'open' or own_lash:
            self.open_brow = None
            return
        bones = self.brow_bones
        if self.open_brow is None:
            self.open_brow = [(b.x, b.y) for b in bones]
        c = max(curve[0], curve[1])                  # 1 closed .. 0 open, eased like the lashes
        for b, (x0, y0) in zip(bones, self.open_brow):
            b.x += (x0 - b.x) * c
            b.y += (y0 - b.y) * c

    def _gesture_on(self):
        """A speech gesture (Talk_0N_A/M) is on a track: playing, or mixing out."""
        for t in self.anim.tracks.values():
            while t is not None:
                if t.anim.name.startswith(ANIMS['talk']):
                    return True
                t = t.mix_from
        return False

    def _track_anim(self, i):
        t = self.anim.tracks.get(i)
        if t is not None and t.anim.name == '<empty>':
            t = t.mix_from
        return t.anim.name if t is not None else None
