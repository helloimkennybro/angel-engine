"""Reader for Spine 4.2 JSON skeletons (.json). Pure python + numpy.

Fills exactly the structures spine42.py's binary reader fills (spine42.SkeletonData), so posing, constraints, physics and drawing need no
changes: a JSON export and the .skel export of the same project give the same data (tools/_work/spine_json_test.py checks that, bone by bone,
timeline by timeline, against Esoteric's public example skeletons, and then poses both with every animation).

The layout follows the official SkeletonJson reader of the 4.2 runtimes. Curves: "stepped", a single bezier ("curve": [cx1, cy1, cx2, cy2]) or
one bezier per animated value (4 numbers each); the older "curve": number + "c2"/"c3"/"c4" spelling is read too."""
import json

import numpy as np

from . import spine42 as S

INHERIT = ('normal', 'onlyTranslation', 'noRotationOrReflection', 'noScale', 'noScaleOrReflection')
BLEND = ('normal', 'additive', 'multiply', 'screen')
POSITION_MODE = ('fixed', 'percent')
SPACING_MODE = ('length', 'fixed', 'percent', 'proportional')
ROTATE_MODE = ('tangent', 'chain', 'chainScale')
SEQUENCE_MODE = ('hold', 'once', 'loop', 'pingpong', 'onceReverse', 'loopReverse', 'pingpongReverse')
PHYSICS = {'inertia': 'physicsinertia', 'strength': 'physicsstrength', 'damping': 'physicsdamping', 'mass': 'physicsmass',
           'wind': 'physicswind', 'gravity': 'physicsgravity', 'mix': 'physicsmix'}


def _hex(value, default='ffffffff'):
    """'rrggbbaa' / 'rrggbb' -> tuple of floats (as many components as there are bytes)."""
    value = value if value is not None else default
    return tuple(int(value[i:i + 2], 16) / 255.0 for i in range(0, len(value), 2))


def _num(m, key, default=0.0):
    v = m.get(key)
    return float(default if v is None else v)


def _index(names, name, what):
    try:
        return names[name]
    except KeyError:
        raise ValueError('skeleton json: %s "%s" does not exist' % (what, name))


class _Json:
    def __init__(self, doc):
        self.doc = doc

    # ---- curves ---------------------------------------------------------------------------------------------------
    @staticmethod
    def curve_numbers(frame, count):
        """The control points of frame["curve"] as a flat list of 4 numbers per value, or None (linear) / 'stepped'."""
        c = frame.get('curve')
        if c is None:
            return None
        if c == 'stepped':
            return 'stepped'
        if isinstance(c, (list, tuple)):
            return list(map(float, c)) + [0.0, 0.0, 1.0, 1.0] * max(0, count - len(c) // 4)
        out = [float(c), _num(frame, 'c2', 0.0), _num(frame, 'c3', 1.0), _num(frame, 'c4', 1.0)]
        for j in range(1, count):
            out += [_num(frame, 'c%d' % (4 * j + 1), 0.0), _num(frame, 'c%d' % (4 * j + 2), 0.0),
                    _num(frame, 'c%d' % (4 * j + 3), 1.0), _num(frame, 'c%d' % (4 * j + 4), 1.0)]
        return out

    def series(self, frames, count, values_of, scale=1.0):
        """times, values, curves for a list of JSON frames. values_of(frame) -> tuple of `count` numbers (already scaled)."""
        times, values, curves = [], [], []
        for i, f in enumerate(frames):
            t = _num(f, 'time', 0.0)
            v = tuple(values_of(f))
            times.append(t)
            values.append(v)
            if i == len(frames) - 1:
                break
            nxt = frames[i + 1]
            c = self.curve_numbers(f, count)
            if c is None:
                curves.append(None)
            elif c == 'stepped':
                curves.append('stepped')
            else:
                t2, v2 = _num(nxt, 'time', 0.0), tuple(values_of(nxt))
                curves.append(tuple(S.SkeletonData._bezier(t, v[j], t2, v2[j], c[4 * j], c[4 * j + 1] * scale, c[4 * j + 2], c[4 * j + 3] * scale)
                                    for j in range(count)))
        return times, values, curves


def SkeletonData(path):
    with open(path, 'rb') as f:
        raw = f.read()
    doc = json.loads(raw.decode('utf-8-sig'))
    return from_document(doc)


def from_document(doc):
    J = _Json(doc)
    sk = object.__new__(S.SkeletonData)
    head = doc.get('skeleton') or {}
    sk.hash = head.get('hash', '')
    sk.version = head.get('spine', '4.2')
    if not str(sk.version).startswith('4.'):
        raise ValueError('spine json %s is not a Spine 4 skeleton (4.2 is supported)' % sk.version)
    sk.x, sk.y, sk.width, sk.height = (_num(head, k) for k in ('x', 'y', 'width', 'height'))
    sk.reference_scale = _num(head, 'referenceScale', 100.0)
    if 'fps' in head:
        sk.fps = _num(head, 'fps', 30.0)

    # ---- bones, slots
    sk.bones = []
    bone_ix = {}
    for i, m in enumerate(doc.get('bones', [])):
        parent = sk.bones[bone_ix[m['parent']]] if m.get('parent') is not None else None
        b = S.BoneData(i, m['name'], parent)
        b.rotation, b.x, b.y = _num(m, 'rotation'), _num(m, 'x'), _num(m, 'y')
        b.scale_x, b.scale_y = _num(m, 'scaleX', 1.0), _num(m, 'scaleY', 1.0)
        b.shear_x, b.shear_y, b.length = _num(m, 'shearX'), _num(m, 'shearY'), _num(m, 'length')
        b.mode = INHERIT.index(m.get('inherit', m.get('transform', 'normal')))        # 4.0 and 4.1 call the key "transform"
        b.skin_required = bool(m.get('skin', False))
        sk.bones.append(b)
        bone_ix[m['name']] = i
    sk.slots = []
    slot_ix = {}
    for i, m in enumerate(doc.get('slots', [])):
        s = S.SlotData(i, m['name'], sk.bones[_index(bone_ix, m['bone'], 'bone')])
        s.color = _hex(m.get('color'))
        s.dark = _hex(m['dark'], 'ffffff') if m.get('dark') else None
        s.attachment = m.get('attachment')
        s.blend = BLEND.index(m.get('blend', 'normal'))
        sk.slots.append(s)
        slot_ix[m['name']] = i

    # ---- constraints (the list order is the file order; "order" is the update order)
    def bones_of(m):
        return [sk.bones[_index(bone_ix, n, 'bone')] for n in m.get('bones', [])]

    sk.ik, ik_ix = [], {}
    for m in doc.get('ik', []):
        c = type('IkData', (), {})()
        c.name, c.order, c.skin_required = m['name'], int(m.get('order', 0)), bool(m.get('skin', False))
        c.bones, c.target = bones_of(m), sk.bones[_index(bone_ix, m['target'], 'bone')]
        c.bend = 1 if m.get('bendPositive', True) else -1
        c.compress, c.stretch, c.uniform = bool(m.get('compress', False)), bool(m.get('stretch', False)), bool(m.get('uniform', False))
        c.mix, c.softness = _num(m, 'mix', 1.0), _num(m, 'softness', 0.0)
        ik_ix[c.name] = len(sk.ik)
        sk.ik.append(c)
    sk.transform, tf_ix = [], {}
    for m in doc.get('transform', []):
        c = type('TransformData', (), {})()
        c.name, c.order, c.skin_required = m['name'], int(m.get('order', 0)), bool(m.get('skin', False))
        c.bones, c.target = bones_of(m), sk.bones[_index(bone_ix, m['target'], 'bone')]
        c.local, c.relative = bool(m.get('local', False)), bool(m.get('relative', False))
        c.off_rot, c.off_x, c.off_y = _num(m, 'rotation'), _num(m, 'x'), _num(m, 'y')
        c.off_sx, c.off_sy, c.off_shy = _num(m, 'scaleX'), _num(m, 'scaleY'), _num(m, 'shearY')
        c.mix_rotate = _num(m, 'mixRotate', 1.0)
        c.mix_x = _num(m, 'mixX', 1.0)
        c.mix_y = _num(m, 'mixY', c.mix_x)
        c.mix_scale_x = _num(m, 'mixScaleX', 1.0)
        c.mix_scale_y = _num(m, 'mixScaleY', c.mix_scale_x)
        c.mix_shear_y = _num(m, 'mixShearY', 1.0)
        tf_ix[c.name] = len(sk.transform)
        sk.transform.append(c)
    sk.path, path_ix = [], {}
    for m in doc.get('path', []):
        c = type('PathData', (), {})()
        c.name, c.order, c.skin_required = m['name'], int(m.get('order', 0)), bool(m.get('skin', False))
        c.bones, c.target = bones_of(m), sk.slots[_index(slot_ix, m['target'], 'slot')]
        c.position_mode = POSITION_MODE.index(m.get('positionMode', 'percent'))
        c.spacing_mode = SPACING_MODE.index(m.get('spacingMode', 'length'))
        c.rotate_mode = ROTATE_MODE.index(m.get('rotateMode', 'tangent'))
        c.off_rot, c.position, c.spacing = _num(m, 'rotation'), _num(m, 'position'), _num(m, 'spacing')
        c.mix_rotate = _num(m, 'mixRotate', 1.0)
        c.mix_x = _num(m, 'mixX', 1.0)
        c.mix_y = _num(m, 'mixY', c.mix_x)
        path_ix[c.name] = len(sk.path)
        sk.path.append(c)
    sk.physics, ph_ix = [], {}
    for m in doc.get('physics', []):
        c = type('PhysicsData', (), {})()
        c.name, c.order, c.skin_required = m['name'], int(m.get('order', 0)), bool(m.get('skin', False))
        c.bone = sk.bones[_index(bone_ix, m['bone'], 'bone')]
        c.x, c.y, c.rotate = _num(m, 'x'), _num(m, 'y'), _num(m, 'rotate')
        c.scale_x, c.shear_x = _num(m, 'scaleX'), _num(m, 'shearX')
        c.limit = _num(m, 'limit', 5000.0)
        c.step = 1.0 / _num(m, 'fps', 60.0)
        c.inertia, c.strength, c.damping = _num(m, 'inertia', 1.0), _num(m, 'strength', 100.0), _num(m, 'damping', 1.0)
        c.mass_inverse = 1.0 / _num(m, 'mass', 1.0)
        c.wind, c.gravity, c.mix = _num(m, 'wind'), _num(m, 'gravity'), _num(m, 'mix', 1.0)
        for k in ('inertia', 'strength', 'damping', 'mass', 'wind', 'gravity', 'mix'):
            setattr(c, k + '_global', bool(m.get(k + 'Global', False)))
        ph_ix[c.name] = len(sk.physics)
        sk.physics.append(c)

    # ---- skins and attachments
    sk._linked = []
    sk.skins, skin_ix = [], {}
    skin_docs = doc.get('skins', [])
    if isinstance(skin_docs, dict):                                 # (very old exports: a map of name -> attachments)
        skin_docs = [{'name': k, 'attachments': v} for k, v in skin_docs.items()]
    ordered = [m for m in skin_docs if m.get('name', 'default') == 'default'] + [m for m in skin_docs if m.get('name', 'default') != 'default']
    sk.default_skin = None
    for m in ordered:
        skin = {'name': m.get('name', 'default'), 'bones': [sk.bones[_index(bone_ix, n, 'bone')] for n in m.get('bones', [])], 'constraints': [],
                'attachments': {}}
        skin['constraints'] += [sk.ik[_index(ik_ix, n, 'ik constraint')] for n in m.get('ik', [])]
        skin['constraints'] += [sk.transform[_index(tf_ix, n, 'transform constraint')] for n in m.get('transform', [])]
        skin['constraints'] += [sk.path[_index(path_ix, n, 'path constraint')] for n in m.get('path', [])]
        skin['constraints'] += [sk.physics[_index(ph_ix, n, 'physics constraint')] for n in m.get('physics', [])]
        skin_ix[skin['name']] = len(sk.skins)
        sk.skins.append(skin)
        if skin['name'] == 'default':
            sk.default_skin = skin
        for slot_name, entries in (m.get('attachments') or {}).items():
            slot = _index(slot_ix, slot_name, 'slot')
            into = skin['attachments'].setdefault(slot, {})
            for key, am in entries.items():
                att = _attachment(sk, J, am, slot, key, sk.slots)
                if att is not None:
                    into[key] = att
    for att, skin_name, slot, parent_name, inherit in sk._linked:
        parent = sk.skins[_index(skin_ix, skin_name, 'skin')]['attachments'][slot][parent_name]
        att.parent = parent
        att.bones, att.vertices = parent.bones, parent.vertices
        att.uvs, att.triangles, att.hull = parent.uvs, parent.triangles, parent.hull
        att.deform_parent = parent if inherit else att

    # ---- events
    sk.events, ev_ix = [], {}
    for name, m in (doc.get('events') or {}).items():
        e = type('EventData', (), {})()
        e.name, e.int, e.float, e.string = name, int(_num(m, 'int')), _num(m, 'float'), m.get('string')
        e.audio = m.get('audio') or None
        if e.audio is not None:
            e.volume, e.balance = _num(m, 'volume', 1.0), _num(m, 'balance')
        ev_ix[name] = len(sk.events)
        sk.events.append(e)

    # ---- animations
    ctx = dict(bone_ix=bone_ix, slot_ix=slot_ix, ik_ix=ik_ix, tf_ix=tf_ix, path_ix=path_ix, ph_ix=ph_ix, skin_ix=skin_ix, ev_ix=ev_ix)
    sk.animations = {}
    for name, am in (doc.get('animations') or {}).items():
        sk.animations[name] = _animation(sk, J, name, am, ctx)
    return sk


def _vertices(m, count_key, uvs_len=None):
    """(bones, vertices, length): unweighted -> (None, floats, n*2); weighted -> the spine layout used by the binary reader."""
    verts = [float(v) for v in m.get('vertices', [])]
    length = int(uvs_len if uvs_len is not None else m.get(count_key, 0) * 2)
    if len(verts) == length:
        return None, np.array(verts, dtype=np.float64), length
    bones, weights, i = [], [], 0
    while i < len(verts):
        k = int(verts[i])
        i += 1
        bones.append(k)
        for _ in range(k):
            bones.append(int(verts[i]))
            weights += (verts[i + 1], verts[i + 2], verts[i + 3])
            i += 4
    return bones, np.array(weights, dtype=np.float64), length


def _sequence(m):
    q = m.get('sequence')
    if q is None:
        return None
    if q is True:
        q = {}
    return S.Sequence(int(q.get('count', 1)), int(q.get('start', 1)), int(q.get('digits', 0)), int(q.get('setupIndex', 0)))


def _attachment(sk, J, m, slot, key, slots):
    kind = m.get('type', 'region')
    name = m.get('name', key)
    if kind == 'region':
        a = S.Attachment('region', name)
        a.path = m.get('path', name)
        a.color = _hex(m.get('color'))
        a.sequence = _sequence(m)
        a.rotation = _num(m, 'rotation')
        a.x, a.y, a.scale_x, a.scale_y = _num(m, 'x'), _num(m, 'y'), _num(m, 'scaleX', 1.0), _num(m, 'scaleY', 1.0)
        a.width, a.height = _num(m, 'width', 32.0), _num(m, 'height', 32.0)
    elif kind == 'boundingbox':
        a = S.Attachment('bbox', name)
        a.bones, a.vertices, _ = _vertices(m, 'vertexCount')
    elif kind == 'mesh':
        a = S.Attachment('mesh', name)
        a.path = m.get('path', name)
        a.color = _hex(m.get('color'))
        a.sequence = _sequence(m)
        uvs = [float(v) for v in m.get('uvs', [])]
        a.hull = int(m.get('hull', 0))
        a.bones, a.vertices, length = _vertices(m, 'vertexCount', len(uvs))
        a.uvs = np.array(uvs, dtype=np.float64)
        a.triangles = np.array(m.get('triangles', []), dtype=np.int32)
        a.deform_parent = a
    elif kind == 'linkedmesh':
        a = S.Attachment('mesh', name)
        a.path = m.get('path', name)
        a.color = _hex(m.get('color'))
        a.sequence = _sequence(m)
        a.inherit_deform = bool(m.get('timelines', True))
        sk._linked.append((a, m.get('skin', 'default'), slot, m['parent'], a.inherit_deform))
    elif kind == 'path':
        a = S.Attachment('path', name)
        a.closed, a.constant_speed = bool(m.get('closed', False)), bool(m.get('constantSpeed', True))
        a.bones, a.vertices, length = _vertices(m, 'vertexCount')
        a.lengths = [float(v) for v in m.get('lengths', [])]
    elif kind == 'point':
        a = S.Attachment('point', name)
        a.rotation, a.x, a.y = _num(m, 'rotation'), _num(m, 'x'), _num(m, 'y')
    elif kind == 'clipping':
        a = S.Attachment('clipping', name)
        a.end_slot = _index({s.name: s.index for s in slots}, m['end'], 'slot') if m.get('end') else len(slots) - 1
        a.bones, a.vertices, _ = _vertices(m, 'vertexCount')
    else:
        raise ValueError('unknown attachment type %s' % kind)
    a.slot_index = slot
    return a


def _animation(sk, J, name, am, ctx):
    timelines = []
    duration = 0.0

    def add(kind, target, times, values, curves, axis=2, **extra):
        nonlocal duration
        tl = S.Timeline42(kind, target, times, values, curves, extra)
        tl.axis = axis
        timelines.append(tl)
        if times:
            duration = max(duration, times[-1])

    def one(frames, count, getter, scale=1.0):
        times, values, curves = J.series(frames, count, getter, scale)
        if count == 1:
            values = [v[0] for v in values]
        return times, values, curves

    # slots
    for slot_name, tls in (am.get('slots') or {}).items():
        slot = _index(ctx['slot_ix'], slot_name, 'slot')
        for key, frames in tls.items():
            if key == 'attachment':
                times = [_num(f, 'time') for f in frames]
                add('attachment', slot, times, [f.get('name') for f in frames], [None] * len(frames))
            elif key in ('rgba', 'rgb'):
                n = 4 if key == 'rgba' else 3
                t, v, c = J.series(frames, n, lambda f: _hex(f.get('color'), 'ffffffff' if n == 4 else 'ffffff'))
                add(key, slot, t, v, c)
            elif key in ('rgba2', 'rgb2'):
                n = 7 if key == 'rgba2' else 6
                light = 'ffffffff' if key == 'rgba2' else 'ffffff'
                t, v, c = J.series(frames, n, lambda f: _hex(f.get('light'), light) + _hex(f.get('dark'), 'ffffff'))
                add('twocolor' if key == 'rgba2' else 'rgb2', slot, t, v, c)
            elif key == 'alpha':
                t, v, c = one(frames, 1, lambda f: (_num(f, 'value', 0.0),))
                add('alpha', slot, t, v, c)
            else:
                raise ValueError('unknown slot timeline "%s"' % key)

    # bones
    for bone_name, tls in (am.get('bones') or {}).items():
        bone = _index(ctx['bone_ix'], bone_name, 'bone')
        for key, frames in tls.items():
            if key == 'inherit':
                add('inherit', bone, [_num(f, 'time') for f in frames], [INHERIT.index(f.get('inherit', 'normal')) for f in frames], [None] * len(frames))
                continue
            kind = {'rotate': 'rotate', 'translate': 'translate', 'translatex': 'translate', 'translatey': 'translate', 'scale': 'scale',
                    'scalex': 'scale', 'scaley': 'scale', 'shear': 'shear', 'shearx': 'shear', 'sheary': 'shear'}.get(key)
            if kind is None:
                raise ValueError('unknown bone timeline "%s"' % key)
            base = 1.0 if kind == 'scale' else 0.0
            if key == 'rotate':
                t, v, c = one(frames, 1, lambda f: (_num(f, 'value', _num(f, 'angle', 0.0)),))
                axis = 2
            elif key in ('translate', 'scale', 'shear'):
                t, v, c = one(frames, 2, lambda f, b=base: (_num(f, 'x', b), _num(f, 'y', b)))
                axis = 2
            else:
                t, v, c = one(frames, 1, lambda f, b=base: (_num(f, 'value', b),))
                axis = 0 if key.endswith('x') else 1
            add(kind, bone, t, v, c, axis)

    # constraints
    for cname, frames in (am.get('ik') or {}).items():
        index = _index(ctx['ik_ix'], cname, 'ik constraint')
        times, values, curves = J.series(frames, 2, lambda f: (_num(f, 'mix', 1.0), _num(f, 'softness', 0.0)))
        full = [(v[0], v[1], 1 if f.get('bendPositive', True) else -1, bool(f.get('compress', False)), bool(f.get('stretch', False)))
                for v, f in zip(values, frames)]
        add('ik', index, times, full, curves)
    for cname, frames in (am.get('transform') or {}).items():
        index = _index(ctx['tf_ix'], cname, 'transform constraint')

        def six(f):
            rot, x = _num(f, 'mixRotate', 1.0), _num(f, 'mixX', 1.0)
            sx = _num(f, 'mixScaleX', 1.0)
            return (rot, x, _num(f, 'mixY', x), sx, _num(f, 'mixScaleY', sx), _num(f, 'mixShearY', 1.0))
        t, v, c = J.series(frames, 6, six)
        add('transform', index, t, v, c)
    for cname, tls in (am.get('path') or {}).items():
        index = _index(ctx['path_ix'], cname, 'path constraint')
        for key, frames in tls.items():
            if key in ('position', 'spacing'):
                t, v, c = one(frames, 1, lambda f: (_num(f, 'value', 0.0),))
                add('path' + key, index, t, v, c)
            elif key == 'mix':
                def three(f):
                    x = _num(f, 'mixX', 1.0)
                    return (_num(f, 'mixRotate', 1.0), x, _num(f, 'mixY', x))
                t, v, c = J.series(frames, 3, three)
                add('pathmix', index, t, v, c)
            else:
                raise ValueError('unknown path timeline "%s"' % key)
    for cname, tls in (am.get('physics') or {}).items():
        index = _index(ctx['ph_ix'], cname, 'physics constraint') if cname else -1
        for key, frames in tls.items():
            if key == 'reset':
                times = [_num(f, 'time') for f in frames]
                add('physicsreset', index, times, times, [None] * len(frames))
            elif key in PHYSICS:
                t, v, c = one(frames, 1, lambda f: (_num(f, 'value', 1.0 if key in ('mix', 'mass', 'inertia', 'damping') else 0.0),))
                add(PHYSICS[key], index, t, v, c)
            else:
                raise ValueError('unknown physics timeline "%s"' % key)

    # attachments: deform and sequence (4.2: animation "attachments"; older: "deform")
    def attachment_timelines(skin_name, slots):
        skin = sk.skins[_index(ctx['skin_ix'], skin_name, 'skin')]
        for slot_name, atts in slots.items():
            slot = _index(ctx['slot_ix'], slot_name, 'slot')
            for att_name, tls in atts.items():
                att = skin['attachments'][slot][att_name]
                if isinstance(tls, list):
                    tls = {'deform': tls}
                for key, frames in tls.items():
                    if key == 'deform':
                        weighted = att.bones is not None
                        length = (len(att.vertices) // 3 * 2) if weighted else len(att.vertices)
                        times, values, curves = [], [], []
                        for i, f in enumerate(frames):
                            verts = f.get('vertices')
                            if not verts:
                                deform = np.zeros(length) if weighted else att.vertices.copy()
                            else:
                                deform = np.zeros(length)
                                start = int(f.get('offset', 0))
                                deform[start:start + len(verts)] = verts
                                if not weighted:
                                    deform += att.vertices
                            t = _num(f, 'time')
                            times.append(t)
                            values.append(deform)
                            if i == len(frames) - 1:
                                break
                            c = J.curve_numbers(f, 1)
                            if c is None:
                                curves.append(None)
                            elif c == 'stepped':
                                curves.append('stepped')
                            else:
                                curves.append((S.SkeletonData._deform_bezier(t, _num(frames[i + 1], 'time'), c[0], c[1], c[2], c[3]),))
                        add('deform', (slot, att), times, np.array(values), curves)
                    elif key == 'sequence':
                        times = [_num(f, 'time') for f in frames]
                        values = [(SEQUENCE_MODE.index(f.get('mode', 'hold')), int(f.get('index', 0)), _num(f, 'delay')) for f in frames]
                        add('sequence', slot, times, values, [None] * len(frames), attachment=att)
                    else:
                        raise ValueError('unknown attachment timeline "%s"' % key)

    for skin_name, slots in (am.get('attachments') or am.get('deform') or {}).items():
        attachment_timelines(skin_name, slots)

    # draw order
    frames = am.get('drawOrder') or am.get('draworder') or []
    if frames:
        count = len(sk.slots)
        times, values = [], []
        for f in frames:
            offsets = f.get('offsets') or []
            order = [-1] * count
            unchanged = [0] * (count - len(offsets))
            orig = ui = 0
            for o in offsets:
                s = _index(ctx['slot_ix'], o['slot'], 'slot')
                while orig != s:
                    unchanged[ui] = orig
                    ui += 1
                    orig += 1
                order[orig + int(o['offset'])] = orig
                orig += 1
            while orig < count:
                unchanged[ui] = orig
                ui += 1
                orig += 1
            for i in range(count - 1, -1, -1):
                if order[i] == -1:
                    ui -= 1
                    order[i] = unchanged[ui]
            times.append(_num(f, 'time'))
            values.append(order if offsets else None)
        add('draworder', None, times, values, [None] * len(frames))

    # events
    frames = am.get('events') or []
    if frames:
        times, values = [], []
        for f in frames:
            e = sk.events[_index(ctx['ev_ix'], f['name'], 'event')]
            s = f.get('string')
            values.append((e.name, int(_num(f, 'int', e.int)), _num(f, 'float', e.float), e.string if s is None else s, e.audio))
            times.append(_num(f, 'time'))
        add('event', None, times, values, [None] * len(frames))

    return S.Animation42(name, timelines, duration)
