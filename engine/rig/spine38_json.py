"""Reader for Spine 3.8 JSON skeletons (.json). Pure python + numpy.

Fills exactly the structures the 3.8 binary reader in spine.py fills (spine._SkeletonData38), so posing and drawing need no changes:
tools/_work/spine_json_test.py compares a JSON export and the .skel export of the same project, data and posed. The layout follows the
official 3.8 SkeletonJson: one curve per key ("curve": "stepped", or "curve" + "c2"/"c3"/"c4" for a bezier), bone "transform" for the inherit
mode, constraints with the older *Mix names, a skins list, and the deform timelines under the animation's "deform"."""
import json

import numpy as np

from . import spine as S

INHERIT = ('normal', 'onlyTranslation', 'noRotationOrReflection', 'noScale', 'noScaleOrReflection')
BLEND = ('normal', 'additive', 'multiply', 'screen')
POSITION_MODE = ('fixed', 'percent')
SPACING_MODE = ('length', 'fixed', 'percent')
ROTATE_MODE = ('tangent', 'chain', 'chainScale')


def _hex(value, default='ffffffff'):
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


def _curve(frame):
    """None (linear), 'stepped' or (cx1, cy1, cx2, cy2)."""
    c = frame.get('curve')
    if c is None:
        return None
    if c == 'stepped':
        return 'stepped'
    if isinstance(c, (list, tuple)):
        c = list(map(float, c)) + [0.0, 0.0, 1.0, 1.0][len(c):]
        return tuple(c[:4])
    return (float(c), _num(frame, 'c2', 0.0), _num(frame, 'c3', 1.0), _num(frame, 'c4', 1.0))


def SkeletonData(path):
    with open(path, 'rb') as f:
        return from_document(json.loads(f.read().decode('utf-8-sig')))


def _vertices(m, count):
    """(bones, vertices) for `count` vertices: unweighted -> (None, floats); weighted -> the layout the binary reader makes."""
    verts = [float(v) for v in m.get('vertices', [])]
    if len(verts) == count * 2:
        return None, np.array(verts, dtype=np.float64)
    bones, weights, i = [], [], 0
    while i < len(verts):
        k = int(verts[i])
        i += 1
        bones.append(k)
        for _ in range(k):
            bones.append(int(verts[i]))
            weights += (verts[i + 1], verts[i + 2], verts[i + 3])
            i += 4
    return bones, np.array(weights, dtype=np.float64)


def from_document(doc):
    sk = object.__new__(S._SkeletonData38)
    head = doc.get('skeleton') or {}
    sk.hash, sk.version = head.get('hash', ''), head.get('spine', '3.8')
    if not str(sk.version).startswith('3.'):
        raise ValueError('spine json %s is not a Spine 3 skeleton (3.8 is supported)' % sk.version)
    sk.x, sk.y, sk.width, sk.height = (_num(head, k) for k in ('x', 'y', 'width', 'height'))

    sk.bones, bone_ix = [], {}
    for i, m in enumerate(doc.get('bones', [])):
        b = S.BoneData(i, m['name'], sk.bones[bone_ix[m['parent']]] if m.get('parent') is not None else None)
        b.rotation, b.x, b.y = _num(m, 'rotation'), _num(m, 'x'), _num(m, 'y')
        b.scale_x, b.scale_y = _num(m, 'scaleX', 1.0), _num(m, 'scaleY', 1.0)
        b.shear_x, b.shear_y, b.length = _num(m, 'shearX'), _num(m, 'shearY'), _num(m, 'length')
        if 'transform' in m or not ('inheritRotation' in m or 'inheritScale' in m):
            b.mode = INHERIT.index(m.get('transform', 'normal'))
        else:                                                         # 3.7 and older: two switches instead of one mode
            b.mode = {(True, True): 0, (False, False): 1, (False, True): 2, (True, False): 3}[(bool(m.get('inheritRotation', True)), bool(m.get('inheritScale', True)))]
        b.skin_required = bool(m.get('skin', False))
        sk.bones.append(b)
        bone_ix[m['name']] = i
    sk.slots, slot_ix = [], {}
    for i, m in enumerate(doc.get('slots', [])):
        s = S.SlotData(i, m['name'], sk.bones[_index(bone_ix, m['bone'], 'bone')])
        s.color = _hex(m.get('color'))
        s.dark = _hex(m['dark'], 'ffffff') if m.get('dark') else None
        s.attachment = m.get('attachment')
        s.blend = BLEND.index(m.get('blend', 'normal'))
        sk.slots.append(s)
        slot_ix[m['name']] = i

    def bones_of(m):
        return [sk.bones[_index(bone_ix, n, 'bone')] for n in m.get('bones', [])]

    sk.ik, ik_ix = [], {}
    for m in doc.get('ik', []):
        c = type('IkData', (), {})()
        c.name, c.order, c.skin_required = m['name'], int(m.get('order', 0)), bool(m.get('skin', False))
        c.bones, c.target = bones_of(m), sk.bones[_index(bone_ix, m['target'], 'bone')]
        c.mix, c.softness = _num(m, 'mix', 1.0), _num(m, 'softness', 0.0)
        c.bend = 1 if m.get('bendPositive', True) else -1
        c.compress, c.stretch, c.uniform = bool(m.get('compress', False)), bool(m.get('stretch', False)), bool(m.get('uniform', False))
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
        c.rotate_mix, c.translate_mix = _num(m, 'rotateMix', 1.0), _num(m, 'translateMix', 1.0)
        c.scale_mix, c.shear_mix = _num(m, 'scaleMix', 1.0), _num(m, 'shearMix', 1.0)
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
        c.rotate_mix, c.translate_mix = _num(m, 'rotateMix', 1.0), _num(m, 'translateMix', 1.0)
        path_ix[c.name] = len(sk.path)
        sk.path.append(c)

    # skins (the default one first, as the binary reader lists it)
    sk._linked = []
    sk.skins = []
    skin_docs = doc.get('skins', [])
    if isinstance(skin_docs, dict):                                  # (3.5 and older exports: a map of name -> attachments)
        skin_docs = [{'name': k, 'attachments': v} for k, v in skin_docs.items()]
    for m in [x for x in skin_docs if x.get('name', 'default') == 'default'] + [x for x in skin_docs if x.get('name', 'default') != 'default']:
        skin = {'name': m.get('name', 'default'), 'bones': [sk.bones[_index(bone_ix, n, 'bone')] for n in m.get('bones', [])],
                'constraints': [], 'attachments': {}}
        skin['constraints'] += [sk.ik[_index(ik_ix, n, 'ik constraint')] for n in m.get('ik', [])]
        skin['constraints'] += [sk.transform[_index(tf_ix, n, 'transform constraint')] for n in m.get('transform', [])]
        skin['constraints'] += [sk.path[_index(path_ix, n, 'path constraint')] for n in m.get('path', [])]
        sk.skins.append(skin)
        for slot_name, entries in (m.get('attachments') or {}).items():
            slot = _index(slot_ix, slot_name, 'slot')
            into = skin['attachments'].setdefault(slot, {})
            for key, am in entries.items():
                into[key] = _attachment(sk, am, slot, key)
    for att, skin_name, parent_name in sk._linked:
        skin = next(s for s in sk.skins if s['name'] == (skin_name or 'default'))
        parent = skin['attachments'][att.slot_index][parent_name]
        att.parent = parent
        att.bones, att.vertices = parent.bones, parent.vertices
        att.uvs, att.triangles, att.hull = parent.uvs, parent.triangles, parent.hull
        att.deform_parent = parent if att.inherit_deform else att

    sk.events, ev_ix = [], {}
    for name, m in (doc.get('events') or {}).items():
        e = type('EventData', (), {})()
        e.name, e.int, e.float, e.string = name, int(_num(m, 'int')), _num(m, 'float'), m.get('string')
        e.audio = m.get('audio') or None
        if e.audio is not None:
            e.volume, e.balance = _num(m, 'volume', 1.0), _num(m, 'balance')
        ev_ix[name] = len(sk.events)
        sk.events.append(e)

    ctx = dict(bone_ix=bone_ix, slot_ix=slot_ix, ik_ix=ik_ix, tf_ix=tf_ix, ev_ix=ev_ix)
    sk.animations = {}
    for name, am in (doc.get('animations') or {}).items():
        sk.animations[name] = _animation(sk, name, am, ctx)
    return sk


def _attachment(sk, m, slot, key):
    kind = m.get('type', 'region')
    name = m.get('name', key)
    if kind == 'region':
        a = S.Attachment('region', name)
        a.path = m.get('path', name)
        a.rotation, a.x, a.y = _num(m, 'rotation'), _num(m, 'x'), _num(m, 'y')
        a.scale_x, a.scale_y = _num(m, 'scaleX', 1.0), _num(m, 'scaleY', 1.0)
        a.width, a.height = _num(m, 'width', 32.0), _num(m, 'height', 32.0)
        a.color = _hex(m.get('color'))
    elif kind == 'boundingbox':
        a = S.Attachment('bbox', name)
        a.bones, a.vertices = _vertices(m, int(m.get('vertexCount', 0)))
    elif kind == 'mesh':
        a = S.Attachment('mesh', name)
        a.path = m.get('path', name)
        a.color = _hex(m.get('color'))
        uvs = [float(v) for v in m.get('uvs', [])]
        a.uvs = np.array(uvs, dtype=np.float64)
        a.triangles = np.array(m.get('triangles', []), dtype=np.int32)
        a.bones, a.vertices = _vertices(m, len(uvs) // 2)
        a.hull = int(m.get('hull', 0))
        a.deform_parent = a
    elif kind == 'linkedmesh':
        a = S.Attachment('mesh', name)
        a.path = m.get('path', name)
        a.color = _hex(m.get('color'))
        a.inherit_deform = bool(m.get('deform', True))
        a.slot_index = slot
        sk._linked.append((a, m.get('skin'), m['parent']))
    elif kind == 'path':
        a = S.Attachment('path', name)
        a.closed, a.constant_speed = bool(m.get('closed', False)), bool(m.get('constantSpeed', True))
        a.bones, a.vertices = _vertices(m, int(m.get('vertexCount', 0)))
        a.lengths = [float(v) for v in m.get('lengths', [])]
    elif kind == 'point':
        a = S.Attachment('point', name)
        a.rotation, a.x, a.y = _num(m, 'rotation'), _num(m, 'x'), _num(m, 'y')
    elif kind == 'clipping':
        a = S.Attachment('clipping', name)
        ends = {s.name: s.index for s in sk.slots}
        a.end_slot = _index(ends, m['end'], 'slot') if m.get('end') else len(sk.slots) - 1
        a.bones, a.vertices = _vertices(m, int(m.get('vertexCount', 0)))
    else:
        raise ValueError('unknown attachment type %s' % kind)
    a.slot_index = slot
    return a


def _animation(sk, name, am, ctx):
    timelines = []
    duration = 0.0

    def add(kind, target, frames, values):
        nonlocal duration
        times = [_num(f, 'time') for f in frames]
        curves = [None] * len(frames)
        for i in range(len(frames) - 1):
            curves[i] = _curve(frames[i])
        timelines.append((kind, target, times, values, curves))
        if times:
            duration = max(duration, times[-1])

    for slot_name, tls in (am.get('slots') or {}).items():
        slot = _index(ctx['slot_ix'], slot_name, 'slot')
        for key, frames in tls.items():
            if key == 'attachment':
                add('attachment', slot, frames, [f.get('name') for f in frames])
            elif key == 'color':
                add('color', slot, frames, [_hex(f.get('color')) for f in frames])
            elif key in ('twoColor', 'twocolor'):
                add('twocolor', slot, frames, [_hex(f.get('light')) + _hex(f.get('dark'), 'ffffff') for f in frames])
            else:
                raise ValueError('unknown slot timeline "%s"' % key)
    for bone_name, tls in (am.get('bones') or {}).items():
        bone = _index(ctx['bone_ix'], bone_name, 'bone')
        for key, frames in tls.items():
            if key == 'rotate':
                add('rotate', bone, frames, [_num(f, 'angle', _num(f, 'value', 0.0)) for f in frames])
            elif key in ('translate', 'scale', 'shear'):
                base = 1.0 if key == 'scale' else 0.0
                add(key, bone, frames, [(_num(f, 'x', base), _num(f, 'y', base)) for f in frames])
            else:
                raise ValueError('unknown bone timeline "%s"' % key)
    for cname, frames in (am.get('ik') or {}).items():
        add('ik', _index(ctx['ik_ix'], cname, 'ik constraint'), frames,
            [(_num(f, 'mix', 1.0), _num(f, 'softness', 0.0), 1 if f.get('bendPositive', True) else -1, bool(f.get('compress', False)),
              bool(f.get('stretch', False))) for f in frames])
    for cname, frames in (am.get('transform') or {}).items():
        add('transform', _index(ctx['tf_ix'], cname, 'transform constraint'), frames,
            [(_num(f, 'rotateMix', 1.0), _num(f, 'translateMix', 1.0), _num(f, 'scaleMix', 1.0), _num(f, 'shearMix', 1.0)) for f in frames])
    for cname, tls in (am.get('path') or {}).items():             # (path constraints are parsed, not applied: only their length counts)
        for frames in tls.values():
            if frames:
                duration = max(duration, _num(frames[-1], 'time'))
    for skin_name, slots in (am.get('deform') or {}).items():
        skin = next(s for s in sk.skins if s['name'] == skin_name)
        for slot_name, atts in slots.items():
            slot = _index(ctx['slot_ix'], slot_name, 'slot')
            for att_name, frames in atts.items():
                att = skin['attachments'][slot][att_name]
                weighted = att.bones is not None
                length = len(att.vertices) // 3 * 2 if weighted else len(att.vertices)
                values = []
                for f in frames:
                    verts = f.get('vertices')
                    if not verts:
                        deform = np.zeros(length) if weighted else att.vertices.copy()
                    else:
                        deform = np.zeros(length)
                        start = int(f.get('offset', 0))
                        deform[start:start + len(verts)] = verts
                        if not weighted:
                            deform += att.vertices
                    values.append(deform)
                add('deform', (slot, att), frames, np.array(values))
    frames = am.get('drawOrder') or am.get('draworder') or []
    if frames:
        count = len(sk.slots)
        values = []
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
            values.append(order if offsets else None)
        times = [_num(f, 'time') for f in frames]
        timelines.append(('draworder', None, times, values, [None] * len(frames)))
        duration = max(duration, times[-1])
    frames = am.get('events') or []
    if frames:
        values = []
        for f in frames:
            e = sk.events[_index(ctx['ev_ix'], f['name'], 'event')]
            s = f.get('string')
            values.append((e.name, int(_num(f, 'int', e.int)), _num(f, 'float', e.float), e.string if s is None else s, e.audio))
        times = [_num(f, 'time') for f in frames]
        timelines.append(('event', None, times, values, [None] * len(frames)))
        duration = max(duration, times[-1])
    return S.Animation(name, timelines, duration)
