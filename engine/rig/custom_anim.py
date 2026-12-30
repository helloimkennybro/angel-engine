"""Custom animations: data files -> ordinary rig animations.

A character folder may hold  animations/<name>.json  (made in the Studio's Pose tab, or written by hand). The engine reads
them when the rig loads and adds each one to the skeleton's animation list, so a custom animation is played like any
shipped one (clips, touch areas, the animation controller's "animations" names). Nothing here writes source code and
nothing in a file can run code: a file is numbers and names.

File (format 1):
    {"format": 1, "name": "wave", "duration": 2.0, "loop": false, "replace": false,
     "bones": {"<bone name>": {"rotate":    [{"t": 0.0, "v": 0.0,  "i": "linear"}, {"t": 0.5, "v": -35, "i": "sine_out"}],
                               "translate": [{"t": 0.0, "x": 0.0, "y": 0.0, "i": "linear"}],
                               "scale":     [{"t": 0.0, "x": 1.0, "y": 1.0}],
                               "shear":     [{"t": 0.0, "x": 0.0, "y": 0.0}]}}}
Values are relative to the bone's setup pose (as in Spine: a rotation is added to the setup rotation, a translation
to the setup position, a scale multiplies the setup scale). "i" is the interpolation from that key to the next one, as
in Blender: linear, constant (hold), bezier (smooth), sine/quad/cubic/expo/back in|out|in_out, or "custom" with
"h": [x1, y1, x2, y2] (a cubic bezier on the unit square; y may leave 0..1 for overshoot).

Editing a SHIPPED animation: a document may name one in "base". Its bones' rotate/translate/scale/shear then come only
from this file (import_shipped() writes every shipped track into it, so you start from the real motion), while
everything else the shipped animation does (face, slots, attachments, constraints, events) is kept from the shipped
one. With "replace": true and the shipped name, the edited version plays everywhere the shipped one did; delete the
file and the shipped one is back.
"""
import json
import logging
import os

log = logging.getLogger('custom_anim')

FORMAT = 1
KINDS = ('rotate', 'translate', 'scale', 'shear')
FPS = 30.0                                           # the editor snaps keys to this (the file stores seconds)

# name -> None (linear) | 'stepped' | (x1, y1, x2, y2). Easings are the usual CSS/easings.net cubic-bezier fits.
CURVES = {
    'linear': None,
    'constant': 'stepped',
    'bezier': (0.42, 0.0, 0.58, 1.0),
    'sine_in': (0.12, 0.0, 0.39, 0.0), 'sine_out': (0.61, 1.0, 0.88, 1.0), 'sine_in_out': (0.37, 0.0, 0.63, 1.0),
    'quad_in': (0.11, 0.0, 0.5, 0.0), 'quad_out': (0.5, 1.0, 0.89, 1.0), 'quad_in_out': (0.45, 0.0, 0.55, 1.0),
    'cubic_in': (0.32, 0.0, 0.67, 0.0), 'cubic_out': (0.33, 1.0, 0.68, 1.0), 'cubic_in_out': (0.65, 0.0, 0.35, 1.0),
    'expo_in': (0.7, 0.0, 0.84, 0.0), 'expo_out': (0.16, 1.0, 0.3, 1.0), 'expo_in_out': (0.87, 0.0, 0.13, 1.0),
    'back_in': (0.36, 0.0, 0.66, -0.56), 'back_out': (0.34, 1.56, 0.64, 1.0), 'back_in_out': (0.68, -0.6, 0.32, 1.6),
}
INTERPOLATIONS = tuple(CURVES) + ('custom',)
LABELS = {'linear': 'Linear', 'constant': 'Constant', 'bezier': 'Bezier', 'custom': 'Custom bezier'}


def label(name):
    return LABELS.get(name) or name.replace('_', ' ').title().replace('In Out', 'In-Out')


def curve(key):
    """The curve of a key ('i' and optional 'h'): None, 'stepped' or four normalized bezier numbers."""
    name = key.get('i', 'linear')
    if name == 'custom':
        h = key.get('h')
        if isinstance(h, (list, tuple)) and len(h) == 4 and all(isinstance(v, (int, float)) for v in h):
            return (min(max(float(h[0]), 0.0), 1.0), float(h[1]), min(max(float(h[2]), 0.0), 1.0), float(h[3]))
        return None
    return CURVES.get(name)


def blank(name='new', duration=2.0):
    return {'format': FORMAT, 'name': name, 'duration': float(duration), 'loop': False, 'bones': {}}


# ---------------------------------------------------------------------------------------------------- reading

def normalize(doc):
    """A clean copy of a document: only known tracks and fields, keys sorted by time, numbers as numbers. Raises
    ValueError for something that is not an animation file at all."""
    if not isinstance(doc, dict) or not isinstance(doc.get('bones', {}), dict):
        raise ValueError('not an animation file')
    out = {'format': FORMAT, 'name': str(doc.get('name') or 'animation'),
           'duration': max(float(doc.get('duration', 1.0)), 1.0 / FPS), 'loop': bool(doc.get('loop', False)),
           'bones': {}}
    if doc.get('replace'):
        out['replace'] = True
    if isinstance(doc.get('base'), str) and doc['base']:
        out['base'] = doc['base']
    for bone, tracks in doc.get('bones', {}).items():
        if not isinstance(tracks, dict):
            continue
        clean = {}
        for kind in KINDS:
            keys = []
            for k in tracks.get(kind) or []:
                if not isinstance(k, dict) or not isinstance(k.get('t'), (int, float)):
                    continue
                key = {'t': round(max(float(k['t']), 0.0), 4)}
                if kind == 'rotate':
                    key['v'] = float(k.get('v', 0.0))
                else:
                    d = 1.0 if kind == 'scale' else 0.0
                    key['x'], key['y'] = float(k.get('x', d)), float(k.get('y', d))
                name = k.get('i', 'linear')
                key['i'] = name if name in INTERPOLATIONS else 'linear'
                if key['i'] == 'custom':
                    h = k.get('h')
                    key['h'] = [float(v) for v in h] if isinstance(h, (list, tuple)) and len(h) == 4 else [0.25, 0.1, 0.25, 1.0]
                keys.append(key)
            keys.sort(key=lambda q: q['t'])
            merged = []                                  # one key per time (the later one wins)
            for key in keys:
                if merged and abs(merged[-1]['t'] - key['t']) < 1e-6:
                    merged[-1] = key
                else:
                    merged.append(key)
            if merged:
                clean[kind] = merged
        if clean:
            out['bones'][str(bone)] = clean
    last = max((k['t'] for tr in out['bones'].values() for ks in tr.values() for k in ks), default=0.0)
    out['duration'] = max(out['duration'], last)
    return out


def read_folder(folder):
    """{file stem: normalized document} for every readable animations/*.json (a broken file is skipped and logged)."""
    found = {}
    if not os.path.isdir(folder):
        return found
    for fn in sorted(os.listdir(folder)):
        if not fn.endswith('.json'):
            continue
        try:
            with open(os.path.join(folder, fn), encoding='utf-8') as f:
                found[fn[:-5]] = normalize(json.load(f))
        except (OSError, ValueError, TypeError) as e:
            log.warning('animation file %s skipped: %s', fn, e)
    return found


def problems(doc, data):
    """What in a document the rig cannot use (unknown bones), as readable lines."""
    names = {b.name for b in data.bones}
    return [f'bone "{b}" is not in this rig' for b in doc.get('bones', {}) if b not in names]


# ---------------------------------------------------------------------------------------------------- building

def build(data, doc):
    """A rig animation (3.8 or 4.2, whichever `data` is) from a normalized document. Unknown bones are skipped."""
    index = {b.name: b.index for b in data.bones}
    is42 = bool(getattr(data, 'is42', False))
    timelines = []
    for bone, tracks in doc['bones'].items():
        if bone not in index:
            continue
        for kind in KINDS:
            keys = tracks.get(kind)
            if not keys:
                continue
            keys = list(keys)
            if keys[0]['t'] > 1e-6:                      # before the first key the pose holds that key (Blender), it
                keys.insert(0, dict(keys[0], t=0.0, i='linear'))    # does not jump back to the setup pose
            times = [k['t'] for k in keys]
            values = [k['v'] for k in keys] if kind == 'rotate' else [(k['x'], k['y']) for k in keys]
            curves = [None] * (len(keys) if not is42 else max(len(keys) - 1, 0))
            for i, k in enumerate(keys[:-1]):
                c = curve(k)
                if c is None or c == 'stepped':
                    curves[i] = c
                elif not is42:
                    curves[i] = tuple(c)
                else:                                    # 4.2 keeps sampled absolute beziers, one per value channel
                    from . import spine42
                    t0, t1 = times[i], times[i + 1]
                    chans = [(values[i], values[i + 1])] if kind == 'rotate' else \
                        [(values[i][j], values[i + 1][j]) for j in range(2)]
                    curves[i] = tuple(spine42.SkeletonData._bezier(
                        t0, v0, t1, v1, t0 + (t1 - t0) * c[0], v0 + (v1 - v0) * c[1],
                        t0 + (t1 - t0) * c[2], v0 + (v1 - v0) * c[3]) for v0, v1 in chans)
            timelines.append((kind, index[bone], times, values, curves))
    duration = max(float(doc['duration']), max((t[2][-1] for t in timelines), default=0.0))
    if is42:
        from . import spine42
        made = [spine42.Timeline42(*t) for t in timelines]
    else:
        from . import spine
        made = None
    kept = []                                            # what a shipped base does besides moving bones
    base = shipped(data, doc.get('base'))
    if base is not None:
        kept = [tl for tl in base.timelines if tl.kind not in KINDS]
    if is42:
        return spine42.Animation42(doc['name'], made + kept, duration)
    return spine.Animation(doc['name'], timelines + [_as_tuple(tl) for tl in kept], duration)


def _as_tuple(tl):
    """3.8 animations keep timelines as tuples (kind, target, times, values, curves) in the constructor's input."""
    return tl if isinstance(tl, tuple) else (tl.kind, tl.target, tl.times, tl.values, tl.curves)


def shipped(data, name):
    """The shipped animation called `name` (even while an edited version replaces it), or None."""
    a = data.animations.get(name) if name else None
    if a is None:
        return None
    return getattr(a, 'shipped', None) or (None if getattr(a, 'custom', False) else a)


def unregister(data):
    """Drop every custom animation from the skeleton data (before a reload re-reads the folder)."""
    for name in [n for n, a in data.animations.items() if getattr(a, 'custom', False)]:
        original = getattr(data.animations[name], 'shipped', None)
        if original is not None:
            data.animations[name] = original             # the shipped one comes back
        else:
            del data.animations[name]


def register_shipped(data, folder):
    """The character's own SHIPPED clips (characters/<id>/clips/*.json): the same files as animations/, but they belong to the
    character like the rig's own animations do. They are not the user's data: "Reset all" leaves them, the Pose tab lists them
    under the shipped animations (open a copy, or edit in place; deleting that edit brings the shipped clip back). Returns the
    names added; a name the rig already has is skipped."""
    added = []
    for stem, doc in read_folder(folder).items():
        name = doc['name'] or stem
        if name in data.animations:
            log.warning('clip "%s" (file %s) has the name of a rig animation: skipped', name, stem)
            continue
        for line in problems(doc, data):
            log.warning('clip "%s": %s', name, line)
        data.animations[name] = build(data, doc)         # (no "custom" mark: it is a shipped animation)
        added.append(name)
    return added


def register(data, folder):
    """Add every animation file of `folder` to the skeleton data. A file does not replace a shipped animation of the
    same name unless it says "replace": true. Returns the names added."""
    added = []
    for stem, doc in read_folder(folder).items():
        name = doc['name'] or stem
        if name in data.animations and not doc.get('replace') and not getattr(data.animations[name], 'custom', False):
            log.warning('animation "%s" (file %s) has the name of a shipped animation: skipped (set "replace" to override)',
                        name, stem)
            continue
        for line in problems(doc, data):
            log.warning('animation "%s": %s', name, line)
        anim = build(data, doc)
        anim.custom = True
        original = shipped(data, name)
        if original is not None:
            anim.shipped = original
        data.animations[name] = anim
        added.append(name)
    return added


# ---------------------------------------------------------------------------------------------------- posing (editor)

def pose(skel, anim, t):
    """Set the skeleton to the animation at time t (setup pose first), the same way playing it would; bones only."""
    skel.set_to_setup()
    if getattr(skel, 'is42', False):
        from .spine42 import apply_timeline
    else:
        from .spine import apply_timeline
    for tl in anim.timelines:
        if tl.kind in KINDS:
            apply_timeline(tl, skel, t, 1.0, True)


# ---------------------------------------------------------------------------------------------------- shipped -> document

def _fit_handles(samples, t0, v0, t1, v1):
    """The (x1, y1, x2, y2) of a unit-square cubic bezier that reproduces a 4.2 curve's nine sampled points, and the
    worst deviation of the fit (0..1 of the value range). The samples sit at parameters 0.1 .. 0.9."""
    dt, dv = t1 - t0, v1 - v0
    if abs(dv) < 1e-9 or dt <= 1e-9:
        return None
    ss = [(i + 1) / 10.0 for i in range(9)]
    xs = [(samples[2 * i] - t0) / dt for i in range(9)]
    ys = [(samples[2 * i + 1] - v0) / dv for i in range(9)]

    def solve(vals):
        # vals(s) = 3(1-s)^2 s a + 3(1-s) s^2 b + s^3 : least squares in (a, b)
        saa = sab = sbb = sa = sb = 0.0
        for s_, v in zip(ss, vals):
            ca, cb, r = 3 * (1 - s_) ** 2 * s_, 3 * (1 - s_) * s_ ** 2, v - s_ ** 3
            saa += ca * ca
            sab += ca * cb
            sbb += cb * cb
            sa += ca * r
            sb += cb * r
        det = saa * sbb - sab * sab
        if abs(det) < 1e-12:
            return None
        return ((sa * sbb - sb * sab) / det, (sb * saa - sa * sab) / det)

    fx, fy = solve(xs), solve(ys)
    if fx is None or fy is None:
        return None
    h = (min(max(fx[0], 0.0), 1.0), fy[0], min(max(fx[1], 0.0), 1.0), fy[1])
    worst = 0.0
    for s_, x, y in zip(ss, xs, ys):
        bx = 3 * (1 - s_) ** 2 * s_ * h[0] + 3 * (1 - s_) * s_ ** 2 * h[2] + s_ ** 3
        by = 3 * (1 - s_) ** 2 * s_ * h[1] + 3 * (1 - s_) * s_ ** 2 * h[3] + s_ ** 3
        worst = max(worst, abs(bx - x), abs(by - y))
    return h, worst


def _key(kind, t, v, i='linear', h=None):
    key = {'t': round(t, 4), 'i': i}
    if kind == 'rotate':
        key['v'] = float(v)
    else:
        key['x'], key['y'] = float(v[0]), float(v[1])
    if h is not None:
        key['h'] = [round(float(x), 4) for x in h]
    return key


def _channel_curve(c, j, t0, v0, t1, v1):
    """One interval's curve of channel j as ('linear'|'constant'|handles|'bake', handles)."""
    if c is None:
        return 'linear', None
    if c == 'stepped':
        return 'constant', None
    if isinstance(c, tuple) and len(c) == 4 and all(isinstance(x, (int, float)) for x in c):
        return 'custom', c                                   # 3.8: normalized handles, shared by every channel
    fit = _fit_handles(c[j], t0, v0, t1, v1)
    if fit is None:
        if all(abs(c[j][2 * i + 1] - v0) < 1e-4 for i in range(9)) and abs(v1 - v0) < 1e-4:
            return 'flat', None                              # this channel does not change here: any ease fits it
        return 'bake', None                                  # start = end, but the curve swings out and back
    h, worst = fit
    return ('custom', h) if worst < 0.012 else ('bake', None)


TOLERANCE = {'rotate': 0.12, 'translate': 0.12, 'shear': 0.12, 'scale': 0.002}      # degrees / units / times
MIN_STEP = 1.0 / 240.0


def _refine(f, kind, t0, t1, out, depth=0):
    """Interior times between t0 and t1 at which a straight line between keys stops following f (a function returning a
    tuple of values), found by halving until it follows within TOLERANCE. Appends to `out` in time order."""
    if t1 - t0 <= MIN_STEP * 1.5 or depth > 9:
        return
    v0, v1 = f(t0), f(t1)
    tol = TOLERANCE[kind]
    for q in (0.25, 0.5, 0.75):
        vq = f(t0 + (t1 - t0) * q)
        if max(abs(a + (b - a) * q - c) for a, b, c in zip(v0, v1, vq)) > tol:
            mid = (t0 + t1) / 2
            _refine(f, kind, t0, mid, out, depth + 1)
            out.append(mid)
            _refine(f, kind, mid, t1, out, depth + 1)
            return


def _hold_setup(kind, keys):
    """A shipped track keeps the bone at its setup pose until its first key; a document would hold the first key
    instead, so a track starting after 0 gets an explicit setup-pose key at 0 that holds (constant)."""
    if keys and keys[0]['t'] > 1e-6:
        ident = 0.0 if kind == 'rotate' else ((1.0, 1.0) if kind == 'scale' else (0.0, 0.0))
        keys.insert(0, _key(kind, 0.0, ident, 'constant'))
    return keys


def _tl_track(tl):
    """A rig timeline as (times, per-key values (floats or (x, y)), curves, channel count)."""
    return list(tl.times), list(tl.values), list(tl.curves), (1 if tl.kind == 'rotate' else 2)


def _single_axis_value(tl, v):
    return v if isinstance(v, (int, float)) else v[0]


def _channel_sampler(tls, kind):
    """f(t) -> tuple of the channel's values at t (1 for rotate/shear-less, 2 otherwise) from the shipped timelines of one bone+kind
    (one timeline, or separate x / y ones in 4.2). Before a track's first key the bone is at its setup pose (0, or 1 for scale)."""
    dflt = 1.0 if kind == 'scale' else 0.0

    def at(t):
        xy = [dflt, dflt]
        for tl in tls:
            sv = tl.sample(max(t + 2e-5, tl.times[0]))
            if sv is None:
                continue
            if kind == 'rotate':
                return (sv if isinstance(sv, (int, float)) else sv[0],)
            if getattr(tl, 'axis', 2) == 2:
                xy = [sv[0], sv[1]]
            else:
                xy[tl.axis] = sv if isinstance(sv, (int, float)) else sv[0]
        return (dflt,) if kind == 'rotate' else tuple(xy)
    return at


def window_of_shipped(data, name, t0, t1, skip=None, out_name=None):
    """A document with the bone motion of shipped animation `name` between t0 and t1 seconds, starting at time 0, so a short passage
    of a long gesture can play on its own. `skip`: a compiled regex; bones whose name matches are left out (the face's bones). Values
    stay relative to the setup pose, as in the shipped animation, so the passage looks exactly as it did there. Keys are the
    fewest straight lines that follow the motion within TOLERANCE."""
    anim = shipped(data, name)
    if anim is None:
        raise KeyError(name)
    bones = {b.index: b.name for b in data.bones}
    dur = round(t1 - t0, 4)
    doc = blank(out_name or name, dur)
    groups = {}
    for tl in anim.timelines:
        if tl.kind in KINDS and tl.target in bones and not (skip is not None and skip.search(bones[tl.target])):
            groups.setdefault((tl.target, tl.kind), []).append(tl)
    for (bi, kind), tls in sorted(groups.items()):
        f = _channel_sampler(tls, kind)
        g = lambda tt, f=f: f(t0 + tt)
        inner = []
        _refine(g, kind, 0.0, dur, inner)
        keys = []
        for tt in [0.0] + inner + [dur]:
            v = g(tt)
            keys.append(_key(kind, tt, v[0] if kind == 'rotate' else v, 'linear'))
        doc['bones'].setdefault(bones[bi], {})[kind] = keys
    return normalize(doc)


def import_shipped(data, name):
    """A document holding every bone track of the shipped animation `name`, so it can be edited. Eases are recovered
    as bezier handles where the fit is exact; an interval that no single bezier reproduces is baked into keys every
    1/FPS (so the motion stays what it was). Returns (document, notes) or raises KeyError."""
    anim = shipped(data, name)
    if anim is None:
        raise KeyError(name)
    bones = {b.index: b.name for b in data.bones}
    doc = blank(name, float(getattr(anim, 'duration', 1.0)))
    doc['base'] = name
    notes = []
    groups = {}                                              # (bone index, kind) -> [timelines]
    for tl in anim.timelines:
        if tl.kind in KINDS and tl.target in bones:
            groups.setdefault((tl.target, tl.kind), []).append(tl)
    baked = 0
    for (bi, kind), tls in sorted(groups.items()):
        tr = doc['bones'].setdefault(bones[bi], {})
        axes = {getattr(t, 'axis', 2) for t in tls}
        if len(tls) == 1 and (2 in axes or kind == 'rotate'):
            tl = tls[0]
            times, values, curves, chans = _tl_track(tl)
            keys = []
            for i, t in enumerate(times):
                v = values[i]
                if i == len(times) - 1:
                    keys.append(_key(kind, t, v))
                    continue
                t1, v1 = times[i + 1], values[i + 1]
                verdicts = []
                for j in range(chans):
                    a0 = v if chans == 1 else v[j]
                    a1 = v1 if chans == 1 else v1[j]
                    verdicts.append(_channel_curve(curves[i] if i < len(curves) else None, j, t, a0, t1, a1))
                live = [x for x in verdicts if x[0] != 'flat'] or [('linear', None)]
                kinds_ = {x[0] for x in live}
                ok = len(kinds_) == 1 and 'bake' not in kinds_
                if ok and 'custom' in kinds_:
                    hs = [x[1] for x in live]
                    ok = all(max(abs(p - q) for p, q in zip(hs[0], hh)) < 0.03 for hh in hs[1:])
                if ok:
                    kind_ = live[0][0]
                    keys.append(_key(kind, t, v, kind_, live[0][1] if kind_ == 'custom' else None))
                else:                                        # in-between keys until straight lines follow the motion
                    keys.append(_key(kind, t, v, 'linear'))
                    inner = []

                    def val(tt, tl=tl):
                        sv = tl.sample(tt + 2e-5)
                        return (sv,) if isinstance(sv, (int, float)) else tuple(sv)
                    _refine(val, kind, t, t1, inner)
                    for tt in inner:
                        keys.append(_key(kind, tt, val(tt)[0] if chans == 1 else val(tt), 'linear'))
                        baked += 1
            tr[kind] = _hold_setup(kind, keys)
        else:                                                # separate x / y timelines (4.2): sample both, bake
            end = max(t.times[-1] for t in tls)
            start = min(t.times[0] for t in tls)
            times = sorted({round(x, 4) for t in tls for x in t.times})
            dflt = 1.0 if kind == 'scale' else 0.0
            keys = []
            def at(tt):
                xy = [dflt, dflt]
                for t in tls:
                    sv = t.sample(max(tt + 2e-5, t.times[0]))      # (a key time was rounded to 4 digits: look just past it)
                    if sv is None:
                        continue
                    if getattr(t, 'axis', 2) == 2:
                        xy = [sv[0], sv[1]]
                    else:
                        xy[t.axis] = sv if isinstance(sv, (int, float)) else sv[0]
                return xy
            def holds(tt):
                """True when one of the tracks holds its value over the interval starting at tt (it jumps at the end)."""
                for t in tls:
                    if tt >= t.times[0] and tt < t.times[-1]:
                        j = max(i for i, x in enumerate(t.times) if x <= tt + 1e-6)
                        if j < len(t.curves) and t.curves[j] == 'stepped':
                            return True
                return False

            for i, t in enumerate(times):
                keys.append(_key(kind, t, at(t), 'linear'))
                if i < len(times) - 1:
                    nxt = times[i + 1]
                    jump = holds(t) and nxt - t > 0.004       # a held track jumps at the next key: keep it a jump
                    end = nxt - 0.001 if jump else nxt
                    inner = []
                    _refine(lambda tt: tuple(at(tt)), kind, t, end, inner)
                    for tt in inner:
                        keys.append(_key(kind, tt, at(tt), 'linear'))
                        baked += 1
                    if jump:
                        keys.append(_key(kind, end, at(end), 'linear'))
                        baked += 1
            tr[kind] = _hold_setup(kind, keys)
            notes.append(f'{bones[bi]} {kind}: x and y were separate tracks, now one')
    if baked:
        notes.append(f'{baked} in-between keys were added where an ease could not be one bezier')
    return normalize(doc), notes
