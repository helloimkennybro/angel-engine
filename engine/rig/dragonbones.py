"""DragonBones 5.x (.json skeleton + _tex.json atlas) -> the Spine skeleton the engine already runs.

The skeleton is converted into a Spine 3.x JSON document in memory and read by rig/spine38_json.py, so posing, drawing, the Studio and the
behaviour code need nothing new: a DragonBones character IS a Spine-family character (rig.format "dragonbones": "skeleton" the *_ske.json,
"atlas" the *_tex.json; the texture page is the file the atlas names).

What carries over: bones (with inherit flags), slots (colour, blend, the shown display), image displays, meshes (plain and weighted),
IK constraints, bone animation (translate / rotate / skew / scale with stepped, linear and bezier curves), slot animation (display
switches, colour), mesh deform (ffd, plain and weighted) and z-order animation.
What does not: transform-skew on images (a region has no shear), IK animation, events, sub-armatures and animation blending actions;
a numeric tweenEasing other than 0 becomes an approximate ease curve.

DragonBones is y-down with clockwise-positive angles; Spine is y-up with counter-clockwise ones. Every local transform is conjugated by the
flip F = diag(1, -1): translation (x, y) -> (x, -y), rotation (skY) -> -skY and the y-axis skew (skX - skY) -> (skY - skX) as Spine's shearY."""
import json
import os

from . import spine as S
from . import spine38_json


def _num(m, key, default=0.0):
    v = m.get(key) if m else None
    return float(default if v is None else v)


def _hex(r, g, b, a):
    return ''.join('%02x' % max(0, min(255, int(round(c * 255)))) for c in (r, g, b, a))


def _load(path):
    with open(path, 'rb') as f:
        return json.loads(f.read().decode('utf-8-sig'))


# ------------------------------------------------------------------ atlas

def atlas_text(tex):
    """A Spine atlas file (3.x layout) for a DragonBones _tex.json."""
    lines = [tex['imagePath'], 'size: %d,%d' % (int(tex['width']), int(tex['height'])), 'format: RGBA8888', 'filter: Linear,Linear', 'repeat: none']
    for t in tex['SubTexture']:
        w, h = int(t['width']), int(t['height'])
        rotated = bool(t.get('rotated', False))
        fw, fh = int(t.get('frameWidth', w if not rotated else h)), int(t.get('frameHeight', h if not rotated else w))
        fx, fy = int(t.get('frameX', 0)), int(t.get('frameY', 0))
        pw, ph = (h, w) if rotated else (w, h)                      # the size the part has once un-rotated
        # DragonBones: the part sits at (-frameX, -frameY) inside its original frame (y down); Spine: offset from the lower left
        off_x = -fx
        off_y = fh - ph - (-fy)
        lines += [t['name'], '  rotate: %s' % ('true' if rotated else 'false'), '  xy: %d, %d' % (int(t['x']), int(t['y'])),
                  '  size: %d, %d' % (w, h), '  orig: %d, %d' % (fw, fh), '  offset: %d, %d' % (off_x, off_y), '  index: -1']
    return '\n'.join(lines) + '\n'


def load_atlas(path):
    """spine.load_atlas for a DragonBones _tex.json: ([page file], {name: Region})."""
    return S.parse_atlas(atlas_text(_load(path)).split('\n'))


# ------------------------------------------------------------------ math (2x2 matrices as (a, b, c, d): x' = a x + c y, y' = b x + d y)

def _flip(m):
    """The matrix in the y-up world: F M F."""
    a, b, c, d = m
    return (a, -b, -c, d)


def _inv(m):
    a, b, c, d = m
    det = a * d - b * c
    if abs(det) < 1e-12:
        return (1.0, 0.0, 0.0, 1.0)
    return (d / det, -b / det, -c / det, a / det)


def _apply(m, x, y):
    return m[0] * x + m[2] * y, m[1] * x + m[3] * y


# ------------------------------------------------------------------ curves

def _ease(e):
    """A bezier (c1x, c1y, c2x, c2y) approximating DragonBones' numeric tweenEasing."""
    if e is None or e == 0:
        return None
    a = min(abs(e), 1.0)
    if e > 1:                                                    # ease in and out
        return [0.5 - 0.3 * a, 0.0, 0.5 + 0.3 * a, 1.0]
    if e > 0:                                                    # ease out: fast start
        return [0.33, 0.33 + 0.34 * a, 0.66, 1.0]
    return [0.33, 0.0, 0.66, 0.66 - 0.33 * a]                    # ease in: slow start


def _frame_curve(f):
    """Spine's "curve" for the key at a DragonBones frame: 'stepped', a 4-list, or None (linear)."""
    if f.get('curve'):
        c = f['curve']
        return [float(v) for v in c[:4]]
    if 'tweenEasing' in f and f['tweenEasing'] is not None:
        return _ease(f['tweenEasing'])
    return 'stepped'


class _Convert:
    def __init__(self, ske, tex, armature=None):
        self.ske = ske
        arms = ske['armature']
        self.arm = next((a for a in arms if a.get('name') == armature), arms[0]) if armature else arms[0]
        self.fps = float(self.arm.get('frameRate') or ske.get('frameRate') or 24)
        self.regions = {}
        if tex:
            _, self.regions = S.parse_atlas(atlas_text(tex).split('\n'))
        self.bones = self.arm.get('bone', [])
        self.bone_ix = {b['name']: i for i, b in enumerate(self.bones)}
        self.slots = self.arm.get('slot', [])
        self.slot_ix = {s['name']: i for i, s in enumerate(self.slots)}
        self.displays = {}                                       # slot name -> [display name or None]
        self.mesh = {}                                           # (slot, display name) -> info for deform
        self.skipped = set()

    # -- setup pose
    def doc(self):
        d = {'skeleton': {'spine': '3.8.99', 'hash': 'dragonbones', 'width': float((self.arm.get('aabb') or {}).get('width', 0)),
                          'height': float((self.arm.get('aabb') or {}).get('height', 0)),
                          'x': float((self.arm.get('aabb') or {}).get('x', 0)), 'y': -float((self.arm.get('aabb') or {}).get('y', 0))
                          - float((self.arm.get('aabb') or {}).get('height', 0))},
             'bones': [self._bone(b) for b in self.bones], 'slots': [], 'ik': [], 'skins': [], 'animations': {}}
        skins = self._skins()
        for s in self.slots:
            d['slots'].append(self._slot(s))
        d['ik'] = [self._ik(c) for c in self.arm.get('ik', [])]
        d['skins'] = skins
        for a in self.arm.get('animation', []):
            d['animations'][a['name']] = self._animation(a)
        return d

    def _bone(self, b):
        t = b.get('transform') or {}
        sk_x, sk_y = _num(t, 'skX'), _num(t, 'skY')
        out = {'name': b['name'], 'length': _num(b, 'length'), 'x': _num(t, 'x'), 'y': -_num(t, 'y'), 'rotation': -sk_y,
               'shearY': sk_y - sk_x, 'scaleX': _num(t, 'scX', 1.0), 'scaleY': _num(t, 'scY', 1.0)}
        if b.get('parent'):
            out['parent'] = b['parent']
        rot, scale = b.get('inheritRotation', True), b.get('inheritScale', True)
        out['transform'] = ('normal' if rot and scale else 'noScale' if rot else 'noRotationOrReflection' if scale else 'onlyTranslation')
        return out

    def _slot(self, s):
        d = {'name': s['name'], 'bone': s['parent']}
        c = s.get('color')
        if c:
            d['color'] = _hex(_num(c, 'rM', 100) / 100.0, _num(c, 'gM', 100) / 100.0, _num(c, 'bM', 100) / 100.0, _num(c, 'aM', 100) / 100.0)
        blend = s.get('blendMode')
        d['blend'] = {'add': 'additive', 'multiply': 'multiply', 'screen': 'screen'}.get(blend, 'normal')
        shown = int(s.get('displayIndex', 0))
        names = self.displays.get(s['name'], [])
        if 0 <= shown < len(names) and names[shown]:
            d['attachment'] = names[shown]
        return d

    def _ik(self, c):
        bone = c['bone']
        chain = int(c.get('chain', 0))
        names = [bone]
        if chain >= 1:
            parent = self.bones[self.bone_ix[bone]].get('parent')
            if parent:
                names = [parent, bone]
        return {'name': c['name'], 'bones': names, 'target': c['target'], 'mix': _num(c, 'weight', 1.0),
                'bendPositive': not bool(c.get('bendPositive', True))}      # the y flip turns the bend over

    # -- skin
    def _region_size(self, name):
        r = self.regions.get(name)
        if r is None:
            return 32.0, 32.0
        return float(r.orig_w or r.w), float(r.orig_h or r.h)

    def _skins(self):
        out = []
        for skin in self.arm.get('skin', []) or [{'name': '', 'slot': []}]:
            attachments = {}
            for sl in skin.get('slot', []):
                slot = sl['name']
                names = []
                entries = {}
                for disp in sl.get('display', []):
                    if not disp:
                        names.append(None)
                        continue
                    kind = disp.get('type') or 'image'
                    name = disp['name']
                    while name in entries:
                        name += '_'
                    if kind == 'image':
                        entries[name] = self._image(disp)
                    elif kind == 'mesh':
                        entries[name] = self._mesh(slot, name, disp)
                    else:
                        self.skipped.add(kind)
                        names.append(None)
                        continue
                    names.append(name)
                if skin.get('name', '') in ('', 'default') or slot not in self.displays:
                    self.displays[slot] = names
                attachments[slot] = entries
            out.append({'name': 'default' if skin.get('name', '') in ('', 'default') else skin['name'], 'attachments': attachments})
        return out

    def _image(self, disp):
        t = disp.get('transform') or {}
        w, h = self._region_size(disp['name'])
        if abs(_num(t, 'skX') - _num(t, 'skY')) > 0.5:
            self.skipped.add('image skew')
        return {'name': disp['name'], 'x': _num(t, 'x'), 'y': -_num(t, 'y'), 'rotation': -_num(t, 'skY'),
                'scaleX': _num(t, 'scX', 1.0), 'scaleY': _num(t, 'scY', 1.0), 'width': w, 'height': h}

    def _mesh(self, slot, name, disp):
        verts = [float(v) for v in disp.get('vertices', [])]
        uvs = [float(v) for v in disp.get('uvs', [])]
        n = len(verts) // 2
        out = {'type': 'mesh', 'name': disp['name'], 'uvs': uvs, 'triangles': [int(v) for v in disp.get('triangles', [])], 'hull': n}
        weights = disp.get('weights')
        if not weights:
            out['vertices'] = [verts[i] if i % 2 == 0 else -verts[i] for i in range(len(verts))]
            self.mesh[(slot, name)] = {'weighted': False}
            return out
        sp = disp.get('slotPose') or [1, 0, 0, 1, 0, 0]
        slot_m = (sp[0], sp[1], sp[2], sp[3])
        poses = {}
        bp = disp.get('bonePose') or []
        for i in range(0, len(bp), 7):
            poses[int(bp[i])] = ((bp[i + 1], bp[i + 2], bp[i + 3], bp[i + 4]), (bp[i + 5], bp[i + 6]))
        flat, infl, i = [], [], 0
        for v in range(n):
            k = int(weights[i])
            i += 1
            x, y = verts[2 * v], verts[2 * v + 1]
            wx, wy = _apply(slot_m, x, y)
            wx, wy = wx + sp[4], -(wy + sp[5])                   # the bind position in the y-up world
            flat.append(k)
            mine = []
            for _ in range(k):
                bone, weight = int(weights[i]), float(weights[i + 1])
                i += 2
                m, t = poses[bone]
                inv = _inv(_flip(m))
                lx, ly = _apply(inv, wx - t[0], wy - (-t[1]))
                flat += [bone, lx, ly, weight]
                mine.append(inv)
            infl.append(mine)
        out['vertices'] = flat
        self.mesh[(slot, name)] = {'weighted': True, 'slot': _flip(slot_m), 'infl': infl}
        return out

    # -- animation
    def _times(self, frames):
        """[(start time in s, frame)], and the total duration in s."""
        t, out = 0, []
        for f in frames:
            out.append((t / self.fps, f))
            t += int(f.get('duration', 0))
        return out, t / self.fps

    def _keys(self, frames, make, default_end=True):
        """Spine keys for DragonBones frames: make(frame) -> the key's value fields. Adds the closing key of a looping last frame."""
        timed, total = self._times(frames)
        keys = []
        for t, f in timed:
            k = {'time': round(t, 6)}
            k.update(make(f))
            c = _frame_curve(f)
            if c == 'stepped':
                k['curve'] = 'stepped'
            elif c:
                k['curve'] = c
            keys.append(k)
        if default_end and timed and int(timed[-1][1].get('duration', 0)) > 0 and abs(timed[-1][0] - total) > 1e-9:
            first = dict(keys[0])
            first['time'] = round(total, 6)
            first.pop('curve', None)
            keys.append(first)
        elif keys and keys[-1].get('curve'):
            keys[-1].pop('curve', None)
        return keys

    def _animation(self, a):
        out = {}
        bones = {}
        for b in a.get('bone', []):
            if b['name'] not in self.bone_ix:
                continue
            tl = {}
            if b.get('translateFrame'):
                tl['translate'] = self._keys(b['translateFrame'], lambda f: {'x': _num(f, 'x'), 'y': -_num(f, 'y')})
            if b.get('rotateFrame'):
                tl['rotate'] = self._keys(b['rotateFrame'], lambda f: {'angle': -_num(f, 'rotate')})
                if any('skew' in f for f in b['rotateFrame']):
                    tl['shear'] = self._keys(b['rotateFrame'], lambda f: {'x': 0.0, 'y': -_num(f, 'skew')})
            if b.get('scaleFrame'):
                tl['scale'] = self._keys(b['scaleFrame'], lambda f: {'x': _num(f, 'x', 1.0), 'y': _num(f, 'y', 1.0)})
            if tl:
                bones[b['name']] = tl
        if bones:
            out['bones'] = bones
        slots = {}
        for s in a.get('slot', []):
            tl = {}
            names = self.displays.get(s['name'], [])
            if s.get('displayFrame'):
                def shown(f, names=names):
                    i = int(f.get('value', 0))
                    return {'name': names[i] if 0 <= i < len(names) else None}
                tl['attachment'] = [dict(k, **{'curve': None}) for k in self._keys(s['displayFrame'], shown, False)]
                for k in tl['attachment']:
                    k.pop('curve', None)
            if s.get('colorFrame'):
                def col(f):
                    v = f.get('value') or {}
                    return {'color': _hex(_num(v, 'rM', 100) / 100.0, _num(v, 'gM', 100) / 100.0, _num(v, 'bM', 100) / 100.0, _num(v, 'aM', 100) / 100.0)}
                tl['color'] = self._keys(s['colorFrame'], col)
            if tl and s['name'] in self.slot_ix:
                slots[s['name']] = tl
        if slots:
            out['slots'] = slots
        deform = {}
        for f in a.get('ffd', []):
            key = (f.get('slot'), f.get('name'))
            info = self.mesh.get(key)
            if info is None:
                continue
            keys = self._keys(f.get('frame', []), lambda fr: self._ffd_values(info, fr))
            skin = f.get('skin') or 'default'
            deform.setdefault(skin if skin != '' else 'default', {}).setdefault(f['slot'], {})[f['name']] = keys
        if deform:
            out['deform'] = deform
        z = (a.get('zOrder') or {}).get('frame')
        if z:
            timed, _ = self._times(z)
            order = []
            for t, f in timed:
                zo = f.get('zOrder') or []
                offsets = [{'slot': self.slots[int(zo[i])]['name'], 'offset': int(zo[i + 1])} for i in range(0, len(zo) - 1, 2)]
                order.append({'time': round(t, 6), 'offsets': offsets})
            out['drawOrder'] = order
        return out

    def _ffd_values(self, info, fr):
        verts = [float(v) for v in fr.get('vertices', [])]
        if not verts:
            return {}
        start = int(fr.get('offset', 0))
        if not info['weighted']:
            return {'offset': start, 'vertices': [v if (start + i) % 2 == 0 else -v for i, v in enumerate(verts)]}
        n = len(info['infl'])
        delta = [0.0] * (2 * n)
        for i, v in enumerate(verts):
            if start + i < len(delta):
                delta[start + i] = v
        flat = []
        for v in range(n):
            wx, wy = _apply(info['slot'], delta[2 * v], -delta[2 * v + 1])         # the offset in the y-up world, at the bind pose
            for inv in info['infl'][v]:
                flat += list(_apply(inv, wx, wy))                                    # the same world offset, in each bone's space
        return {'offset': 0, 'vertices': flat}


def is_dragonbones(path):
    try:
        d = _load(path)
    except (ValueError, OSError):
        return False
    return isinstance(d, dict) and isinstance(d.get('armature'), list) and 'frameRate' in d


def tex_for(path):
    """The _tex.json beside a _ske.json (name_ske.json -> name_tex.json), or None."""
    base = path[:-len('_ske.json')] if path.endswith('_ske.json') else None
    for cand in ([base + '_tex.json'] if base else []) + [os.path.join(os.path.dirname(path), f) for f in sorted(os.listdir(os.path.dirname(path) or '.'))
                                                          if f.endswith('_tex.json')]:
        if os.path.exists(cand):
            return cand
    return None


def convert(path, tex_path=None, armature=None):
    """(Spine JSON document, set of what could not be converted)."""
    ske = _load(path)
    tex_path = tex_path or tex_for(path)
    tex = _load(tex_path) if tex_path else None
    c = _Convert(ske, tex, armature)
    return c.doc(), c.skipped


def SkeletonData(path, tex_path=None, armature=None):
    doc, _ = convert(path, tex_path, armature)
    return spine38_json.from_document(doc)
