"""Japanese lip-sync: a transcript (kana or romaji) + its audio -> natural speaking mouth, made only of the presets'
own mouth: one open drawing and its bone-scale "blend shape", exactly as Talk_0N_A/M key it.

The presets never change the open drawing per syllable. Each line uses one pair, open <-> closed, and the
open drawing's bone scale does the speaking: Talk_01/02 cut from Mouse_01 to Mouse_06 at sx 0.45, open to 1.0,
shrink to 0.6, cut back; Talk_05/06 do the same with Mouse_05 (sx 0.5-1.0, sy 0.9-1.0) and Mouse_08. Here the
same pair and scale range are driven by the voice instead of fixed flaps: how open tracks the loudness of
the clip, every mora is a small open-relax beat, the vowel sets how far it opens, and it closes for m/b/p,
っ and pauses. Motion is a critically damped spring.

    transcript --morae()--> [(consonant, vowel)...] --align()--> times from the WAV loudness
               --SpeechTrack--> opening 0..1 per 1/200 s --pose()--> drawing, bone, scale (preset pair)

Vowels: a i u e o, 'N' (closed: ん, m/b/p closure, っ, pauses). Japanese is mora-timed, so morae share
the voiced time evenly inside a phrase; phrases (split at punctuation) go to the longest silences, and
each boundary snaps to the nearest loudness dip. Text without a full reading (kanji) is spoken from the
loudness alone, never with guessed syllables.
"""
import logging
import math
import wave

import sys

import numpy as np
from scipy.signal import find_peaks

from engine import pack


log = logging.getLogger('yuuka.lipsync')

ENVELOPE_RATE = 100                                  # loudness frames per second
CURVE = None  # character.json lipsync: the authored mouth curve (Talk_0N_M); controller eases with it
LEAD = 0.05                                          # the mouth moves this much ahead of the sound (s)
CLOSED = 0.12                                        # below this opening the closed drawing shows
MOUTH_BONES = None       # character.json joints.mouth_bones
# The presets' talking pairs (Talk_0N_A drawings + Talk_0N_M scale keys on the drawing's bone):
#   style: (open drawing, its bone, sx when it appears, sx fully open, sy appearing, sy open, closed drawing)
STYLES = None  # character.json lipsync


def configure(character):
    """The rig's talking mouth pairs and curve (character.json "lipsync") and mouth bones (joints)."""
    global MOUTH_BONES
    pack.configure(sys.modules[__name__], character.get('lipsync'))
    MOUTH_BONES = character.get('joints')['mouth_bones']


VOWELS = 'aiueo'
BILABIAL = set('mbp')                                # lips meet before the vowel
PAUSE = set('、。，．,.!?！？…；;：:\n「」『』（）()―—')

# ---- transcript -> morae

_ROWS = {'': 'あいうえお', 'k': 'かきくけこ', 'g': 'がぎぐげご', 's': 'さしすせそ', 'z': 'ざじずぜぞ',
         't': 'たちつてと', 'd': 'だぢづでど', 'n': 'なにぬねの', 'h': 'はひふへほ', 'b': 'ばびぶべぼ',
         'p': 'ぱぴぷぺぽ', 'm': 'まみむめも', 'r': 'らりるれろ'}
KANA = {ch: (c, VOWELS[i]) for c, row in _ROWS.items() for i, ch in enumerate(row)}
KANA.update({'や': ('y', 'a'), 'ゆ': ('y', 'u'), 'よ': ('y', 'o'), 'わ': ('w', 'a'), 'を': ('w', 'o'),
             'ゐ': ('w', 'i'), 'ゑ': ('w', 'e'), 'ゔ': ('v', 'u')})
SMALL_Y = {'ゃ': 'a', 'ゅ': 'u', 'ょ': 'o', 'ゎ': 'a'}  # きゃ: the vowel changes, still one mora
SMALL_V = {'ぁ': 'a', 'ぃ': 'i', 'ぅ': 'u', 'ぇ': 'e', 'ぉ': 'o'}  # ふぁ, てぃ ...
LONG = set('ーｰ〜～')


def _hiragana(text):
    return ''.join(chr(ord(ch) - 0x60) if 0x30A1 <= ord(ch) <= 0x30F6 else ch for ch in text)


def morae(text):
    """[(consonant, vowel)], vowel in a i u e o N or None (a pause). Kana and romaji; anything else (kanji)
    has no known reading: logged, and stood in for by a neutral mora ('e', mid open) per character."""
    out, unknown = [], []
    text = _hiragana(text)
    i = 0
    while i < len(text):
        ch = text[i]
        if ch in KANA:
            out.append(KANA[ch])
        elif ch in SMALL_Y or ch in SMALL_V:
            v = SMALL_Y.get(ch) or SMALL_V[ch]
            if out and out[-1][1] in VOWELS:
                out[-1] = (out[-1][0] + 'y', v)
            else:
                out.append(('', v))
        elif ch == 'っ':
            out.append(('Q', 'N'))                   # a held closure
        elif ch == 'ん':
            out.append(('', 'N'))
        elif ch in LONG:
            if out and out[-1][1] is not None:
                out.append(('-', out[-1][1]))        # the vowel continues
        elif ch in PAUSE:
            if out and out[-1][1] is not None:
                out.append(('', None))
        elif ch.isascii() and ch.isalpha():
            j = i
            while j < len(text) and text[j].isascii() and (text[j].isalpha() or text[j] == "'"):
                j += 1
            out.extend(_romaji(text[i:j].lower()))
            i = j
            continue
        elif ch.isspace() or ch in '・':
            pass
        else:
            unknown.append(ch)
            out.append(('?', 'e'))
        i += 1
    if unknown:
        log.warning('lip-sync: no reading for %r (kanji/other); give kana or romaji for these. '
                    'Stand-in mid-open morae used.', ''.join(unknown))
    while out and out[-1][1] is None:
        out.pop()
    return out


def _romaji(word):
    out, cons, i = [], '', 0
    while i < len(word):
        ch = word[i]
        nxt = word[i + 1] if i + 1 < len(word) else ''
        if ch in VOWELS:
            out.append((cons, ch)); cons = ''
        elif ch == 'n' and not cons and (nxt == '' or nxt == "'" or (nxt not in VOWELS and nxt != 'y')):
            out.append(('', 'N'))
        elif ch == nxt and ch not in 'n' and not cons:
            out.append(('Q', 'N'))                   # kitte: the doubled consonant is a held closure
        elif ch != "'":
            cons += ch
        i += 1
    return out


# ---- audio

def envelope(path):
    """Loudness (0..1, ENVELOPE_RATE per second) of a 16-bit PCM WAV, or None for other files."""
    if not path or not path.lower().endswith('.wav'):
        return None
    with wave.open(path, 'rb') as w:
        if w.getsampwidth() != 2:
            return None
        rate, ch = w.getframerate(), w.getnchannels()
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32)
    x = x.reshape(-1, ch).mean(axis=1) / 32768.0
    hop = max(1, rate // ENVELOPE_RATE)
    n = len(x) // hop
    if n == 0:
        return None
    rms = np.sqrt((x[:n * hop].reshape(n, hop) ** 2).mean(axis=1))
    ref = np.percentile(rms, 95) or 1.0
    level = np.clip((rms / ref - 0.06) / 0.94, 0.0, 1.0) ** 0.7
    return level.astype(np.float32)


def _runs(env, gate=0.1, bridge=0.1, shortest=0.04):
    """Voiced stretches [(start, end)] in seconds."""
    on = np.concatenate([[False], env > gate, [False]])
    edges = np.flatnonzero(on[1:] != on[:-1])
    runs = [[a / ENVELOPE_RATE, b / ENVELOPE_RATE] for a, b in zip(edges[::2], edges[1::2])]
    merged = []
    for r in runs:
        if merged and r[0] - merged[-1][1] < bridge:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    return [tuple(r) for r in merged if r[1] - r[0] >= shortest]


def align(env, moras):
    """[(start, end)] per mora (pauses get None)."""
    runs = _runs(env)
    if not runs or not moras:
        return [None] * len(moras)
    phrases, cur = [], []                            # indices of spoken morae, split at pauses
    for k, (c, v) in enumerate(moras):
        if v is None:
            if cur:
                phrases.append(cur); cur = []
        else:
            cur.append(k)
    if cur:
        phrases.append(cur)
    # phrase breaks go to the longest silences between voiced stretches
    gaps = sorted(range(len(runs) - 1), key=lambda g: runs[g + 1][0] - runs[g][1], reverse=True)
    cuts = sorted(gaps[:len(phrases) - 1])
    while len(cuts) < len(phrases) - 1:              # fewer silences than written pauses: join phrases
        phrases[-2:] = [phrases[-2] + phrases[-1]]
    groups, start = [], 0
    for g in cuts + [len(runs) - 1]:
        groups.append(runs[start:g + 1]); start = g + 1
    times = [None] * len(moras)
    weight = {'Q': 0.7, '-': 1.0}
    for idx, rs in zip(phrases, groups):
        voiced = sum(b - a for a, b in rs)
        w = np.array([weight.get(moras[k][0], 0.8 if moras[k][1] == 'N' else 1.0) for k in idx])
        edges = np.concatenate([[0.0], np.cumsum(w) / w.sum() * voiced])
        def real(v):                                 # voiced time -> clip time, skipping inner silences
            for a, b in rs:
                if v <= b - a + 1e-9:
                    return a + v
                v -= b - a
            return rs[-1][1]
        bounds = [real(v) for v in edges]
        for j in range(1, len(bounds) - 1):          # snap each boundary to the nearest loudness dip
            span = 0.35 * (bounds[j + 1] - bounds[j - 1]) / 2
            lo, hi = int((bounds[j] - span) * ENVELOPE_RATE), int((bounds[j] + span) * ENVELOPE_RATE) + 1
            lo, hi = max(lo, 0), min(hi, len(env))
            if hi - lo > 2:
                t = (lo + int(np.argmin(env[lo:hi]))) / ENVELOPE_RATE
                bounds[j] = min(max(t, bounds[j - 1] + 0.05), bounds[j + 1] - 0.05) if bounds[j + 1] - bounds[j - 1] > 0.1 else bounds[j]
        for j, k in enumerate(idx):                  # っ is a stop closure, the quietest moment around it: centre it on
            if moras[k][0] != 'Q':                   # the dip within a mora either side (an even split put it on a
                continue                             # stretched vowel: the lips shut on loud voice, up to 270 ms)
            lo_t = bounds[j - 1] if j > 0 else bounds[j]
            hi_t = bounds[j + 2] if j + 2 < len(bounds) else bounds[j + 1]
            lo, hi = int(lo_t * ENVELOPE_RATE), int(hi_t * ENVELOPE_RATE) + 1
            if hi - lo < 3:
                continue
            pad = int(0.05 * ENVELOPE_RATE)          # loudness valleys, narrower than a pause, clearly below both sides
            p0 = max(lo - pad, 0)                    # (searched with a margin, so one at the window's edge measures right)
            seg = env[p0:min(hi + pad, len(env))]
            v, props = find_peaks(-seg, prominence=Q_DIP, width=(None, Q_LONGEST * ENVELOPE_RATE))
            inside = (v + p0 >= lo) & (v + p0 < hi)
            if not inside.any():
                continue
            v = v[inside]
            dip = (p0 + v[np.argmin(seg[v])]) / ENVELOPE_RATE   # the quietest one
            half = (bounds[j + 1] - bounds[j]) / 2
            m0, m1 = (0.02 if j > 0 else 0.0), (0.02 if j + 2 < len(bounds) else 0.0)   # neighbours keep 20 ms
            a = min(max(dip - half, lo_t + m0), hi_t - m1 - 0.02)
            b = max(min(a + 2 * half, hi_t - m1), a + 0.02)
            bounds[j], bounds[j + 1] = a, b
        for j, k in enumerate(idx):
            times[k] = (bounds[j], bounds[j + 1])
    return times


# ---- animation

RATE = 200                                           # SpeechTrack frames per second
GAIN = {'a': 1.0, 'o': 0.85, 'e': 0.75, 'i': 0.6, 'u': 0.55, 'N': 0.0}   # how far each vowel opens at full voice
BEAT = 0.4                                           # depth of the per-mora open-relax beat (0 = none)
OMEGA = 38.0                                         # spring stiffness (rad/s): ~45 ms to follow a change
OMEGA_SHUT = 60.0                                    # lips closing for m/b/p and っ: a full close in ~45 ms, like real lips
SHUT_EARLY = 0.03                                    # the lips close this long before a bilabial starts (s)
Q_QUIET = 0.35                                       # っ closes the lips only where the voice is below this loudness
Q_DIP = 0.25                                         # a っ closure: a loudness valley at least this deep ...
Q_LONGEST = 0.25                                     # ... and narrower than this (s); a wider one is a pause
GAIN_NASAL = 0.3                                     # ん, and っ where it still sounds: lips barely parted


class SpeechTrack:
    """The opening for one clip, simulated once at build, per 1/RATE s."""

    def __init__(self, env, moras=None, times=None):
        n = int(len(env) / ENVELOPE_RATE * RATE) + int(0.3 * RATE)
        t = np.arange(n) / RATE
        level = np.interp(t, np.arange(len(env)) / ENVELOPE_RATE, env, right=0.0)
        want = np.zeros(n)
        voiced = np.zeros(n, dtype=bool)
        shut = np.zeros(n, dtype=bool)                                     # a lip closure is wanted here
        spoken = [(c, v, tt) for (c, v), tt in zip(moras or [], times or []) if v is not None and tt is not None]
        if spoken:
            for c, v, (a, b) in spoken:
                i, j = int(a * RATE), max(int(b * RATE), int(a * RATE) + 1)
                u = (np.arange(i, j) - i) / max(j - i, 1)
                beat = 1.0 - BEAT + BEAT * np.sin(np.pi * u) ** 0.6       # opens into the vowel, relaxes out
                if c[:1] in BILABIAL:                                      # lips meet (a bit early), then open
                    beat = beat * np.clip((u - 0.15) / 0.2, 0.0, 1.0)
                    shut[max(i - int(SHUT_EARLY * RATE), 0):i + max(int(0.15 * (j - i)), 1)] = True
                if v == 'N' and c == 'Q':                                  # っ: a held closure where it is quiet; where it
                    floor = level[i:j].min()                               # (at the valley floor of a quiet-ish hiss too)
                    quiet = level[i:j] < max(Q_QUIET, floor + 0.1 if floor < 0.5 else 0.0)   # sounds (っし's hiss, or a vowel the split
                    gain = np.where(quiet, 0.0, GAIN_NASAL)                # misjudged) the lips are barely parted, like ん
                    q = np.flatnonzero(quiet) + i                          # closing starts SHUT_EARLY ahead, as for m/b/p
                    for k0 in q[np.r_[True, np.diff(q) > 1]] if len(q) else ():
                        shut[max(k0 - int(SHUT_EARLY * RATE), 0):k0] = True
                    shut[q] = True
                elif v == 'N':                                             # ん is nasal: lips barely parted
                    gain = GAIN_NASAL
                else:
                    gain = GAIN[v]
                want[i:j] = level[i:j] * gain * beat
                voiced[i:j] = True
            want[shut] = 0.0
        else:                                                              # no reading: loudness alone
            want = level * 0.85
            voiced = level >= 0.08
        self.opening = np.zeros(n)
        x, vel, dt = 0.0, 0.0, 1.0 / RATE
        for k in range(n):
            target = want[k] if voiced[k] else 0.0                         # silence: ease shut
            w = OMEGA_SHUT if shut[k] else OMEGA
            acc = w * w * (target - x) - 2.0 * w * vel
            vel += acc * dt
            x = min(max(x + vel * dt, 0.0), 1.0)
            self.opening[k] = x
        on = np.flatnonzero(self.opening > 0.01)
        self.end = (on[-1] + 1) / RATE if len(on) else 0.0

    def sample(self, t):
        """Opening at clip time t."""
        k = int(round(t * RATE))
        if k < 0 or k >= len(self.opening):
            return 0.0
        return float(self.opening[k])


def pose(opening, style='calm'):
    """-> (drawing, bone, scale_x, scale_y): the style's closed drawing, or its open drawing at the scale the
    presets key for that much opening (cut in at the smallest, like the authored flaps)."""
    att, bone, sx0, sx1, sy0, sy1, closed = STYLES[style]
    if opening < CLOSED:
        return closed, bone, 1.0, 1.0
    o = (opening - CLOSED) / (1 - CLOSED)
    return att, bone, sx0 + (sx1 - sx0) * o, sy0 + (sy1 - sy0) * o


class Lips:
    """The mouth during generated speech: a SpeechTrack built from transcript + clip, or a live level
    (set_level) rendered smooth, drawn with one preset pair (style)."""

    def __init__(self, skel, seed=None):
        self.track = None
        self.t = 0.0
        self.live = None                             # level from set_level
        self.opening = 0.0
        self.style = 'calm'

    def start(self, path, transcript, style='calm'):
        """Both are needed: the audio (timing, loudness) and the transcript (which vowels)."""
        if style not in STYLES:
            raise ValueError('lip-sync style must be one of %s, got %r' % (sorted(STYLES), style))
        if not transcript or not transcript.strip():
            log.error('lip-sync needs a transcript for %r; mouth left to the face layers', path)
            return False
        env = envelope(path)
        if env is None:
            log.error('lip-sync needs a 16-bit PCM WAV, got %r; mouth left to the face layers', path)
            return False
        moras = morae(transcript)
        if not any(v for _, v in moras):
            log.error('lip-sync: no syllables found in transcript %r', transcript)
            return False
        if any(c == '?' for c, _ in moras):          # no reading for part of it: loudness alone, not guessed morae
            self.track, self.t = SpeechTrack(env), 0.0
        else:
            self.track, self.t = SpeechTrack(env, moras, align(env, moras)), 0.0
        self.style = style
        return True

    def stop(self):
        self.track = None

    def set_level(self, level, vowel=None):
        if level is None:
            self.live = None
            return
        if not 0.0 <= level <= 1.0:
            raise ValueError('mouth level must be 0..1, got %r' % level)
        if vowel is not None and vowel not in GAIN:
            raise ValueError('vowel must be one of %s, got %r' % (''.join(GAIN), vowel))
        self.live = level * (GAIN[vowel] if vowel is not None else 1.0)

    def active(self):
        return self.track is not None or self.live is not None or self.opening > 0.02

    def update(self, dt, clock=None):
        """clock: the voice player's position when known (keeps sync), else our own time."""
        if self.track is not None:
            if clock is None or clock + 0.25 < self.t:
                self.t += dt                         # no player yet, or its timer just reset at end of source
            else:
                self.t = clock
            if self.t > self.track.end + LEAD:
                self.track = None
                self.opening = 0.0
            else:
                self.opening = self.track.sample(self.t + min(self.t, LEAD))   # the lead ramps in: no jump at the start
                return
        want = self.live if self.live is not None else 0.0
        rate = 22.0 if want > self.opening else 16.0
        self.opening += (want - self.opening) * (1 - math.exp(-dt * rate))

    def apply(self, skel, slot):
        """Mouth drawing + its bone scale; the other mouth bones at setup."""
        for n in MOUTH_BONES:
            b = skel.find_bone(n)
            b.scale_x, b.scale_y = b.data.scale_x, b.data.scale_y
        att, bone, sx, sy = pose(self.opening, self.style)
        skel.set_attachment(slot, att)
        b = skel.find_bone(bone)
        b.scale_x, b.scale_y = sx, sy
