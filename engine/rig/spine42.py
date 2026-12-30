"""
Spine 4.2 runtime in plain Python + numpy.

A faithful port of the official spine-csharp 4.2 runtime for what this model
uses: binary skeletons, atlases (through spine.load_atlas), bones with all
inherit modes, IK / transform / path / physics constraints, sequences, deform,
draw order and events, plus the 4.x timelines with their per-value bezier
curves.  It exposes the same Python structures as the 3.8 runtime in spine.py
(BoneData, SlotData, Attachment, skins, Animation/Timeline), and the animation
crossfading is the app's own (spine.AnimationState's algorithm), not Spine's
AnimationState, so both rigs play the same way in the app.
"""

import math
import struct

import re
import numpy as np

from .spine import DEG, cos_d, sin_d, wrap180, Reader as _Reader38, _Skeleton38, \
    Animation as _Animation38, _AnimationState38, Track, Timeline as _Timeline38

PI = math.pi
PI2 = math.pi * 2
RAD = 180.0 / math.pi


class Reader(_Reader38):
    def long(self):
        v = struct.unpack_from('>q', self.d, self.p)[0]
        self.p += 8
        return v


# --------------------------------------------------------------------------- data

class BoneData:
    def __init__(self, index, name, parent):
        self.index, self.name, self.parent = index, name, parent


class SlotData:
    def __init__(self, index, name, bone):
        self.index, self.name, self.bone = index, name, bone


class Sequence:
    def __init__(self, count, start, digits, setup_index):
        self.count, self.start, self.digits, self.setup_index = count, start, digits, setup_index

    def path(self, base, index):
        s = str(self.start + index)
        return base + '0' * max(0, self.digits - len(s)) + s


class Attachment:
    """Region, mesh, linked mesh, clipping, bounding box, path or point."""
    def __init__(self, kind, name):
        self.kind, self.name = kind, name
        self.bones = None                # weighted: [count, b, b, ..., count, ...] spine layout
        self.vertices = None
        self.sequence = None


class SkeletonData:
    """Everything in a Spine 4.2 .skel file."""

    is42 = True

    def __init__(self, path):
        r = Reader(open(path, 'rb').read())
        self.hash = r.long()
        self.version = r.string()
        # 4.0 and 4.1 are read by this same code, with the layouts that 4.2 changed switched back (Esoteric's SkeletonBinary.java of each version):
        # 4.1: constraints and attachments are plain fields not flag bytes, no physics, skin and event names are string-table refs;
        # 4.0: also no attachment sequences and the deform timelines have no type byte.
        self.ver = tuple(int(x) for x in re.findall(r'\d+', self.version or '4.2')[:2])
        new = self.ver >= (4, 2)
        self.x, self.y, self.width, self.height = r.float(), r.float(), r.float(), r.float()
        self.reference_scale = r.float() if new else 100.0
        nonessential = r.bool()
        if nonessential:
            self.fps = r.float()
            r.string()                       # images path
            r.string()                       # audio path
        r.strings = [r.string() for _ in range(r.varint())]

        self.bones = []
        for i in range(r.varint()):
            name = r.string()
            parent = self.bones[r.varint()] if i else None
            b = BoneData(i, name, parent)
            b.rotation, b.x, b.y, b.scale_x, b.scale_y, b.shear_x, b.shear_y, b.length = (r.float() for _ in range(8))
            b.mode = r.varint()              # Inherit: normal, onlyTranslation, noRotationOrReflection, noScale, noScaleOrReflection
            b.skin_required = r.bool()
            if nonessential:
                r.int32()                    # color
                if new:
                    r.string()               # icon
                    r.bool()                 # visible
            self.bones.append(b)

        self.slots = []
        for i in range(r.varint()):
            s = SlotData(i, r.string(), self.bones[r.varint()])
            s.color = r.color()
            dark = r.int32()
            s.dark = None if dark == -1 else (((dark >> 16) & 255) / 255.0, ((dark >> 8) & 255) / 255.0, (dark & 255) / 255.0)
            s.attachment = r.ref()
            s.blend = r.varint()
            if nonessential and new:
                r.bool()                     # visible
            self.slots.append(s)

        self.ik = []
        for _ in range(r.varint()):
            c = type('IkData', (), {})()
            c.name, c.order = r.string(), r.varint()
            if not new:
                c.skin_required = r.bool()
            c.bones = [self.bones[r.varint()] for _ in range(r.varint())]
            c.target = self.bones[r.varint()]
            if not new:
                c.mix, c.softness, c.bend = r.float(), r.float(), r.sbyte()
                c.compress, c.stretch, c.uniform = r.bool(), r.bool(), r.bool()
                self.ik.append(c)
                continue
            flags = r.byte()
            c.skin_required = bool(flags & 1)
            c.bend = 1 if flags & 2 else -1
            c.compress, c.stretch, c.uniform = bool(flags & 4), bool(flags & 8), bool(flags & 16)
            c.mix = (r.float() if flags & 64 else 1.0) if flags & 32 else 0.0
            c.softness = r.float() if flags & 128 else 0.0
            self.ik.append(c)

        self.transform = []
        for _ in range(r.varint()):
            c = type('TransformData', (), {})()
            c.name, c.order = r.string(), r.varint()
            if not new:
                c.skin_required = r.bool()
            c.bones = [self.bones[r.varint()] for _ in range(r.varint())]
            c.target = self.bones[r.varint()]
            if not new:
                c.local, c.relative = r.bool(), r.bool()
                (c.off_rot, c.off_x, c.off_y, c.off_sx, c.off_sy, c.off_shy) = (r.float() for _ in range(6))
                (c.mix_rotate, c.mix_x, c.mix_y, c.mix_scale_x, c.mix_scale_y, c.mix_shear_y) = (r.float() for _ in range(6))
                self.transform.append(c)
                continue
            flags = r.byte()
            c.skin_required = bool(flags & 1)
            c.local, c.relative = bool(flags & 2), bool(flags & 4)
            c.off_rot = r.float() if flags & 8 else 0.0
            c.off_x = r.float() if flags & 16 else 0.0
            c.off_y = r.float() if flags & 32 else 0.0
            c.off_sx = r.float() if flags & 64 else 0.0
            c.off_sy = r.float() if flags & 128 else 0.0
            flags = r.byte()
            c.off_shy = r.float() if flags & 1 else 0.0
            c.mix_rotate = r.float() if flags & 2 else 0.0
            c.mix_x = r.float() if flags & 4 else 0.0
            c.mix_y = r.float() if flags & 8 else 0.0
            c.mix_scale_x = r.float() if flags & 16 else 0.0
            c.mix_scale_y = r.float() if flags & 32 else 0.0
            c.mix_shear_y = r.float() if flags & 64 else 0.0
            self.transform.append(c)

        self.path = []
        for _ in range(r.varint()):
            c = type('PathData', (), {})()
            c.name, c.order = r.string(), r.varint()
            c.skin_required = r.bool()
            c.bones = [self.bones[r.varint()] for _ in range(r.varint())]
            c.target = self.slots[r.varint()]
            if not new:
                c.position_mode, c.spacing_mode, c.rotate_mode = r.varint(), r.varint(), r.varint()
                c.off_rot, c.position, c.spacing = r.float(), r.float(), r.float()
                c.mix_rotate, c.mix_x, c.mix_y = r.float(), r.float(), r.float()
                self.path.append(c)
                continue
            flags = r.byte()
            c.position_mode = flags & 1
            c.spacing_mode = (flags >> 1) & 3
            c.rotate_mode = (flags >> 3) & 3
            c.off_rot = r.float() if flags & 128 else 0.0
            c.position = r.float()
            c.spacing = r.float()
            c.position_mode = flags & 1
            c.spacing_mode = (flags >> 1) & 3
            c.rotate_mode = (flags >> 3) & 3
            c.mix_rotate, c.mix_x, c.mix_y = r.float(), r.float(), r.float()
            self.path.append(c)

        self.physics = []
        for _ in range(r.varint() if new else 0):
            c = type('PhysicsData', (), {})()
            c.name, c.order = r.string(), r.varint()
            c.bone = self.bones[r.varint()]
            flags = r.byte()
            c.skin_required = bool(flags & 1)
            c.x = r.float() if flags & 2 else 0.0
            c.y = r.float() if flags & 4 else 0.0
            c.rotate = r.float() if flags & 8 else 0.0
            c.scale_x = r.float() if flags & 16 else 0.0
            c.shear_x = r.float() if flags & 32 else 0.0
            c.limit = (r.float() if flags & 64 else 5000) * 1.0
            c.step = 1.0 / r.byte()
            c.inertia = r.float()
            c.strength = r.float()
            c.damping = r.float()
            c.mass_inverse = r.float() if flags & 128 else 1.0
            c.wind = r.float()
            c.gravity = r.float()
            flags = r.byte()
            c.inertia_global = bool(flags & 1)
            c.strength_global = bool(flags & 2)
            c.damping_global = bool(flags & 4)
            c.mass_global = bool(flags & 8)
            c.wind_global = bool(flags & 16)
            c.gravity_global = bool(flags & 32)
            c.mix_global = bool(flags & 64)
            c.mix = r.float() if flags & 128 else 1.0
            self.physics.append(c)

        self.skins = []
        default = self._read_skin(r, True, nonessential)
        if default is not None:
            self.skins.append(default)
            self.default_skin = default
        else:
            self.default_skin = None
        for _ in range(r.varint()):
            self.skins.append(self._read_skin(r, False, nonessential))

        for att, skin_index, slot_index, parent_name, inherit in self._linked:
            if isinstance(skin_index, int):
                skin = self.skins[skin_index]
            else:                                           # 4.0 and 4.1 name the skin (None is the default skin)
                skin = self.skins[0] if skin_index is None else next(x for x in self.skins if x['name'] == skin_index)
            parent = skin['attachments'][slot_index][parent_name]
            att.parent = parent
            att.bones, att.vertices = parent.bones, parent.vertices
            att.uvs, att.triangles, att.hull = parent.uvs, parent.triangles, parent.hull
            att.deform_parent = parent if inherit else att

        self.events = []
        for _ in range(r.varint()):
            e = type('EventData', (), {})()
            e.name = r.string() if new else r.ref()
            e.int, e.float, e.string = r.varint(False), r.float(), r.string()
            e.audio = r.string()
            if e.audio is not None:
                e.volume, e.balance = r.float(), r.float()
            self.events.append(e)

        self.animations = {}
        for _ in range(r.varint()):
            name = r.string()
            self.animations[name] = self._read_animation(r, name)
        assert r.p == len(r.d), 'trailing bytes: skeleton format mismatch (%d/%d)' % (r.p, len(r.d))

    # ---- skins / attachments

    def _read_skin(self, r, default, nonessential):
        skin = {'name': 'default', 'bones': [], 'constraints': [], 'attachments': {}}
        if default:
            count = r.varint()
            if count == 0:
                return None
        else:
            skin['name'] = r.string() if self.ver >= (4, 2) else r.ref()
            if nonessential and self.ver >= (4, 2):
                r.int32()                    # color
            skin['bones'] = [self.bones[r.varint()] for _ in range(r.varint())]
            skin['constraints'] += [self.ik[r.varint()] for _ in range(r.varint())]
            skin['constraints'] += [self.transform[r.varint()] for _ in range(r.varint())]
            skin['constraints'] += [self.path[r.varint()] for _ in range(r.varint())]
            if self.ver >= (4, 2):
                skin['constraints'] += [self.physics[r.varint()] for _ in range(r.varint())]
            count = r.varint()
        if not hasattr(self, '_linked'):
            self._linked = []
        for _ in range(count):
            slot = r.varint()
            entries = skin['attachments'].setdefault(slot, {})
            for _ in range(r.varint()):
                key = r.ref()
                att = self._read_attachment(r, slot, key, nonessential)
                if att is not None:
                    entries[key] = att
        return skin

    def _read_vertices(self, r, weighted, n=None):
        if n is None:
            n = r.varint()
        length = n * 2
        if not weighted:
            return None, r.floats(length), length
        bones, weights = [], []
        for _ in range(n):
            k = r.varint()
            bones.append(k)
            for _ in range(k):
                bones.append(r.varint())
                weights += (r.float(), r.float(), r.float())
        return bones, np.array(weights, dtype=np.float64), length

    def _read_sequence(self, r):
        return Sequence(r.varint(), r.varint(), r.varint(), r.varint())

    @staticmethod
    def _color(v):
        v &= 0xFFFFFFFF
        return ((v >> 24) / 255.0, ((v >> 16) & 255) / 255.0, ((v >> 8) & 255) / 255.0, (v & 255) / 255.0)

    def _read_attachment_old(self, r, slot, key, nonessential):
        """4.0 / 4.1 attachment layout: the name, a type byte, then plain fields (4.2 packs most of them into one flags byte)."""
        seq = self.ver >= (4, 1)
        name = r.ref() or key
        kind = r.byte()
        if kind == 0:                    # region
            a = Attachment('region', name)
            a.path = r.ref() or name
            a.rotation, a.x, a.y, a.scale_x, a.scale_y, a.width, a.height = (r.float() for _ in range(7))
            a.color = self._color(r.int32())
            a.sequence = self._read_sequence_old(r) if seq else None
        elif kind == 1:                  # bounding box
            a = Attachment('bbox', name)
            n = r.varint()
            a.bones, a.vertices, _ = self._read_vertices(r, r.bool(), n)
            if nonessential:
                r.int32()
        elif kind == 2:                  # mesh
            a = Attachment('mesh', name)
            a.path = r.ref() or name
            a.color = self._color(r.int32())
            n = r.varint()
            a.uvs = r.floats(n * 2)
            a.triangles = np.array([r.short() & 0xFFFF for _ in range(r.varint())], dtype=np.int32)
            a.bones, a.vertices, _ = self._read_vertices(r, r.bool(), n)
            a.hull = r.varint()
            a.sequence = self._read_sequence_old(r) if seq else None
            if nonessential:
                [r.short() for _ in range(r.varint())]       # edges
                r.float()
                r.float()
            a.deform_parent = a
        elif kind == 3:                  # linked mesh
            a = Attachment('mesh', name)
            a.path = r.ref() or name
            a.color = self._color(r.int32())
            skin, parent = r.ref(), r.ref()
            a.inherit_deform = r.bool()
            a.sequence = self._read_sequence_old(r) if seq else None
            if nonessential:
                r.float()
                r.float()
            self._linked.append((a, skin, slot, parent, a.inherit_deform))
        elif kind == 4:                  # path
            a = Attachment('path', name)
            a.closed, a.constant_speed = r.bool(), r.bool()
            n = r.varint()
            a.bones, a.vertices, _ = self._read_vertices(r, r.bool(), n)
            a.lengths = [r.float() for _ in range(n // 3)]
            if nonessential:
                r.int32()
        elif kind == 5:                  # point
            a = Attachment('point', name)
            a.rotation, a.x, a.y = r.float(), r.float(), r.float()
            if nonessential:
                r.int32()
        elif kind == 6:                  # clipping
            a = Attachment('clipping', name)
            a.end_slot = r.varint()
            n = r.varint()
            a.bones, a.vertices, _ = self._read_vertices(r, r.bool(), n)
            if nonessential:
                r.int32()
        else:
            raise ValueError('unknown attachment type %d' % kind)
        a.slot_index = slot
        return a

    def _read_sequence_old(self, r):
        return self._read_sequence(r) if r.bool() else None

    def _read_attachment(self, r, slot, key, nonessential):
        if self.ver < (4, 2):
            return self._read_attachment_old(r, slot, key, nonessential)
        flags = r.byte()
        name = r.ref() if flags & 8 else key
        kind = flags & 7
        if kind == 0:                    # region
            a = Attachment('region', name)
            a.path = r.ref() if flags & 16 else name
            a.color = self._color(r.int32()) if flags & 32 else (1.0, 1.0, 1.0, 1.0)
            a.sequence = self._read_sequence(r) if flags & 64 else None
            a.rotation = r.float() if flags & 128 else 0.0
            a.x, a.y, a.scale_x, a.scale_y, a.width, a.height = (r.float() for _ in range(6))
        elif kind == 1:                  # bounding box
            a = Attachment('bbox', name)
            a.bones, a.vertices, _ = self._read_vertices(r, bool(flags & 16))
            if nonessential:
                r.int32()
        elif kind == 2:                  # mesh
            a = Attachment('mesh', name)
            a.path = r.ref() if flags & 16 else name
            a.color = self._color(r.int32()) if flags & 32 else (1.0, 1.0, 1.0, 1.0)
            a.sequence = self._read_sequence(r) if flags & 64 else None
            a.hull = r.varint()
            a.bones, a.vertices, length = self._read_vertices(r, bool(flags & 128))
            a.uvs = r.floats(length)
            a.triangles = np.array([r.varint() for _ in range((length - a.hull - 2) * 3)], dtype=np.int32)
            if nonessential:
                [r.varint() for _ in range(r.varint())]       # edges
                r.float()
                r.float()
            a.deform_parent = a
        elif kind == 3:                  # linked mesh
            a = Attachment('mesh', name)
            a.path = r.ref() if flags & 16 else name
            a.color = self._color(r.int32()) if flags & 32 else (1.0, 1.0, 1.0, 1.0)
            a.sequence = self._read_sequence(r) if flags & 64 else None
            a.inherit_deform = bool(flags & 128)
            skin_index, parent = r.varint(), r.ref()
            if nonessential:
                r.float()
                r.float()
            self._linked.append((a, skin_index, slot, parent, a.inherit_deform))
        elif kind == 4:                  # path
            a = Attachment('path', name)
            a.closed, a.constant_speed = bool(flags & 16), bool(flags & 32)
            a.bones, a.vertices, length = self._read_vertices(r, bool(flags & 64))
            a.lengths = [r.float() for _ in range(length // 6)]
            if nonessential:
                r.int32()
        elif kind == 5:                  # point
            a = Attachment('point', name)
            a.rotation, a.x, a.y = r.float(), r.float(), r.float()
            if nonessential:
                r.int32()
        elif kind == 6:                  # clipping
            a = Attachment('clipping', name)
            a.end_slot = r.varint()
            a.bones, a.vertices, _ = self._read_vertices(r, bool(flags & 16))
            if nonessential:
                r.int32()
        else:
            raise ValueError('unknown attachment type %d' % kind)
        a.slot_index = slot
        return a

    # ---- animations

    @staticmethod
    def _bezier(t0, v0, t1, v1, cx1, cy1, cx2, cy2):
        """The 18 (x, y) samples of CurveTimeline.SetBezier (absolute time/value)."""
        out = [0.0] * 18
        tmpx = (t0 - cx1 * 2 + cx2) * 0.03
        tmpy = (v0 - cy1 * 2 + cy2) * 0.03
        dddx = ((cx1 - cx2) * 3 - t0 + t1) * 0.006
        dddy = ((cy1 - cy2) * 3 - v0 + v1) * 0.006
        ddx = tmpx * 2 + dddx
        ddy = tmpy * 2 + dddy
        dx = (cx1 - t0) * 0.3 + tmpx + dddx * 0.16666667
        dy = (cy1 - v0) * 0.3 + tmpy + dddy * 0.16666667
        x, y = t0 + dx, v0 + dy
        for i in range(0, 18, 2):
            out[i], out[i + 1] = x, y
            dx += ddx
            dy += ddy
            ddx += dddx
            ddy += dddy
            x += dx
            y += dy
        return out

    @staticmethod
    def _deform_bezier(t0, t1, cx1, cy1, cx2, cy2):
        """DeformTimeline.setBezier: normalized value 0..1 (as in the official code)."""
        out = [0.0] * 18
        tmpx = (t0 - cx1 * 2 + cx2) * 0.03
        tmpy = cy2 * 0.03 - cy1 * 0.06
        dddx = ((cx1 - cx2) * 3 - t0 + t1) * 0.006
        dddy = (cy1 - cy2 + 0.33333333) * 0.018
        ddx = tmpx * 2 + dddx
        ddy = tmpy * 2 + dddy
        dx = (cx1 - t0) * 0.3 + tmpx + dddx * 0.16666667
        dy = cy1 * 0.3 + tmpy + dddy * 0.16666667
        x, y = t0 + dx, dy
        for i in range(0, 18, 2):
            out[i], out[i + 1] = x, y
            dx += ddx
            dy += ddy
            ddx += dddx
            ddy += dddy
            x += dx
            y += dy
        return out

    def _read_curve(self, r, t0, t1, v0, v1, scale=1.0):
        """Reads a bezier (4 floats) after the frame and returns its samples."""
        return self._bezier(t0, v0 * scale, t1, v1 * scale,
                            r.float(), r.float() * scale, r.float(), r.float() * scale)

    def _read_frames(self, r, kind, frames, n, props, scale=1.0, deform=None):
        """Common CurveTimeline1/2 reading: (time, value(s)) with a curve after each frame."""
        times, values, curves = [], [], []
        time = r.float()
        vals = [r.float() * scale for _ in range(props)]
        for f in range(n):
            times.append(time)
            values.append(tuple(vals) if props > 1 else vals[0])
            if f == n - 1:
                break
            time2 = r.float()
            vals2 = [r.float() * scale for _ in range(props)]
            t = r.byte()
            if t == 1:
                curves.append('stepped')
            elif t == 2:
                curves.append(tuple(self._bezier(time, vals[j] * (1 if kind != 'deform' else 1),
                                                 time2, vals2[j], r.float(),
                                                 r.float() * scale, r.float(), r.float() * scale)
                                    for j in range(props)))
            else:
                curves.append(None)
            time, vals = time2, vals2
        frames.append(Timeline42(kind, None, times, values, curves, {}))

    def _read_animation(self, r, name):
        r.varint()                           # timeline count (list capacity in the official reader)
        timelines = []                       # (kind, target, times, values, curves, extra)
        duration = 0.0

        def add(kind, target, times, values, curves, **extra):
            nonlocal duration
            tl = Timeline42(kind, target, times, values, curves, extra)
            timelines.append(tl)
            if times:
                duration = max(duration, times[-1])

        # Slot timelines.
        for _ in range(r.varint()):
            slot = r.varint()
            for _ in range(r.varint()):
                kind, n = r.byte(), r.varint()
                times = []
                if kind == 0:                # attachment
                    values = []
                    for _ in range(n):
                        times.append(r.float())
                        values.append(r.ref())
                    add('attachment', slot, times, values, [None] * n)
                elif kind in (1, 2, 3, 4):   # rgba, rgb, rgba2, rgb2
                    nvals = {1: 4, 2: 3, 3: 7, 4: 6}[kind]
                    r.varint()               # bezierCount
                    values, curves = [], []
                    t = r.float()
                    vals = [r.byte() / 255.0 for _ in range(nvals)]
                    for f in range(n):
                        times.append(t)
                        values.append(tuple(vals))
                        if f == n - 1:
                            break
                        t2 = r.float()
                        vals2 = [r.byte() / 255.0 for _ in range(nvals)]
                        ct = r.byte()
                        if ct == 1:
                            curves.append('stepped')
                        elif ct == 2:
                            curves.append(tuple(self._bezier(t, vals[j], t2, vals2[j],
                                                             r.float(), r.float(), r.float(), r.float())
                                                for j in range(nvals)))
                        else:
                            curves.append(None)
                        t, vals = t2, vals2
                    name42 = ('rgba', 'rgb', 'twocolor', 'rgb2')[kind - 1]
                    add(name42, slot, times, values, curves)
                elif kind == 5:              # alpha
                    times, values, curves = [], [], []
                    r.varint()               # bezierCount
                    t, a = r.float(), r.byte() / 255.0
                    for f in range(n):
                        times.append(t)
                        values.append(a)
                        if f == n - 1:
                            break
                        t2, a2 = r.float(), r.byte() / 255.0
                        ct = r.byte()
                        if ct == 1:
                            curves.append('stepped')
                        elif ct == 2:
                            curves.append((self._bezier(t, a, t2, a2, r.float(), r.float(), r.float(), r.float()),))
                        else:
                            curves.append(None)
                        t, a = t2, a2
                    add('alpha', slot, times, values, curves)
                else:
                    raise ValueError('unknown slot timeline %d' % kind)

        # Bone timelines.
        for _ in range(r.varint()):
            bone = r.varint()
            for _ in range(r.varint()):
                kind, n = r.byte(), r.varint()
                if kind == 10:               # inherit
                    times, values = [], []
                    for _ in range(n):
                        times.append(r.float())
                        values.append(r.byte())
                    add('inherit', bone, times, values, [None] * n)
                    continue
                bezier_count = r.varint()
                # 0 rotate, 1 translate, 2 translateX, 3 translateY, 4 scale,
                # 5 scaleX, 6 scaleY, 7 shear, 8 shearX, 9 shearY
                if kind in (0, 2, 3, 5, 6, 8, 9):
                    aux = 'rotate' if kind == 0 else ('translate' if kind in (2, 3) else
                                                      ('scale' if kind in (5, 6) else 'shear'))
                    axis = {2: 0, 3: 1, 5: 0, 6: 1, 8: 0, 9: 1}.get(kind, 2)
                    self._read_frames(r, aux, timelines, n, 1)
                    timelines[-1].axis = axis
                    timelines[-1].target = bone
                elif kind in (1, 4, 7):      # translate, scale, shear (x and y)
                    aux = {1: 'translate', 4: 'scale', 7: 'shear'}[kind]
                    self._read_frames(r, aux, timelines, n, 2)
                    timelines[-1].axis = 2
                    timelines[-1].target = bone
                else:
                    raise ValueError('unknown bone timeline %d' % kind)
                duration = max(duration, timelines[-1].times[-1])

        # IK constraint timelines.
        for _ in range(r.varint()):
            index, n = r.varint(), r.varint()
            bezier_count = r.varint()
            times, values, curves = [], [], []
            if self.ver < (4, 2):                    # 4.0 / 4.1: plain fields, the bend and the two switches written with every frame
                time, mix, soft = r.float(), r.float(), r.float()
                for f in range(n):
                    bend, compress, stretch = r.sbyte(), r.bool(), r.bool()
                    times.append(time)
                    values.append((mix, soft, bend, compress, stretch))
                    if f == n - 1:
                        break
                    time2, mix2, soft2 = r.float(), r.float(), r.float()
                    ct = r.byte()
                    if ct == 1:
                        curves.append('stepped')
                    elif ct == 2:
                        curves.append((self._bezier(time, mix, time2, mix2, r.float(), r.float(), r.float(), r.float()),
                                       self._bezier(time, soft, time2, soft2, r.float(), r.float(), r.float(), r.float())))
                    else:
                        curves.append(None)
                    time, mix, soft = time2, mix2, soft2
                add('ik', index, times, values, curves)
                continue
            flags = r.byte()
            time = r.float()
            mix = (r.float() if flags & 2 else 1.0) if flags & 1 else 0.0
            soft = r.float() if flags & 4 else 0.0
            for f in range(n):
                times.append(time)
                values.append((mix, soft, 1 if flags & 8 else -1, bool(flags & 16), bool(flags & 32)))
                if f == n - 1:
                    break
                flags = r.byte()
                time2 = r.float()
                mix2 = (r.float() if flags & 2 else 1.0) if flags & 1 else 0.0
                soft2 = r.float() if flags & 4 else 0.0
                if flags & 64:
                    curves.append('stepped')
                elif flags & 128:
                    curves.append((self._bezier(time, mix, time2, mix2, r.float(), r.float(), r.float(), r.float()),
                                   self._bezier(time, soft, time2, soft2, r.float(), r.float(), r.float(), r.float())))
                else:
                    curves.append(None)
                time, mix, soft = time2, mix2, soft2
            add('ik', index, times, values, curves)

        # Transform constraint timelines.
        for _ in range(r.varint()):
            index, n = r.varint(), r.varint()
            bezier_count = r.varint()
            times, values, curves = [], [], []
            time = r.float()
            vals = [r.float() for _ in range(6)]
            for f in range(n):
                times.append(time)
                values.append(tuple(vals))
                if f == n - 1:
                    break
                time2 = r.float()
                vals2 = [r.float() for _ in range(6)]
                ct = r.byte()
                if ct == 1:
                    curves.append('stepped')
                elif ct == 2:
                    curves.append(tuple(self._bezier(time, vals[j], time2, vals2[j],
                                                     r.float(), r.float(), r.float(), r.float())
                                        for j in range(6)))
                else:
                    curves.append(None)
                time, vals = time2, vals2
            add('transform', index, times, values, curves)

        # Path constraint timelines.
        for _ in range(r.varint()):
            index = r.varint()
            for _ in range(r.varint()):
                kind, n = r.byte(), r.varint()
                bezier_count = r.varint()
                if kind == 0:
                    self._read_frames(r, 'pathposition', timelines, n, 1)
                elif kind == 1:
                    self._read_frames(r, 'pathspacing', timelines, n, 1)
                elif kind == 2:
                    times, values, curves = [], [], []
                    time = r.float()
                    vals = [r.float() for _ in range(3)]
                    for f in range(n):
                        times.append(time)
                        values.append(tuple(vals))
                        if f == n - 1:
                            break
                        time2 = r.float()
                        vals2 = [r.float() for _ in range(3)]
                        ct = r.byte()
                        if ct == 1:
                            curves.append('stepped')
                        elif ct == 2:
                            curves.append(tuple(self._bezier(time, vals[j], time2, vals2[j],
                                                             r.float(), r.float(), r.float(), r.float())
                                                for j in range(3)))
                        else:
                            curves.append(None)
                        time, vals = time2, vals2
                    add('pathmix', index, times, values, curves)
                if timelines and timelines[-1].kind in ('pathposition', 'pathspacing'):
                    timelines[-1].target = index
                    duration = max(duration, timelines[-1].times[-1])

        # Physics timelines (4.2 only).
        for _ in range(r.varint() if self.ver >= (4, 2) else 0):
            index = r.varint() - 1
            for _ in range(r.varint()):
                kind, n = r.byte(), r.varint()
                if kind == 8:                # reset
                    times = [r.float() for _ in range(n)]
                    add('physicsreset', index, times, times, [None] * n)
                    continue
                bezier_count = r.varint()
                aux = ('physicsinertia', 'physicsstrength', 'physicsdamping', None,
                       'physicsmass', 'physicswind', 'physicsgravity', 'physicsmix')[kind]
                self._read_frames(r, aux, timelines, n, 1)
                timelines[-1].target = index
                duration = max(duration, timelines[-1].times[-1])

        # Attachment timelines.
        for _ in range(r.varint()):
            skin = self.skins[r.varint()]
            for _ in range(r.varint()):
                slot = r.varint()
                for _ in range(r.varint()):
                    att_name = r.ref()
                    att = skin['attachments'][slot][att_name]
                    kind, n = (r.byte(), r.varint()) if self.ver >= (4, 1) else (0, r.varint())      # 4.0: only deform timelines, no type byte
                    if kind == 0:            # deform
                        weighted = att.bones is not None
                        length = (len(att.vertices) // 3 * 2) if weighted else len(att.vertices)
                        bezier_count = r.varint()
                        times, values, curves = [], [], []
                        time = r.float()
                        for f in range(n):
                            end = r.varint()
                            if end == 0:
                                deform = np.zeros(length) if weighted else att.vertices.copy()
                            else:
                                deform = np.zeros(length)
                                start = r.varint()
                                deform[start:start + end] = r.floats(end)
                                if not weighted:
                                    deform += att.vertices
                            times.append(time)
                            values.append(deform)
                            if f == n - 1:
                                break
                            time2 = r.float()
                            ct = r.byte()
                            if ct == 1:
                                curves.append('stepped')
                            elif ct == 2:
                                curves.append((self._deform_bezier(time, time2, r.float(), r.float(),
                                                                  r.float(), r.float()),))
                            else:
                                curves.append(None)
                            time = time2
                        add('deform', (slot, att), times, np.array(values), curves)
                    elif kind == 1:          # sequence
                        times, values = [], []
                        for _ in range(n):
                            times.append(r.float())
                            mode_and_index = r.int32()
                            values.append((mode_and_index & 0xf, mode_and_index >> 4, r.float()))
                        add('sequence', slot, times, values, [None] * n, attachment=att)
                    else:
                        raise ValueError('unknown attachment timeline %d' % kind)

        n = r.varint()                       # draw order
        if n:
            count = len(self.slots)
            times, values = [], []
            for _ in range(n):
                times.append(r.float())
                offsets = r.varint()
                order = [-1] * count
                unchanged = [0] * (count - offsets)
                orig = ui = 0
                for _ in range(offsets):
                    s = r.varint()
                    while orig != s:
                        unchanged[ui] = orig
                        ui += 1
                        orig += 1
                    order[orig + r.varint()] = orig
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
            add('draworder', None, times, values, [None] * n)

        n = r.varint()                       # events
        if n:
            times, values = [], []
            for _ in range(n):
                times.append(r.float())
                e = self.events[r.varint()]
                i, f = r.varint(False), r.float()
                s = r.string() if self.ver >= (4, 2) else (r.string() if r.bool() else None)
                if s is None:
                    s = e.string
                if e.audio is not None:
                    r.float()
                    r.float()
                values.append((e.name, i, f, s, e.audio))
            add('event', None, times, values, [None] * n)

        return Animation42(name, timelines, duration)


# --------------------------------------------------------------------------- timelines

def _search(times, t):
    lo, hi = 0, len(times) - 1
    while hi - lo > 1:
        mid = (lo + hi) >> 1
        if times[mid] <= t:
            lo = mid
        else:
            hi = mid
    return lo


def _bezier_value(samples, time, t0, v0, t1, v1):
    if samples[0] > time:
        return v0 + (time - t0) / (samples[0] - t0) * (samples[1] - v0)
    for i in range(2, 18, 2):
        if samples[i] >= time:
            x, y = samples[i - 2], samples[i - 1]
            return y + (time - x) / (samples[i] - x) * (samples[i + 1] - y)
    x, y = samples[16], samples[17]
    return y + (time - x) / (t1 - x) * (v1 - y)


def _deform_percent(samples, time, t0, t1):
    if samples[0] > time:
        return samples[1] * (time - t0) / (samples[0] - t0)
    for i in range(2, 18, 2):
        if samples[i] >= time:
            x, y = samples[i - 2], samples[i - 1]
            return y + (time - x) / (samples[i] - x) * (samples[i + 1] - y)
    x, y = samples[16], samples[17]
    return y + (1 - y) * (time - x) / (t1 - x)


class Timeline42(_Timeline38):
    __slots__ = ('axis', 'attachment')

    def __init__(self, kind, target, times, values, curves, extra=None):
        self.kind, self.target, self.times, self.values, self.curves = kind, target, times, values, curves
        self.axis = 2
        extra = extra or {}
        self.attachment = extra.get('attachment')

    def sample(self, t):
        """Interpolated raw value(s) at t (None before the first frame).  Matches the official
        CurveTimeline1/2 GetCurveValue and the per-timeline Apply loops."""
        times = self.times
        if not times or t < times[0]:
            return None
        i = _search(times, t) if t < times[-1] else len(times) - 1
        v = self.values[i]
        if i >= len(times) - 1 or self.kind in ('attachment', 'inherit', 'sequence', 'draworder'):
            return v
        c = self.curves[i] if i < len(self.curves) else None
        if c == 'stepped':
            return v
        t0, t1 = times[i], times[i + 1]
        v1 = self.values[i + 1]
        if self.kind == 'deform':
            p = (t - t0) / (t1 - t0) if c is None else _deform_percent(c[0], t, t0, t1)
            return v + (v1 - v) * p
        # an IK key is (mix, softness, bend direction, compress, stretch): only the first two are curves, the rest hold until the next key
        n = 2 if self.kind == 'ik' and isinstance(v, tuple) else (len(v) if isinstance(v, tuple) else 1)
        if c is None:
            p = (t - t0) / (t1 - t0)
            if isinstance(v, tuple):
                return tuple(a + (b - a) * p for a, b in zip(v[:n], v1[:n])) + tuple(v[n:])
            return v + (v1 - v) * p
        if isinstance(v, tuple):
            return tuple(_bezier_value(c[j], t, t0, v[j], t1, v1[j]) for j in range(n)) + tuple(v[n:])
        return _bezier_value(c[0], t, t0, v, t1, v1)


class Animation42(_Animation38):
    def __init__(self, name, timelines, duration):
        self.name, self.duration, self.timelines = name, duration, timelines


# --------------------------------------------------------------------------- runtime

class Bone:
    __slots__ = ('data', 'parent', 'children', 'x', 'y', 'rotation', 'scale_x', 'scale_y', 'shear_x', 'shear_y',
                 'ax', 'ay', 'arotation', 'ascale_x', 'ascale_y', 'ashear_x', 'ashear_y', 'applied_valid',
                 'a', 'b', 'c', 'd', 'world_x', 'world_y', 'sorted', 'active', 'index', 'inherit', 'skeleton')

    def __init__(self, data, parent, skeleton):
        self.data, self.parent, self.children, self.skeleton = data, parent, [], skeleton
        self.index = data.index
        self.a = self.d = 1.0
        self.b = self.c = self.world_x = self.world_y = 0.0
        self.sorted = False
        self.active = True
        self.inherit = data.mode
        self.set_to_setup()
        self.ax, self.ay, self.arotation = self.x, self.y, self.rotation
        self.ascale_x, self.ascale_y, self.ashear_x, self.ashear_y = self.scale_x, self.scale_y, self.shear_x, self.shear_y
        self.applied_valid = True

    def set_to_setup(self):
        d = self.data
        self.x, self.y, self.rotation = d.x, d.y, d.rotation
        self.scale_x, self.scale_y, self.shear_x, self.shear_y = d.scale_x, d.scale_y, d.shear_x, d.shear_y
        self.inherit = d.mode

    def update(self, physics=None):
        self.world(self.x, self.y, self.rotation, self.scale_x, self.scale_y, self.shear_x, self.shear_y)

    def world(self, x, y, rotation, sx, sy, shx, shy):
        self.ax, self.ay, self.arotation, self.ascale_x, self.ascale_y, self.ashear_x, self.ashear_y = x, y, rotation, sx, sy, shx, shy
        self.applied_valid = True
        p = self.parent
        sk = self.skeleton
        if p is None:
            rx = (rotation + shx) * DEG
            ry = (rotation + 90 + shy) * DEG
            self.a = math.cos(rx) * sx * sk.scale_x
            self.b = math.cos(ry) * sy * sk.scale_x
            self.c = math.sin(rx) * sx * sk.scale_y
            self.d = math.sin(ry) * sy * sk.scale_y
            self.world_x = x * sk.scale_x + sk.x
            self.world_y = y * sk.scale_y + sk.y
            return
        pa, pb, pc, pd = p.a, p.b, p.c, p.d
        self.world_x = pa * x + pb * y + p.world_x
        self.world_y = pc * x + pd * y + p.world_y
        mode = self.inherit
        if mode == 0:                                # normal
            rx = (rotation + shx) * DEG
            ry = (rotation + 90 + shy) * DEG
            la, lb = math.cos(rx) * sx, math.cos(ry) * sy
            lc, ld = math.sin(rx) * sx, math.sin(ry) * sy
            self.a, self.b = pa * la + pb * lc, pa * lb + pb * ld
            self.c, self.d = pc * la + pd * lc, pc * lb + pd * ld
            return
        elif mode == 1:                              # only translation
            rx = (rotation + shx) * DEG
            ry = (rotation + 90 + shy) * DEG
            self.a, self.b = math.cos(rx) * sx, math.cos(ry) * sy
            self.c, self.d = math.sin(rx) * sx, math.sin(ry) * sy
        elif mode == 2:                              # no rotation or reflection
            sx_inv, sy_inv = 1 / sk.scale_x, 1 / sk.scale_y
            pa, pc = pa * sx_inv, pc * sy_inv
            s = pa * pa + pc * pc
            if s > 0.0001:
                s = abs(pa * pd * sy_inv - pb * sx_inv * pc) / s
                pb, pd = pc * s, pa * s
                prx = math.atan2(pc, pa) * RAD
            else:
                pa = pc = 0.0
                prx = 90 - math.atan2(pd, pb) * RAD
            rx, ry = (rotation + shx - prx) * DEG, (rotation + shy - prx + 90) * DEG
            la, lb = math.cos(rx) * sx, math.cos(ry) * sy
            lc, ld = math.sin(rx) * sx, math.sin(ry) * sy
            self.a, self.b = pa * la - pb * lc, pa * lb - pb * ld
            self.c, self.d = pc * la + pd * lc, pc * lb + pd * ld
        else:                                        # no scale / no scale or reflection
            rotation *= DEG
            co, si = math.cos(rotation), math.sin(rotation)
            za = (pa * co + pb * si) / sk.scale_x
            zc = (pc * co + pd * si) / sk.scale_y
            s = math.sqrt(za * za + zc * zc)
            if s > 0.00001:
                s = 1 / s
            za *= s
            zc *= s
            s = math.sqrt(za * za + zc * zc)
            if mode == 3 and (pa * pd - pb * pc < 0) != (sk.scale_x < 0 != sk.scale_y < 0):
                s = -s
            r = PI / 2 + math.atan2(zc, za)
            zb, zd = math.cos(r) * s, math.sin(r) * s
            shx *= DEG
            shy = (90 + shy) * DEG
            la, lb = math.cos(shx) * sx, math.cos(shy) * sy
            lc, ld = math.sin(shx) * sx, math.sin(shy) * sy
            self.a, self.b = za * la + zb * lc, za * lb + zb * ld
            self.c, self.d = zc * la + zd * lc, zc * lb + zd * ld
        self.a *= sk.scale_x
        self.b *= sk.scale_x
        self.c *= sk.scale_y
        self.d *= sk.scale_y

    def update_applied(self):
        self.applied_valid = True
        sk = self.skeleton
        p = self.parent
        if p is None:
            self.ax, self.ay = self.world_x - sk.x, self.world_y - sk.y
            self.arotation = math.atan2(self.c, self.a) * RAD
            self.ascale_x, self.ascale_y = math.hypot(self.a, self.c), math.hypot(self.b, self.d)
            self.ashear_x = 0.0
            self.ashear_y = math.atan2(self.a * self.b + self.c * self.d, self.a * self.d - self.b * self.c) * RAD
            return
        pa, pb, pc, pd = p.a, p.b, p.c, p.d
        pid = 1 / (pa * pd - pb * pc)
        ia, ib, ic, id_ = pd * pid, pb * pid, pc * pid, pa * pid
        dx, dy = self.world_x - p.world_x, self.world_y - p.world_y
        self.ax = dx * ia - dy * ib
        self.ay = dy * id_ - dx * ic
        if self.inherit == 1:                        # only translation
            ra, rb, rc, rd = self.a, self.b, self.c, self.d
        else:
            if self.inherit == 2:                    # no rotation or reflection
                s = abs(pa * pd - pb * pc) / (pa * pa + pc * pc)
                pb = -pc * sk.scale_x * s / sk.scale_y
                pd = pa * sk.scale_y * s / sk.scale_x
                pid = 1 / (pa * pd - pb * pc)
                ia, ib = pd * pid, pb * pid
            elif self.inherit in (3, 4):
                r = self.rotation * DEG
                co, si = math.cos(r), math.sin(r)
                pa = (pa * co + pb * si) / sk.scale_x
                pc = (pc * co + pd * si) / sk.scale_y
                s = math.sqrt(pa * pa + pc * pc)
                if s > 0.00001:
                    s = 1 / s
                pa *= s
                pc *= s
                s = math.sqrt(pa * pa + pc * pc)
                if self.inherit == 3 and (pid < 0) != (sk.scale_x < 0 != sk.scale_y < 0):
                    s = -s
                r = PI / 2 + math.atan2(pc, pa)
                pb, pd = math.cos(r) * s, math.sin(r) * s
                pid = 1 / (pa * pd - pb * pc)
                ia, ib, ic, id_ = pd * pid, pb * pid, pc * pid, pa * pid
            ra = ia * self.a - ib * self.c
            rb = ia * self.b - ib * self.d
            rc = id_ * self.c - ic * self.a
            rd = id_ * self.d - ic * self.b
        self.ashear_x = 0.0
        self.ascale_x = math.hypot(ra, rc)
        if self.ascale_x > 0.0001:
            det = ra * rd - rb * rc
            self.ascale_y = det / self.ascale_x
            self.ashear_y = -math.atan2(ra * rb + rc * rd, det) * RAD
            self.arotation = math.atan2(rc, ra) * RAD
        else:
            self.ascale_x = 0.0
            self.ascale_y = math.hypot(rb, rd)
            self.ashear_y = 0.0
            self.arotation = 90 - math.atan2(rd, rb) * RAD

    def world_to_local(self, x, y):
        det = self.a * self.d - self.b * self.c
        x, y = x - self.world_x, y - self.world_y
        return (x * self.d - y * self.b) / det, (y * self.a - x * self.c) / det

    def local_to_world(self, x, y):
        return x * self.a + y * self.b + self.world_x, x * self.c + y * self.d + self.world_y


class Slot:
    __slots__ = ('data', 'bone', 'color', 'dark', 'attachment', 'index', 'sequence_index')

    def __init__(self, data, bone):
        self.data, self.bone, self.index = data, bone, data.index
        self.color = list(data.color)
        self.dark = list(data.dark) if data.dark is not None else None
        self.attachment = None
        self.sequence_index = -1


class IkConstraint:
    def __init__(self, data, skel):
        self.data = data
        self.bones = [skel.bones[b.index] for b in data.bones]
        self.target = skel.bones[data.target.index]
        self.active = True
        self.reset()

    def reset(self):
        d = self.data
        self.mix, self.softness, self.bend, self.compress, self.stretch = d.mix, d.softness, d.bend, d.compress, d.stretch

    def update(self, physics=None):
        if not self.active or self.mix == 0:
            return
        t = self.target
        if len(self.bones) == 1:
            ik1(self.bones[0], t.world_x, t.world_y, self.compress, self.stretch, self.data.uniform, self.mix)
        elif len(self.bones) == 2:
            ik2(self.bones[0], self.bones[1], t.world_x, t.world_y, self.bend, self.stretch, self.data.uniform,
                self.softness, self.mix)


def ik1(bone, target_x, target_y, compress, stretch, uniform, alpha):
    if not bone.applied_valid:
        bone.update_applied()
    sk = bone.skeleton
    p = bone.parent
    pa, pb, pc, pd = p.a, p.b, p.c, p.d
    rotation_ik = -bone.ashear_x - bone.arotation
    tx = ty = 0.0
    mode = bone.inherit
    if mode == 1:                                    # only translation
        tx = (target_x - bone.world_x) * (1 if sk.scale_x >= 0 else -1)
        ty = (target_y - bone.world_y) * (1 if sk.scale_y >= 0 else -1)
    else:
        if mode == 2:
            s = abs(pa * pd - pb * pc) / max(0.0001, pa * pa + pc * pc)
            sa, sc = pa / sk.scale_x, pc / sk.scale_y
            pb = -sc * s * sk.scale_x
            pd = sa * s * sk.scale_y
            rotation_ik += math.atan2(sc, sa) * RAD
        x, y = target_x - p.world_x, target_y - p.world_y
        d = pa * pd - pb * pc
        if abs(d) <= 0.0001:
            tx = ty = 0.0
        else:
            tx = (x * pd - y * pb) / d - bone.ax
            ty = (y * pa - x * pc) / d - bone.ay
    rotation_ik += math.atan2(ty, tx) * RAD
    if bone.ascale_x < 0:
        rotation_ik += 180
    if rotation_ik > 180:
        rotation_ik -= 360
    elif rotation_ik < -180:
        rotation_ik += 360
    sx, sy = bone.ascale_x, bone.ascale_y
    if compress or stretch:
        if bone.inherit in (3, 4):
            tx = target_x - bone.world_x
            ty = target_y - bone.world_y
        b = bone.data.length * sx
        if b > 0.0001:
            dd = tx * tx + ty * ty
            if (compress and dd < b * b) or (stretch and dd > b * b):
                s = (math.sqrt(dd) / b - 1) * alpha + 1
                sx *= s
                if uniform:
                    sy *= s
    bone.world(bone.ax, bone.ay, bone.arotation + rotation_ik * alpha, sx, sy, bone.ashear_x, bone.ashear_y)


def ik2(parent, child, target_x, target_y, bend, stretch, uniform, softness, alpha):
    if parent.inherit != 0 or child.inherit != 0:
        return
    if not parent.applied_valid:
        parent.update_applied()
    if not child.applied_valid:
        child.update_applied()
    px, py, psx, psy, sx, sy, csx = parent.ax, parent.ay, parent.ascale_x, parent.ascale_y, parent.ascale_x, parent.ascale_y, child.ascale_x
    if psx < 0:
        psx, os1, s2 = -psx, 180, -1
    else:
        os1, s2 = 0, 1
    if psy < 0:
        psy, s2 = -psy, -s2
    if csx < 0:
        csx, os2 = -csx, 180
    else:
        os2 = 0
    cx = child.ax
    a, b, c, d = parent.a, parent.b, parent.c, parent.d
    u = abs(psx - psy) <= 0.0001
    if not u or stretch:
        cy = 0.0
        cwx, cwy = a * cx + parent.world_x, c * cx + parent.world_y
    else:
        cy = child.ay
        cwx, cwy = a * cx + b * cy + parent.world_x, c * cx + d * cy + parent.world_y
    pp = parent.parent
    a, b, c, d = pp.a, pp.b, pp.c, pp.d
    det = a * d - b * c
    x, y = cwx - pp.world_x, cwy - pp.world_y
    id_ = 0.0 if abs(det) <= 0.0001 else 1 / det
    dx, dy = (x * d - y * b) * id_ - px, (y * a - x * c) * id_ - py
    l1, l2 = math.hypot(dx, dy), child.data.length * csx
    if l1 < 0.0001:
        ik1(parent, target_x, target_y, False, stretch, False, alpha)
        child.world(cx, cy, 0, child.ascale_x, child.ascale_y, child.ashear_x, child.ashear_y)
        return
    x, y = target_x - pp.world_x, target_y - pp.world_y
    tx, ty = (x * d - y * b) * id_ - px, (y * a - x * c) * id_ - py
    dd = tx * tx + ty * ty
    if softness != 0:
        softness *= psx * (csx + 1) * 0.5
        td = math.sqrt(dd)
        sd = td - l1 - l2 * psx + softness
        if sd > 0:
            p = min(1, sd / (softness * 2)) - 1
            p = (sd - softness * (1 - p * p)) / td
            tx -= p * tx
            ty -= p * ty
            dd = tx * tx + ty * ty
    if u:
        l2 *= psx
        co = (dd - l1 * l1 - l2 * l2) / (2 * l1 * l2)
        if co < -1:
            co = -1
            a2 = PI * bend
        elif co > 1:
            co = 1
            a2 = 0.0
            if stretch:
                a = (math.sqrt(dd) / (l1 + l2) - 1) * alpha + 1
                sx *= a
                if uniform:
                    sy *= a
        else:
            a2 = math.acos(co) * bend
        a = l1 + l2 * co
        b = l2 * math.sin(a2)
        a1 = math.atan2(ty * a - tx * b, tx * a + ty * b)
    else:
        a, b = psx * l2, psy * l2
        aa, bb, ta = a * a, b * b, math.atan2(ty, tx)
        c = bb * l1 * l1 + aa * dd - aa * bb
        c1, c2 = -2 * bb * l1, bb - aa
        d = c1 * c1 - 4 * c2 * c
        done = False
        if d >= 0:
            q = math.sqrt(d)
            if c1 < 0:
                q = -q
            q = -(c1 + q) * 0.5
            r0, r1 = q / c2, c / q
            r = r0 if abs(r0) < abs(r1) else r1
            r0 = dd - r * r
            if r0 >= 0:
                y = math.sqrt(r0) * bend
                a1 = ta - math.atan2(y, r)
                a2 = math.atan2(y / psy, (r - l1) / psx)
                done = True
        if not done:
            min_a, min_x, min_y = PI, l1 - a, 0.0
            min_d = min_x * min_x
            max_a, max_x, max_y = 0.0, l1 + a, 0.0
            max_d = max_x * max_x
            c = -a * l1 / (aa - bb)
            if -1 <= c <= 1:
                c = math.acos(c)
                x, y = a * math.cos(c) + l1, b * math.sin(c)
                d = x * x + y * y
                if d < min_d:
                    min_a, min_d, min_x, min_y = c, d, x, y
                if d > max_d:
                    max_a, max_d, max_x, max_y = c, d, x, y
            if dd <= (min_d + max_d) * 0.5:
                a1, a2 = ta - math.atan2(min_y * bend, min_x), min_a * bend
            else:
                a1, a2 = ta - math.atan2(max_y * bend, max_x), max_a * bend
    os = math.atan2(cy, cx) * s2
    rotation = parent.arotation
    a1 = (a1 - os) * RAD + os1 - rotation
    if a1 > 180:
        a1 -= 360
    elif a1 < -180:
        a1 += 360
    parent.world(px, py, rotation + a1 * alpha, sx, sy, 0, 0)
    rotation = child.arotation
    a2 = ((a2 + os) * RAD - child.ashear_x) * s2 + os2 - rotation
    if a2 > 180:
        a2 -= 360
    elif a2 < -180:
        a2 += 360
    child.world(cx, cy, rotation + a2 * alpha, child.ascale_x, child.ascale_y, child.ashear_x, child.ashear_y)


class TransformConstraint:
    def __init__(self, data, skel):
        self.data = data
        self.bones = [skel.bones[b.index] for b in data.bones]
        self.target = skel.bones[data.target.index]
        self.active = True
        self.reset()

    def reset(self):
        d = self.data
        self.mix_rotate, self.mix_x, self.mix_y = d.mix_rotate, d.mix_x, d.mix_y
        self.mix_scale_x, self.mix_scale_y, self.mix_shear_y = d.mix_scale_x, d.mix_scale_y, d.mix_shear_y

    def update(self, physics=None):
        if not self.active:
            return
        if not (self.mix_rotate or self.mix_x or self.mix_y or self.mix_scale_x or self.mix_scale_y or self.mix_shear_y):
            return
        if self.data.local:
            self._relative_local() if self.data.relative else self._absolute_local()
        else:
            self._relative_world() if self.data.relative else self._absolute_world()

    def _absolute_world(self):
        d, t = self.data, self.target
        mr, mx, my = self.mix_rotate, self.mix_x, self.mix_y
        msx, msy, msh = self.mix_scale_x, self.mix_scale_y, self.mix_shear_y
        ta, tb, tc, td = t.a, t.b, t.c, t.d
        refl = DEG if ta * td - tb * tc > 0 else -DEG
        off_rot, off_shy = d.off_rot * refl, d.off_shy * refl
        for bone in self.bones:
            if mr:
                a, b, c, dd = bone.a, bone.b, bone.c, bone.d
                r = math.atan2(tc, ta) - math.atan2(c, a) + off_rot
                if r > PI:
                    r -= PI2
                elif r < -PI:
                    r += PI2
                r *= mr
                co, si = math.cos(r), math.sin(r)
                bone.a, bone.b = co * a - si * c, co * b - si * dd
                bone.c, bone.d = si * a + co * c, si * b + co * dd
            if mx or my:
                wx, wy = t.local_to_world(d.off_x, d.off_y)
                bone.world_x += (wx - bone.world_x) * mx
                bone.world_y += (wy - bone.world_y) * my
            if msx:
                s = math.hypot(bone.a, bone.c)
                if s != 0:
                    s = (s + (math.hypot(ta, tc) - s + d.off_sx) * msx) / s
                bone.a *= s
                bone.c *= s
            if msy:
                s = math.hypot(bone.b, bone.d)
                if s != 0:
                    s = (s + (math.hypot(tb, td) - s + d.off_sy) * msy) / s
                bone.b *= s
                bone.d *= s
            if msh > 0:
                b, dd = bone.b, bone.d
                by = math.atan2(dd, b)
                r = math.atan2(td, tb) - math.atan2(tc, ta) - (by - math.atan2(bone.c, bone.a))
                if r > PI:
                    r -= PI2
                elif r < -PI:
                    r += PI2
                r = by + (r + off_shy) * msh
                s = math.hypot(b, dd)
                bone.b, bone.d = math.cos(r) * s, math.sin(r) * s
            bone.update_applied()

    def _relative_world(self):
        d, t = self.data, self.target
        mr, mx, my = self.mix_rotate, self.mix_x, self.mix_y
        msx, msy, msh = self.mix_scale_x, self.mix_scale_y, self.mix_shear_y
        ta, tb, tc, td = t.a, t.b, t.c, t.d
        refl = DEG if ta * td - tb * tc > 0 else -DEG
        off_rot, off_shy = d.off_rot * refl, d.off_shy * refl
        for bone in self.bones:
            if mr:
                a, b, c, dd = bone.a, bone.b, bone.c, bone.d
                r = math.atan2(tc, ta) + off_rot
                if r > PI:
                    r -= PI2
                elif r < -PI:
                    r += PI2
                r *= mr
                co, si = math.cos(r), math.sin(r)
                bone.a, bone.b = co * a - si * c, co * b - si * dd
                bone.c, bone.d = si * a + co * c, si * b + co * dd
            if mx or my:
                wx, wy = t.local_to_world(d.off_x, d.off_y)
                bone.world_x += wx * mx
                bone.world_y += wy * my
            if msx:
                s = (math.hypot(ta, tc) - 1 + d.off_sx) * msx + 1
                bone.a *= s
                bone.c *= s
            if msy:
                s = (math.hypot(tb, td) - 1 + d.off_sy) * msy + 1
                bone.b *= s
                bone.d *= s
            if msh > 0:
                r = math.atan2(td, tb) - math.atan2(tc, ta)
                if r > PI:
                    r -= PI2
                elif r < -PI:
                    r += PI2
                b, dd = bone.b, bone.d
                r = math.atan2(dd, b) + (r - PI / 2 + off_shy) * msh
                s = math.hypot(b, dd)
                bone.b, bone.d = math.cos(r) * s, math.sin(r) * s
            bone.update_applied()

    def _absolute_local(self):
        d, t = self.data, self.target
        for bone in self.bones:
            rotation = bone.arotation
            if self.mix_rotate:
                rotation += (t.arotation - rotation + d.off_rot) * self.mix_rotate
            x, y = bone.ax, bone.ay
            x += (t.ax - x + d.off_x) * self.mix_x
            y += (t.ay - y + d.off_y) * self.mix_y
            sx, sy = bone.ascale_x, bone.ascale_y
            if self.mix_scale_x and sx != 0:
                sx = (sx + (t.ascale_x - sx + d.off_sx) * self.mix_scale_x) / sx
            if self.mix_scale_y and sy != 0:
                sy = (sy + (t.ascale_y - sy + d.off_sy) * self.mix_scale_y) / sy
            shy = bone.ashear_y
            if self.mix_shear_y:
                shy += (t.ashear_y - shy + d.off_shy) * self.mix_shear_y
            bone.world(x, y, rotation, sx, sy, bone.ashear_x, shy)

    def _relative_local(self):
        d, t = self.data, self.target
        for bone in self.bones:
            rotation = bone.arotation + (t.arotation + d.off_rot) * self.mix_rotate
            x = bone.ax + (t.ax + d.off_x) * self.mix_x
            y = bone.ay + (t.ay + d.off_y) * self.mix_y
            sx = bone.ascale_x * (((t.ascale_x - 1 + d.off_sx) * self.mix_scale_x) + 1)
            sy = bone.ascale_y * (((t.ascale_y - 1 + d.off_sy) * self.mix_scale_y) + 1)
            shy = bone.ashear_y + (t.ashear_y + d.off_shy) * self.mix_shear_y
            bone.world(x, y, rotation, sx, sy, bone.ashear_x, shy)


class PhysicsConstraint:
    def __init__(self, data, skel):
        self.data = data
        self.skeleton = skel
        self.bone = skel.bones[data.bone.index]
        self.active = True
        self.reset_params()
        self.remaining = 0.0
        self.last_time = skel.time
        self.reset = True
        self.x_offset = self.x_velocity = 0.0
        self.y_offset = self.y_velocity = 0.0
        self.rotate_offset = self.rotate_velocity = 0.0
        self.scale_offset = self.scale_velocity = 0.0
        self.ux = self.uy = self.cx = self.cy = self.tx = self.ty = 0.0

    def reset_params(self):
        d = self.data
        self.inertia, self.strength, self.damping = d.inertia, d.strength, d.damping
        self.mass_inverse, self.wind, self.gravity, self.mix = d.mass_inverse, d.wind, d.gravity, d.mix

    def reset_state(self):
        self.remaining = 0.0
        self.last_time = self.skeleton.time
        self.reset = True
        self.x_offset = self.x_velocity = 0.0
        self.y_offset = self.y_velocity = 0.0
        self.rotate_offset = self.rotate_velocity = 0.0
        self.scale_offset = self.scale_velocity = 0.0

    def update(self, physics):
        if self.mix == 0:
            return
        d = self.data
        x, y = d.x > 0, d.y > 0
        rotate_or_shear = d.rotate > 0 or d.shear_x > 0
        scale_x = d.scale_x > 0
        bone = self.bone
        length = bone.data.length
        sk = self.skeleton

        if physics == 'none':
            return
        if physics == 'reset':
            self.reset_state()
        if physics in ('reset', 'update'):
            delta = max(sk.time - self.last_time, 0.0)
            self.remaining += delta
            self.last_time = sk.time
            bx, by = bone.world_x, bone.world_y
            if self.reset:
                self.reset = False
                self.ux, self.uy = bx, by
            else:
                a, i, t = self.remaining, self.inertia, d.step
                f = sk.data.reference_scale if hasattr(sk.data, 'reference_scale') else 1.0
                dd = -1.0
                qx = d.limit * delta
                qy = qx * abs(sk.scale_y)
                qx *= abs(sk.scale_x)
                if x or y:
                    if x:
                        u = (self.ux - bx) * i
                        self.x_offset += qx if u > qx else -qx if u < -qx else u
                        self.ux = bx
                    if y:
                        u = (self.uy - by) * i
                        self.y_offset += qy if u > qy else -qy if u < -qy else u
                        self.uy = by
                    if a >= t:
                        dd = self.damping ** (60 * t)
                        m = self.mass_inverse * t
                        e = self.strength
                        w = self.wind * f * sk.scale_x
                        g = self.gravity * f * sk.scale_y
                        while True:
                            if x:
                                self.x_velocity += (w - self.x_offset * e) * m
                                self.x_offset += self.x_velocity * t
                                self.x_velocity *= dd
                            if y:
                                self.y_velocity -= (g + self.y_offset * e) * m
                                self.y_offset += self.y_velocity * t
                                self.y_velocity *= dd
                            a -= t
                            if a < t:
                                break
                    if x:
                        bone.world_x += self.x_offset * self.mix * d.x
                    if y:
                        bone.world_y += self.y_offset * self.mix * d.y
                if rotate_or_shear or scale_x:
                    ca = math.atan2(bone.c, bone.a)
                    mr = 0.0
                    dx, dy = self.cx - bone.world_x, self.cy - bone.world_y
                    dx = min(qx, max(-qx, dx))
                    dy = min(qy, max(-qy, dy))
                    if rotate_or_shear:
                        mr = (d.rotate + d.shear_x) * self.mix
                        r = math.atan2(dy + self.ty, dx + self.tx) - ca - self.rotate_offset * mr
                        self.rotate_offset += (r - math.ceil(r / PI2 - 0.5) * PI2) * i
                        r = self.rotate_offset * mr + ca
                        c, s = math.cos(r), math.sin(r)
                        if scale_x:
                            r = length * math.hypot(bone.a, bone.c)
                            if r > 0:
                                self.scale_offset += (dx * c + dy * s) * i / r
                    else:
                        c, s = math.cos(ca), math.sin(ca)
                        r = length * math.hypot(bone.a, bone.c)
                        if r > 0:
                            self.scale_offset += (dx * c + dy * s) * i / r
                    a = self.remaining
                    if a >= t:
                        if dd == -1:
                            dd = self.damping ** (60 * t)
                        m = self.mass_inverse * t
                        e = self.strength
                        w = self.wind
                        g = self.gravity
                        h = length / f
                        while True:
                            a -= t
                            if scale_x:
                                self.scale_velocity += (w * c - g * s - self.scale_offset * e) * m
                                self.scale_offset += self.scale_velocity * t
                                self.scale_velocity *= dd
                            if rotate_or_shear:
                                self.rotate_velocity -= ((w * s + g * c) * h + self.rotate_offset * e) * m
                                self.rotate_offset += self.rotate_velocity * t
                                self.rotate_velocity *= dd
                                if a < t:
                                    break
                                r = self.rotate_offset * mr + ca
                                c, s = math.cos(r), math.sin(r)
                            elif a < t:
                                break
                    self.remaining = a
            self.cx, self.cy = bone.world_x, bone.world_y
        elif physics == 'pose':
            if x:
                bone.world_x += self.x_offset * self.mix * d.x
            if y:
                bone.world_y += self.y_offset * self.mix * d.y

        if rotate_or_shear:
            o = self.rotate_offset * self.mix
            if d.shear_x > 0:
                r = 0.0
                if d.rotate > 0:
                    r = o * d.rotate
                    s, c = math.sin(r), math.cos(r)
                    a = bone.b
                    bone.b = c * a - s * bone.d
                    bone.d = s * a + c * bone.d
                r += o * d.shear_x
                s, c = math.sin(r), math.cos(r)
                a = bone.a
                bone.a = c * a - s * bone.c
                bone.c = s * a + c * bone.c
            else:
                o *= d.rotate
                s, c = math.sin(o), math.cos(o)
                a = bone.a
                bone.a = c * a - s * bone.c
                bone.c = s * a + c * bone.c
                a = bone.b
                bone.b = c * a - s * bone.d
                bone.d = s * a + c * bone.d
        if scale_x:
            s = 1 + self.scale_offset * self.mix * d.scale_x
            bone.a *= s
            bone.c *= s
        if physics != 'pose':
            self.tx = length * bone.a
            self.ty = length * bone.c
        bone.update_applied()


class Skeleton(_Skeleton38):
    """4.2 skeleton; inherits the mesh/deform/vertices machinery from the 3.8 class."""

    is42 = True

    def __init__(self, data, regions):
        self.data = data
        self.time = 0.0
        self.x = self.y = 0.0
        self.scale_x = self.scale_y = 1.0
        self.bones = []
        for bd in data.bones:
            parent = self.bones[bd.parent.index] if bd.parent else None
            b = Bone(bd, parent, self)
            if parent:
                parent.children.append(b)
            self.bones.append(b)
        self.slots = [Slot(sd, self.bones[sd.bone.index]) for sd in data.slots]
        self.ik = [IkConstraint(c, self) for c in data.ik]
        self.transform = [TransformConstraint(c, self) for c in data.transform]
        self.path = []
        self.physics = [PhysicsConstraint(c, self) for c in data.physics]
        self.skin = data.skins[0]
        self.draw_order = list(range(len(self.slots)))
        self.post_pose = []
        self._dt = 0.0
        self._physics = 'update'
        self._sort()
        self._build_mesh(regions)
        self.set_to_setup()

    # ---- update order (Skeleton.updateCache)

    def _sort(self):
        for b in self.bones:
            b.sorted = b.data.skin_required
            b.active = not b.sorted
        if self.skin is not None:
            for bd in self.skin['bones']:
                b = self.bones[bd.index]
                while b is not None:
                    b.sorted = False
                    b.active = True
                    b = b.parent
        cache = []
        n = len(self.ik) + len(self.transform) + len(self.path) + len(self.physics)
        for i in range(n):
            done = False
            for c in self.ik:
                if c.data.order == i:
                    self._sort_ik(c, cache)
                    done = True
                    break
            if done:
                continue
            for c in self.transform:
                if c.data.order == i:
                    self._sort_transform(c, cache)
                    done = True
                    break
            if done:
                continue
            for c in self.path:
                if c.data.order == i:
                    done = True
                    break
            if done:
                continue
            for c in self.physics:
                if c.data.order == i:
                    self._sort_physics(c, cache)
                    done = True
                    break
        for b in self.bones:
            self._sort_bone(b, cache)
        self.cache = cache

    def _sort_bone(self, b, cache):
        if b.sorted:
            return
        if b.parent is not None:
            self._sort_bone(b.parent, cache)
        b.sorted = True
        cache.append(b)

    def _sort_reset(self, bones):
        for b in bones:
            if not b.active:
                continue
            if b.sorted:
                self._sort_reset(b.children)
            b.sorted = False

    def _constraint_active(self, c):
        req = c.data.skin_required
        return (not req) or c.data in self.skin['constraints']

    def _sort_ik(self, c, cache):
        c.active = c.target.active and self._constraint_active(c)
        if not c.active:
            return
        self._sort_bone(c.target, cache)
        parent = c.bones[0]
        self._sort_bone(parent, cache)
        if len(c.bones) == 1:
            cache.append(c)
            self._sort_reset(parent.children)
        else:
            child = c.bones[-1]
            self._sort_bone(child, cache)
            cache.append(c)
            self._sort_reset(parent.children)
            child.sorted = True

    def _sort_transform(self, c, cache):
        c.active = c.target.active and self._constraint_active(c)
        if not c.active:
            return
        self._sort_bone(c.target, cache)
        for b in c.bones:
            if c.data.local:
                self._sort_bone(b.parent, cache)
                self._sort_bone(b, cache)
            else:
                self._sort_bone(b, cache)
        cache.append(c)
        for b in c.bones:
            self._sort_reset(b.children)
        for b in c.bones:
            b.sorted = True

    def _sort_physics(self, c, cache):
        c.active = c.bone.active and self._constraint_active(c)
        if not c.active:
            return
        self._sort_bone(c.bone, cache)
        cache.append(c)
        self._sort_reset(c.bone.children)
        c.bone.sorted = True

    def set_to_setup(self):
        for b in self.bones:
            b.set_to_setup()
        for c in self.ik + self.transform + self.path:
            c.reset()
        for c in self.physics:
            c.reset_params()
        self.slots_to_setup()

    def slots_to_setup(self):
        self.draw_order = list(range(len(self.slots)))
        for s in self.slots:
            s.color = list(s.data.color)
            s.dark = list(s.data.dark) if s.data.dark is not None else None
            s.sequence_index = -1
            self.set_attachment(s, s.data.attachment)

    def set_attachment(self, slot, name):
        att = None if name is None else self.skin['attachments'].get(slot.index, {}).get(name)
        if att is not slot.attachment:
            slot.attachment = att
            slot.sequence_index = -1

    def update_world(self, dt=None):
        """Advances skeleton time and updates bones/constraints in the cache order (Skeleton.UpdateWorldTransform)."""
        if dt is None:
            dt = self._dt
            self._dt = 0.0
        self.time += dt
        for b in self.bones:
            b.ax, b.ay, b.arotation = b.x, b.y, b.rotation
            b.ascale_x, b.ascale_y, b.ashear_x, b.ashear_y = b.scale_x, b.scale_y, b.shear_x, b.shear_y
        physics = self._physics
        for item in self.cache:
            item.update(physics)
        for f in self.post_pose:
            f(self)


# --------------------------------------------------------------------------- applying animations

def _relative(time, alpha, setup, current, base, value):
    """CurveTimeline1.GetRelativeValue for MixBlend.Setup (setup=True) or First."""
    if value is None:
        if setup:
            return base
        return current + (base - current) * alpha
    if setup:
        return base + value * alpha
    value += base - current
    return current + value * alpha


def _absolute(time, alpha, setup, current, base, value):
    """CurveTimeline1.GetAbsoluteValue."""
    if value is None:
        if setup:
            return base
        return current + (base - current) * alpha
    if setup:
        return base + (value - base) * alpha
    return current + (value - current) * alpha


def _scale_value(time, alpha, setup, current, base, value):
    """CurveTimeline1.GetScaleValue (MixDirection.In)."""
    if value is None:
        if setup:
            return base
        return current + (base - current) * alpha
    value *= base
    if alpha == 1:
        return value
    sign = 1 if value >= 0 else -1
    if setup:
        s = abs(base) * sign
        return s + (value - s) * alpha
    s = abs(current) * sign
    return s + (value - s) * alpha


def apply_timeline(tl, skel, time, alpha, setup, events=None, last_time=-1.0):
    kind = tl.kind
    times = tl.times
    if kind == 'event':
        if events is not None:
            for t, v in zip(times, tl.values):
                if last_time < t <= time or (last_time > time and (t > last_time or t <= time)):
                    events.append(v)
        return
    if kind == 'physicsreset':
        if setup:
            return
        for t in times:
            if last_time < t <= time:
                _physics_reset(skel, tl.target)
        return
    if not times:
        return
    value = tl.sample(time)
    if value is None and not setup and kind != 'attachment':
        return                                  # MixBlend.First before the first frame: keep the pose
    # (an attachment key with no name is a real value, "switch the slot off": the attachment branch tells it from
    # "before the first key" itself)
    if kind == 'rotate':
        b = skel.bones[tl.target]
        if b.active:
            b.rotation = _relative(time, alpha, setup, b.rotation, b.data.rotation, value)
    elif kind in ('translatex', 'translatey', 'translate'):
        b = skel.bones[tl.target]
        if not b.active:
            return
        axis = tl.axis
        if kind == 'translate' and axis in (0, 1):
            v = value
            cur = b.x if axis == 0 else b.y
            base = b.data.x if axis == 0 else b.data.y
            nv = _relative(time, alpha, setup, cur, base, v)
            if axis == 0:
                b.x = nv
            else:
                b.y = nv
        elif value is not None or setup:
            vx, vy = value if value is not None else (None, None)
            nx = _relative(time, alpha, setup, b.x, b.data.x, vx)
            ny = _relative(time, alpha, setup, b.y, b.data.y, vy)
            b.x, b.y = nx, ny
    elif kind in ('scale', 'shear'):
        b = skel.bones[tl.target]
        if not b.active:
            return
        axis = tl.axis
        fn = _scale_value if kind == 'scale' else _relative
        if axis in (0, 1):
            v = value
            if kind == 'scale':
                sx, sy = b.scale_x, b.scale_y
                dsx, dsy = b.data.scale_x, b.data.scale_y
            else:
                sx, sy = b.shear_x, b.shear_y
                dsx, dsy = b.data.shear_x, b.data.shear_y
            cur = sx if axis == 0 else sy
            base = dsx if axis == 0 else dsy
            nv = fn(time, alpha, setup, cur, base, v)
            if kind == 'scale':
                if axis == 0:
                    b.scale_x = nv
                else:
                    b.scale_y = nv
            else:
                if axis == 0:
                    b.shear_x = nv
                else:
                    b.shear_y = nv
        elif value is not None or setup:
            vx, vy = value if value is not None else (None, None)
            if kind == 'scale':
                b.scale_x = fn(time, alpha, setup, b.scale_x, b.data.scale_x, vx)
                b.scale_y = fn(time, alpha, setup, b.scale_y, b.data.scale_y, vy)
            else:
                b.shear_x = fn(time, alpha, setup, b.shear_x, b.data.shear_x, vx)
                b.shear_y = fn(time, alpha, setup, b.shear_y, b.data.shear_y, vy)
    elif kind == 'inherit':
        b = skel.bones[tl.target]
        if not b.active:
            return
        if setup or (time >= times[0] and alpha >= 0.5):
            b.inherit = value if value is not None else b.data.mode
    elif kind == 'attachment':
        if setup or (alpha >= 0.5 and time >= times[0]):
            slot = skel.slots[tl.target]
            if slot.bone.active:
                if time < times[0]:                     # before the first key: the slot's own (setup) attachment
                    skel.set_attachment(slot, slot.data.attachment)
                else:                                   # a key with no name switches the slot OFF (it is not "back to setup")
                    skel.set_attachment(slot, value)
    elif kind in ('color', 'rgb', 'alpha', 'twocolor', 'rgb2'):
        _apply_color(tl, skel, time, alpha, setup, value)
    elif kind == 'deform':
        slot_index, att = tl.target
        slot = skel.slots[slot_index]
        if not slot.bone.active:
            return
        cur = slot.attachment
        if cur is None or (cur is not att and getattr(cur, 'deform_parent', None) is not att):
            return
        target = att if cur is att else cur
        view = skel.deform_view(target)
        if value is None:                        # before the first frame (MixBlend.Setup): no deform
            view[:] = skel.deform_base(target)
            return
        vals = value
        vals = vals.reshape(-1, 2)
        if att.bones is not None:                # weighted: offsets per influence, setup is zero
            base = skel.deform_base(target)
            cur_off = (view - base) if not setup else 0.0
            view[:] = base + cur_off + (vals - cur_off) * alpha
        else:
            base = skel.deform_base(target) if setup else view.copy()
            view[:] = base + (vals - base) * alpha
    elif kind == 'ik':
        c = skel.ik[tl.target]
        if not c.active:
            return
        if value is None:                        # before the first frame (MixBlend.Setup): the setup values
            d = c.data
            c.mix, c.softness, c.bend, c.compress, c.stretch = d.mix, d.softness, d.bend, d.compress, d.stretch
            return
        mix, soft, bend, compress, stretch = value
        if setup:
            c.mix = c.data.mix + (mix - c.data.mix) * alpha
            c.softness = c.data.softness + (soft - c.data.softness) * alpha
            if value is not None:
                c.bend, c.compress, c.stretch = bend, compress, stretch
        else:
            c.mix += (mix - c.mix) * alpha
            c.softness += (soft - c.softness) * alpha
            if value is not None:
                c.bend, c.compress, c.stretch = bend, compress, stretch
    elif kind == 'transform':
        c = skel.transform[tl.target]
        if not c.active:
            return
        d = c.data
        if value is None:                        # before the first frame (MixBlend.Setup): the setup mixes
            c.mix_rotate, c.mix_x, c.mix_y = d.mix_rotate, d.mix_x, d.mix_y
            c.mix_scale_x, c.mix_scale_y, c.mix_shear_y = d.mix_scale_x, d.mix_scale_y, d.mix_shear_y
            return
        vals = value
        base = (d.mix_rotate, d.mix_x, d.mix_y, d.mix_scale_x, d.mix_scale_y, d.mix_shear_y) if setup else \
            (c.mix_rotate, c.mix_x, c.mix_y, c.mix_scale_x, c.mix_scale_y, c.mix_shear_y)
        c.mix_rotate, c.mix_x, c.mix_y, c.mix_scale_x, c.mix_scale_y, c.mix_shear_y = \
            (b + (t - b) * alpha for b, t in zip(base, vals))
    elif kind in ('pathposition', 'pathspacing'):
        c = skel.path[tl.target]
        if not c.active:
            return
        cur = c.position if kind == 'pathposition' else c.spacing
        base = c.data.position if kind == 'pathposition' else c.data.spacing
        v = _absolute(time, alpha, setup, cur, base, value)
        if kind == 'pathposition':
            c.position = v
        else:
            c.spacing = v
    elif kind == 'pathmix':
        c = skel.path[tl.target]
        if not c.active:
            return
        d = c.data
        if value is None:                        # before the first frame (MixBlend.Setup): the setup mixes
            c.mix_rotate, c.mix_x, c.mix_y = d.mix_rotate, d.mix_x, d.mix_y
            return
        vals = value
        base = (d.mix_rotate, d.mix_x, d.mix_y) if setup else (c.mix_rotate, c.mix_x, c.mix_y)
        c.mix_rotate, c.mix_x, c.mix_y = (b + (t - b) * alpha for b, t in zip(base, vals))
    elif kind.startswith('physics') and kind != 'physicsreset':
        _apply_physics(tl, skel, time, alpha, setup, value)
    elif kind == 'draworder':
        if setup or alpha >= 0.5:
            order = value                        # None before the first frame: the setup order
            skel.draw_order = list(range(len(skel.slots))) if order is None else list(order)
    elif kind == 'sequence':
        if setup or (alpha >= 0.5 and value is not None):
            slot = skel.slots[tl.target]
            if slot.attachment is not None and value is not None:
                mode, index, delay = value
                count = slot.attachment.sequence.count if slot.attachment.sequence else 1
                slot.sequence_index = _sequence_index(mode, index, delay, time - times[_search(times, time)], count) \
                    if time >= times[0] else -1
                _apply_sequence(skel, slot)


def _sequence_index(mode, index, delay, elapsed, count):
    if mode == 0:                                # hold
        return index
    index += int(elapsed / delay + 0.0001)
    if mode == 1:                                # once
        return min(count - 1, index)
    if mode == 2:                                # loop
        return index % count
    if mode == 3:                                # pingpong
        n = (count << 1) - 2
        index = 0 if n == 0 else index % n
        return n - index if index >= count else index
    if mode == 4:                                # once reverse
        return max(count - 1 - index, 0)
    if mode == 5:                                # loop reverse
        return count - 1 - (index % count)
    if mode == 6:                                # pingpong reverse
        n = (count << 1) - 2
        index = 0 if n == 0 else index % n
        return n - index if index >= count else index
    return index


def _apply_sequence(skel, slot):
    """Switches a sequenced attachment's region (its setup index until a sequence timeline says otherwise)."""
    att = slot.attachment
    seq = getattr(att, 'sequence', None)
    if seq is None:
        return
    index = slot.sequence_index
    if index == -1:
        index = seq.setup_index
    if index >= seq.count:
        index = seq.count - 1
    att.region_index = index


def _physics_reset(skel, index):
    if index == -1:
        for c in skel.physics:
            if c.active:
                c.reset_state()
    elif 0 <= index < len(skel.physics):
        skel.physics[index].reset_state()


def _physics_get(c, kind):
    if kind == 'physicsinertia':
        return c.inertia
    if kind == 'physicsstrength':
        return c.strength
    if kind == 'physicsdamping':
        return c.damping
    if kind == 'physicsmass':
        return 1 / c.mass_inverse
    if kind == 'physicswind':
        return c.wind
    if kind == 'physicsgravity':
        return c.gravity
    return c.mix


def _physics_setup(c, kind):
    d = c.data
    if kind == 'physicsinertia':
        return d.inertia
    if kind == 'physicsstrength':
        return d.strength
    if kind == 'physicsdamping':
        return d.damping
    if kind == 'physicsmass':
        return 1 / d.mass_inverse
    if kind == 'physicswind':
        return d.wind
    if kind == 'physicsgravity':
        return d.gravity
    return d.mix


def _physics_set(c, kind, value):
    if kind == 'physicsinertia':
        c.inertia = value
    elif kind == 'physicsstrength':
        c.strength = value
    elif kind == 'physicsdamping':
        c.damping = value
    elif kind == 'physicsmass':
        c.mass_inverse = 1 / value
    elif kind == 'physicswind':
        c.wind = value
    elif kind == 'physicsgravity':
        c.gravity = value
    else:
        c.mix = value


def _physics_global(d, kind):
    if kind == 'physicsinertia':
        return d.inertia_global
    if kind == 'physicsstrength':
        return d.strength_global
    if kind == 'physicsdamping':
        return d.damping_global
    if kind == 'physicsmass':
        return d.mass_global
    if kind == 'physicswind':
        return d.wind_global
    if kind == 'physicsgravity':
        return d.gravity_global
    return d.mix_global


def _apply_physics(tl, skel, time, alpha, setup, value):
    kind, index = tl.kind, tl.target
    if index == -1:
        v = value if value is not None else 0.0
        for c in skel.physics:
            if c.active and _physics_global(c.data, kind):
                cur, base = _physics_get(c, kind), _physics_setup(c, kind)
                _physics_set(c, kind, _absolute(time, alpha, setup, cur, base, v))
    elif 0 <= index < len(skel.physics):
        c = skel.physics[index]
        if c.active:
            cur, base = _physics_get(c, kind), _physics_setup(c, kind)
            _physics_set(c, kind, _absolute(time, alpha, setup, cur, base, value))


def _apply_color(tl, skel, time, alpha, setup, value):
    slot = skel.slots[tl.target]
    if not slot.bone.active:
        return
    kind = tl.kind
    data = slot.data
    setup_c = list(data.color)
    setup_d = list(data.dark) if data.dark is not None else [0.0, 0.0, 0.0]
    base_c = setup_c if setup else slot.color
    base_d = setup_d if setup else (slot.dark or [0.0, 0.0, 0.0])
    if value is None:
        if setup:
            slot.color = list(setup_c)
            slot.dark = list(data.dark) if data.dark is not None else None
        else:
            slot.color = [a + (b - a) * alpha for a, b in zip(slot.color, setup_c)]
            if slot.dark is not None and data.dark is not None:
                slot.dark = [a + (b - a) * alpha for a, b in zip(slot.dark, setup_d)]
        return
    if kind == 'color':
        c, a = value[:4], None
    elif kind == 'rgb':
        c, a = value[:3], None
    elif kind == 'alpha':
        c, a = None, value
    elif kind == 'twocolor':
        c, a = value[:4], value[4:7]
    else:                                        # rgb2
        c, a = value[:3], value[3:6]
    if alpha == 1:
        if c is not None:
            slot.color[:len(c)] = c
        if a is not None:
            if kind in ('twocolor', 'rgb2'):
                slot.dark = list(a)
            else:
                slot.color[3] = a
        return
    if c is not None:
        for i in range(len(c)):
            slot.color[i] = base_c[i] + (c[i] - base_c[i]) * alpha
    if a is not None:
        if kind in ('twocolor', 'rgb2'):
            if slot.dark is None:
                slot.dark = list(a)
            else:
                for i in range(3):
                    slot.dark[i] = base_d[i] + (a[i] - base_d[i]) * alpha
        else:
            slot.color[3] = base_c[3] + (a - base_c[3]) * alpha
    for i in range(4):
        slot.color[i] = min(1.0, max(0.0, slot.color[i]))
    if slot.dark is not None:
        for i in range(3):
            slot.dark[i] = min(1.0, max(0.0, slot.dark[i]))


_BLENDED = ('rotate', 'translate', 'scale', 'shear', 'color', 'rgb', 'alpha', 'twocolor', 'rgb2',
            'transform', 'ik', 'pathposition', 'pathspacing', 'pathmix',
            'physicsinertia', 'physicsstrength', 'physicsdamping', 'physicsmass', 'physicswind',
            'physicsgravity', 'physicsmix')


def _key(tl):
    return (tl.kind, tl.target, getattr(tl, 'axis', 2))


def _get(skel, key, tl):
    kind, i, axis = key
    if kind == 'rotate':
        return skel.bones[i].rotation
    if kind in ('translate', 'scale', 'shear'):
        b = skel.bones[i]
        return {'translate': (b.x, b.y), 'scale': (b.scale_x, b.scale_y),
                'shear': (b.shear_x, b.shear_y)}[kind]
    if kind == 'color':
        return tuple(skel.slots[i].color)
    if kind == 'rgb':
        return tuple(skel.slots[i].color[:3])
    if kind == 'alpha':
        return skel.slots[i].color[3]
    if kind == 'twocolor':
        s = skel.slots[i]
        return tuple(s.color) + tuple(s.dark if s.dark is not None else (0.0, 0.0, 0.0))
    if kind == 'rgb2':
        s = skel.slots[i]
        return tuple(s.color[:3]) + tuple(s.dark if s.dark is not None else (0.0, 0.0, 0.0))
    if kind == 'transform':
        c = skel.transform[i]
        return (c.mix_rotate, c.mix_x, c.mix_y, c.mix_scale_x, c.mix_scale_y, c.mix_shear_y)
    if kind == 'ik':
        c = skel.ik[i]
        return (c.mix, c.softness)
    if kind in ('pathposition', 'pathspacing'):
        c = skel.path[i]
        return c.position if kind == 'pathposition' else c.spacing
    if kind == 'pathmix':
        c = skel.path[i]
        return (c.mix_rotate, c.mix_x, c.mix_y)
    if kind.startswith('physics'):
        return _physics_get(skel.physics[i], kind)
    raise KeyError(kind)


def _set(skel, key, tl, v):
    kind, i, axis = key
    if kind == 'rotate':
        skel.bones[i].rotation = v
    elif kind == 'translate':
        skel.bones[i].x, skel.bones[i].y = v
    elif kind == 'scale':
        skel.bones[i].scale_x, skel.bones[i].scale_y = v
    elif kind == 'shear':
        skel.bones[i].shear_x, skel.bones[i].shear_y = v
    elif kind == 'color':
        skel.slots[i].color = list(v)
    elif kind == 'rgb':
        skel.slots[i].color[:3] = v
    elif kind == 'alpha':
        skel.slots[i].color[3] = v
    elif kind == 'twocolor':
        skel.slots[i].color = list(v[:4])
        skel.slots[i].dark = list(v[4:7])
    elif kind == 'rgb2':
        skel.slots[i].color[:3] = v[:3]
        skel.slots[i].dark = list(v[3:6])
    elif kind == 'transform':
        c = skel.transform[i]
        c.mix_rotate, c.mix_x, c.mix_y, c.mix_scale_x, c.mix_scale_y, c.mix_shear_y = v
    elif kind == 'ik':
        skel.ik[i].mix, skel.ik[i].softness = v
    elif kind in ('pathposition', 'pathspacing'):
        if kind == 'pathposition':
            skel.path[i].position = v
        else:
            skel.path[i].spacing = v
    elif kind == 'pathmix':
        c = skel.path[i]
        c.mix_rotate, c.mix_x, c.mix_y = v
    elif kind.startswith('physics'):
        _physics_set(skel.physics[i], kind, v)


class AnimationState(_AnimationState38):
    """The app's crossfading state, applied with Spine 4.2 timeline semantics."""

    def update(self, dt):
        self.skel._dt = dt
        super().update(dt)

    def _pose_alone(self, skel, t, attachments, deform):
        if t.mix_from is not None:
            self._blend(skel, t.mix_from, t.mix_from.anim_time(t.mix_from.time), t, self._mix_of(t), None,
                        attachments, deform)
            return
        at = t.anim_time(t.time)
        for tl in t.anim.timelines:
            if tl.kind == 'event' or (tl.kind in ('attachment', 'draworder', 'sequence') and not attachments):
                continue
            apply_timeline(tl, skel, at, t.alpha * deform if tl.kind == 'deform' else t.alpha, False)

    def _blend(self, skel, f, ft, t, mix, events, attachments=True, deform=1.0):
        targets = {_key(tl): tl for tl in self._chain_timelines(f) + t.anim.timelines if tl.kind in _BLENDED}
        before = [_get(skel, k, tl) for k, tl in targets.items()]
        self._pose_alone(skel, f, attachments and mix < 0.5, deform * (1.0 - mix))
        old = [_get(skel, k, tl) for k, tl in targets.items()]
        for (k, tl), v in zip(targets.items(), before):
            _set(skel, k, tl, v)
        at = t.anim_time(t.time)
        last = t.anim_time(t.last) if t.last >= 0 else -1.0
        for tl in t.anim.timelines:
            if tl.kind == 'event':
                if events is not None:
                    apply_timeline(tl, skel, at, 1.0, False, events, last)
            elif tl.kind in ('attachment', 'draworder', 'sequence'):
                if mix >= 0.5 and attachments:
                    apply_timeline(tl, skel, at, 1.0, False)
            else:
                apply_timeline(tl, skel, at, t.alpha * mix * deform if tl.kind == 'deform' else t.alpha, False)
        for (k, tl), a in zip(targets.items(), old):
            b = _get(skel, k, tl)
            if k[0] == 'rotate':
                v = a + wrap180(b - a) * mix
            elif isinstance(a, tuple):
                v = tuple(x + (y - x) * mix for x, y in zip(a, b))
            else:
                v = a + (b - a) * mix
            _set(skel, k, tl, v)

    def apply(self):
        skel = self.skel
        skel.set_to_setup()
        skel.reset_deform()
        events = []
        lowest = min(self.tracks) if self.tracks else 0
        for index in sorted(self.tracks):
            t = self.tracks[index]
            first = index == lowest
            mix = 1.0
            if t.mix_from is not None:
                mix = min(1.0, t.mix_time / t.mix_duration) if t.mix_duration else 1.0
                if t.ease:
                    mix = mix * mix * (3.0 - 2.0 * mix)
                f = t.mix_from
                ft = f.anim_time(f.time)
                if not first:
                    self._blend(skel, f, ft, t, mix, events)
                    continue
                for tl in f.anim.timelines:
                    if tl.kind == 'event' or (tl.kind in ('attachment', 'draworder', 'sequence') and mix >= 0.5):
                        continue
                    apply_timeline(tl, skel, ft, f.alpha, False)
            at = t.anim_time(t.time)
            last = t.anim_time(t.last) if t.last >= 0 else -1.0
            alpha = t.alpha * mix
            for tl in t.anim.timelines:
                if tl.kind == 'event':
                    apply_timeline(tl, skel, at, 1.0, False, events, last)
                else:
                    apply_timeline(tl, skel, at, alpha, False)
        if self.on_event:
            for e in events:
                self.on_event(*e)
