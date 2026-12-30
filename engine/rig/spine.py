"""
Spine atlas and skeleton runtime facade in plain Python + numpy.

3.8 skeletons use the legacy parser below; 4.2 skeletons are dispatched to
spine42.py. The 4.2 implementation shares mesh, deform, and animation-state
machinery with the legacy runtime.
"""

import math
import re
import struct

import numpy as np

DEG = math.pi / 180.0


def cos_d(a):
    return math.cos(a * DEG)


def sin_d(a):
    return math.sin(a * DEG)


def wrap180(r):
    return r - (16384 - int(16384.499999999996 - r / 360.0)) * 360.0


# --------------------------------------------------------------------------- atlas

class Region:
    __slots__ = ('name', 'page', 'x', 'y', 'w', 'h', 'rotate', 'orig_w', 'orig_h', 'off_x', 'off_y',
                 'tex_w', 'tex_h')

    def uv(self, ru, rv):
        """Page UV (top-down) for a point (ru, rv) of the original, untrimmed image (top-down, 0..1).
        rotate is the packing rotation in degrees (the official runtimes' updateRegion)."""
        u0, v0 = self.x / self.tex_w, self.y / self.tex_h
        ow, oh, tw, th = self.orig_w, self.orig_h, self.tex_w, self.tex_h
        if self.rotate == 90:            # page footprint is (h, w)
            u = u0 - (oh - self.off_y - self.h) / tw + rv * oh / tw
            v = v0 - (ow - self.off_x - self.w) / th + (1.0 - ru) * ow / th
        elif self.rotate == 180:
            u = u0 - (ow - self.off_x - self.w) / tw + (1.0 - ru) * ow / tw
            v = v0 - self.off_y / th + (1.0 - rv) * oh / th
        elif self.rotate == 270:
            u = u0 - self.off_y / tw + (1.0 - rv) * oh / tw
            v = v0 - self.off_x / th + ru * ow / th
        else:
            u = u0 - self.off_x / tw + ru * ow / tw
            v = v0 - (oh - self.off_y - self.h) / th + rv * oh / th
        return u, v


def load_atlas(path):
    """Returns ([page file names], {region name: Region}).  Reads both atlas styles: the
    3.8 fields (xy/size/orig/offset) and the 4.x fields (bounds/offsets, rotate degrees,
    page scale which the official runtimes ignore)."""
    with open(path, encoding='utf-8') as f:
        text = f.read()
    if text.lstrip('\ufeff \t\r\n').startswith('{'):          # DragonBones' _tex.json
        from . import dragonbones
        return dragonbones.load_atlas(path)
    return parse_atlas([ln.rstrip('\n') for ln in text.split('\n')])


def parse_atlas(lines):
    """load_atlas for text that is already in memory (the DragonBones converter builds one)."""
    pages, regions = [], {}
    page = size = None
    region = None
    for ln in list(lines) + ['']:
        s = ln.strip()
        if not s:                                     # a blank line ends a page (both formats)
            page = region = None
            continue
        if ':' in s:
            key, val = (t.strip() for t in s.split(':', 1))
            vals = [v.strip() for v in val.split(',')]
            if region is None:                        # page field
                if key == 'size':
                    size = (int(vals[0]), int(vals[1]))
                continue
            if key == 'rotate':                       # 'true' (= 90), 'false' or degrees
                region.rotate = 90 if val == 'true' else 0 if val == 'false' else int(val) % 360
            elif key == 'xy':
                region.x, region.y = int(vals[0]), int(vals[1])
            elif key == 'size':
                region.w, region.h = int(vals[0]), int(vals[1])
            elif key == 'orig':
                region.orig_w, region.orig_h = int(vals[0]), int(vals[1])
            elif key == 'offset':
                region.off_x, region.off_y = int(vals[0]), int(vals[1])
            elif key == 'bounds':
                region.x, region.y = int(vals[0]), int(vals[1])
                region.w, region.h = int(vals[2]), int(vals[3])
            elif key == 'offsets':
                region.off_x, region.off_y = int(vals[0]), int(vals[1])
                region.orig_w, region.orig_h = int(vals[2]), int(vals[3])
            continue
        if page is None:                              # the page image name
            page = s
            pages.append(page)
            size = None
            region = None
            continue
        region = Region()
        region.name, region.page = s, len(pages) - 1
        region.rotate = 0
        region.off_x = region.off_y = 0
        region.orig_w = region.orig_h = 0
        region.tex_w, region.tex_h = size
        regions[region.name] = region
    for region in regions.values():                    # official: orig defaults to the packed size
        if region.orig_w == 0 and region.orig_h == 0:
            region.orig_w, region.orig_h = region.w, region.h
    return pages, regions


# --------------------------------------------------------------------------- data

class BoneData:
    def __init__(self, index, name, parent):
        self.index, self.name, self.parent = index, name, parent


class SlotData:
    def __init__(self, index, name, bone):
        self.index, self.name, self.bone = index, name, bone


class Attachment:
    """Region, mesh, linked mesh, clipping, bounding box, path or point."""
    def __init__(self, kind, name):
        self.kind, self.name = kind, name
        self.bones = None                # weighted: [count, b, b, ..., count, ...] spine layout
        self.vertices = None


class Reader:
    def __init__(self, data):
        self.d, self.p = data, 0
        self.strings = []

    def byte(self):
        v = self.d[self.p]
        self.p += 1
        return v

    def sbyte(self):
        v = self.byte()
        return v - 256 if v > 127 else v

    def bool(self):
        return self.byte() != 0

    def short(self):
        v = struct.unpack_from('>h', self.d, self.p)[0]
        self.p += 2
        return v

    def int32(self):
        v = struct.unpack_from('>i', self.d, self.p)[0]
        self.p += 4
        return v

    def varint(self, positive=True):
        result, shift = 0, 0
        while True:
            b = self.byte()
            result |= (b & 0x7F) << shift
            if not b & 0x80 or shift >= 28:
                break
            shift += 7
        result &= 0xFFFFFFFF
        if not positive:
            result = (result >> 1) ^ -(result & 1)
        elif result & 0x80000000:
            result -= 1 << 32
        return result

    def float(self):
        v = struct.unpack_from('>f', self.d, self.p)[0]
        self.p += 4
        return v

    def floats(self, n):
        v = np.frombuffer(self.d, '>f4', n, self.p).astype(np.float64)
        self.p += 4 * n
        return v

    def string(self):
        n = self.varint()
        if n == 0:
            return None
        s = self.d[self.p:self.p + n - 1].decode('utf-8')
        self.p += n - 1
        return s

    legacy = False                                   # Spine 3.7 and older: no shared string table, names are written in place

    def ref(self):
        if self.legacy:
            return self.string()
        i = self.varint()
        return None if i == 0 else self.strings[i - 1]

    def color(self):
        v = self.int32() & 0xFFFFFFFF
        return ((v >> 24) / 255.0, ((v >> 16) & 255) / 255.0, ((v >> 8) & 255) / 255.0, (v & 255) / 255.0)


class _SkeletonData38:
    """Everything in a .skel file. Animations are lists of timeline tuples (see _read_animation)."""

    def __init__(self, path):
        r = Reader(open(path, 'rb').read())
        self.hash, self.version = r.string(), r.string()
        # 3.6 and 3.7 are read by the same code with their differences switched off (Esoteric's SkeletonBinary.java of each version):
        # 3.7: no shared string table, no skin_required, no IK softness, skins are (name, slots); 3.6: also no audio paths, no IK compress/stretch/uniform
        self.ver = tuple(int(x) for x in re.findall(r'\d+', self.version or '3.8')[:2])
        legacy = r.legacy = self.ver < (3, 8)
        has_audio = self.ver >= (3, 7)
        self.x, self.y = (r.float(), r.float()) if self.ver >= (3, 8) else (0.0, 0.0)      # (3.7 and older: no x, y)
        self.width, self.height = r.float(), r.float()
        nonessential = r.bool()
        if nonessential:
            self.fps = r.float()
            r.string()
            if has_audio:
                r.string()
        if not legacy:
            r.strings = [r.string() for _ in range(r.varint())]

        self.bones = []
        for i in range(r.varint()):
            name = r.string()
            parent = self.bones[r.varint()] if i else None
            b = BoneData(i, name, parent)
            b.rotation, b.x, b.y, b.scale_x, b.scale_y, b.shear_x, b.shear_y, b.length = (r.float() for _ in range(8))
            b.mode = r.varint()
            b.skin_required = False if legacy else r.bool()
            if nonessential:
                r.int32()
            self.bones.append(b)

        self.slots = []
        for i in range(r.varint()):
            s = SlotData(i, r.string(), self.bones[r.varint()])
            s.color = r.color()
            dark = r.int32()
            s.dark = None if dark == -1 else (((dark >> 16) & 255) / 255.0, ((dark >> 8) & 255) / 255.0, (dark & 255) / 255.0)
            s.attachment = r.ref()
            s.blend = r.varint()          # 0 normal, 1 additive, 2 multiply, 3 screen
            self.slots.append(s)

        self.ik = []
        for _ in range(r.varint()):
            c = type('IkData', (), {})()
            c.name, c.order = r.string(), r.varint()
            c.skin_required = False if legacy else r.bool()
            c.bones = [self.bones[r.varint()] for _ in range(r.varint())]
            c.target = self.bones[r.varint()]
            c.mix = r.float()
            c.softness = 0.0 if legacy else r.float()
            c.bend = r.sbyte()
            c.compress, c.stretch, c.uniform = (r.bool(), r.bool(), r.bool()) if has_audio else (False, False, False)
            self.ik.append(c)

        self.transform = []
        for _ in range(r.varint()):
            c = type('TransformData', (), {})()
            c.name, c.order = r.string(), r.varint()
            c.skin_required = False if legacy else r.bool()
            c.bones = [self.bones[r.varint()] for _ in range(r.varint())]
            c.target = self.bones[r.varint()]
            c.local, c.relative = r.bool(), r.bool()
            (c.off_rot, c.off_x, c.off_y, c.off_sx, c.off_sy, c.off_shy) = (r.float() for _ in range(6))
            c.rotate_mix, c.translate_mix, c.scale_mix, c.shear_mix = (r.float() for _ in range(4))
            self.transform.append(c)

        self.path = []
        for _ in range(r.varint()):
            c = type('PathData', (), {})()
            c.name, c.order = r.string(), r.varint()
            c.skin_required = False if legacy else r.bool()
            c.bones = [self.bones[r.varint()] for _ in range(r.varint())]
            c.target = self.slots[r.varint()]
            c.position_mode, c.spacing_mode, c.rotate_mode = r.varint(), r.varint(), r.varint()
            c.off_rot, c.position, c.spacing, c.rotate_mix, c.translate_mix = (r.float() for _ in range(5))
            self.path.append(c)

        self.skins = []
        default = self._read_skin(r, True, nonessential)
        if default is not None:
            self.skins.append(default)
        for _ in range(r.varint()):
            self.skins.append(self._read_skin(r, False, nonessential))
        for att, skin_name, parent_name in self._linked:
            skin = self.skins[0] if skin_name is None else next(s for s in self.skins if s['name'] == skin_name)
            parent = skin['attachments'][att.slot_index][parent_name]
            att.parent = parent
            att.bones, att.vertices = parent.bones, parent.vertices
            att.uvs, att.triangles, att.hull = parent.uvs, parent.triangles, parent.hull
            att.deform_parent = parent if att.inherit_deform else att

        self.events = []
        for _ in range(r.varint()):
            e = type('EventData', (), {})()
            e.name = r.ref()
            e.int, e.float, e.string = r.varint(False), r.float(), r.string()
            e.audio = r.string() if has_audio else None
            if e.audio is not None:
                e.volume, e.balance = r.float(), r.float()
            self.events.append(e)

        self.animations = {}
        for _ in range(r.varint()):
            name = r.string()
            self.animations[name] = self._read_animation(r, name)
        assert r.p == len(r.d), 'trailing bytes: skeleton format mismatch'

    # ---- skins / attachments

    def _read_skin(self, r, default, nonessential):
        skin = {'name': 'default', 'bones': [], 'constraints': [], 'attachments': {}}
        if default:
            count = r.varint()
            if count == 0:
                return None
        elif r.legacy:                                   # 3.7 and older: a name, then the slots
            skin['name'] = r.string()
            count = r.varint()
        else:
            skin['name'] = r.ref()
            skin['bones'] = [self.bones[r.varint()] for _ in range(r.varint())]
            skin['constraints'] += [self.ik[r.varint()] for _ in range(r.varint())]
            skin['constraints'] += [self.transform[r.varint()] for _ in range(r.varint())]
            skin['constraints'] += [self.path[r.varint()] for _ in range(r.varint())]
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

    def _read_vertices(self, r, n):
        if not r.bool():
            return None, r.floats(n * 2)
        bones, weights = [], []
        for _ in range(n):
            k = r.varint()
            bones.append(k)
            for _ in range(k):
                bones.append(r.varint())
                weights += (r.float(), r.float(), r.float())
        return bones, np.array(weights, dtype=np.float64)

    def _read_attachment(self, r, slot, key, nonessential):
        name = r.ref() or key
        kind = r.byte()
        if kind == 0:                    # region
            a = Attachment('region', name)
            a.path = r.ref() or name
            a.rotation, a.x, a.y, a.scale_x, a.scale_y, a.width, a.height = (r.float() for _ in range(7))
            a.color = r.color()
        elif kind == 1:                  # bounding box
            a = Attachment('bbox', name)
            n = r.varint()
            a.bones, a.vertices = self._read_vertices(r, n)
            if nonessential:
                r.int32()
        elif kind == 2:                  # mesh
            a = Attachment('mesh', name)
            a.path = r.ref() or name
            a.color = r.color()
            n = r.varint()
            a.uvs = r.floats(n * 2)
            a.triangles = np.array([r.short() & 0xFFFF for _ in range(r.varint())], dtype=np.int32)
            a.bones, a.vertices = self._read_vertices(r, n)
            a.hull = r.varint()
            if nonessential:
                [r.short() for _ in range(r.varint())]
                r.float()
                r.float()
            a.deform_parent = a
        elif kind == 3:                  # linked mesh
            a = Attachment('mesh', name)
            a.path = r.ref() or name
            a.color = r.color()
            skin, parent = r.ref(), r.ref()
            a.inherit_deform = r.bool()
            if nonessential:
                r.float()
                r.float()
            self._linked.append((a, skin, parent))
        elif kind == 4:                  # path
            a = Attachment('path', name)
            a.closed, a.constant_speed = r.bool(), r.bool()
            n = r.varint()
            a.bones, a.vertices = self._read_vertices(r, n)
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
            a.bones, a.vertices = self._read_vertices(r, n)
            if nonessential:
                r.int32()
        else:
            raise ValueError('unknown attachment type %d' % kind)
        a.slot_index = slot
        return a

    # ---- animations

    def _curves(self, r, n, i, curves):
        """Reads the curve after frame i (of n): curves[i] = None linear, 'stepped', or bezier tuple."""
        if i < n - 1:
            t = r.byte()
            if t == 1:
                curves[i] = 'stepped'
            elif t == 2:
                curves[i] = (r.float(), r.float(), r.float(), r.float())

    def _read_animation(self, r, name):
        timelines = []
        duration = 0.0

        for _ in range(r.varint()):                  # slot timelines
            slot = r.varint()
            for _ in range(r.varint()):
                kind, n = r.byte(), r.varint()
                times, values, curves = [], [], [None] * n
                for i in range(n):
                    times.append(r.float())
                    if kind == 0:
                        values.append(r.ref())
                    elif kind == 1:
                        values.append(r.color())
                        self._curves(r, n, i, curves)
                    else:
                        light = r.color()
                        dark = r.int32()
                        values.append(light + (((dark >> 16) & 255) / 255.0, ((dark >> 8) & 255) / 255.0, (dark & 255) / 255.0))
                        self._curves(r, n, i, curves)
                timelines.append((('attachment', 'color', 'twocolor')[kind], slot, times, values, curves))
                duration = max(duration, times[-1])

        for _ in range(r.varint()):                  # bone timelines
            bone = r.varint()
            for _ in range(r.varint()):
                kind, n = r.byte(), r.varint()
                times, values, curves = [], [], [None] * n
                for i in range(n):
                    times.append(r.float())
                    values.append(r.float() if kind == 0 else (r.float(), r.float()))
                    self._curves(r, n, i, curves)
                timelines.append((('rotate', 'translate', 'scale', 'shear')[kind], bone, times, values, curves))
                duration = max(duration, times[-1])

        for _ in range(r.varint()):                  # IK
            index, n = r.varint(), r.varint()
            times, values, curves = [], [], [None] * n
            for i in range(n):
                times.append(r.float())
                if self.ver >= (3, 8):
                    values.append((r.float(), r.float(), r.sbyte(), r.bool(), r.bool()))        # mix, softness, bend, compress, stretch
                elif self.ver >= (3, 7):
                    mix = r.float()
                    values.append((mix, 0.0, r.sbyte(), r.bool(), r.bool()))
                else:
                    mix = r.float()
                    values.append((mix, 0.0, r.sbyte(), False, False))
                self._curves(r, n, i, curves)
            timelines.append(('ik', index, times, values, curves))
            duration = max(duration, times[-1])

        for _ in range(r.varint()):                  # transform constraints
            index, n = r.varint(), r.varint()
            times, values, curves = [], [], [None] * n
            for i in range(n):
                times.append(r.float())
                values.append((r.float(), r.float(), r.float(), r.float()))
                self._curves(r, n, i, curves)
            timelines.append(('transform', index, times, values, curves))
            duration = max(duration, times[-1])

        for _ in range(r.varint()):                  # path constraints (parsed, not applied)
            r.varint()
            for _ in range(r.varint()):
                kind, n = r.byte(), r.varint()
                times = []
                for i in range(n):
                    times.append(r.float())
                    r.float()
                    if kind == 2:
                        r.float()
                    self._curves(r, n, i, [None] * n)
                duration = max(duration, times[-1])

        for _ in range(r.varint()):                  # deform
            skin = self.skins[r.varint()]
            for _ in range(r.varint()):
                slot = r.varint()
                for _ in range(r.varint()):
                    att = skin['attachments'][slot][r.ref()]
                    weighted = att.bones is not None
                    length = len(att.vertices) // 3 * 2 if weighted else len(att.vertices)
                    n = r.varint()
                    times, values, curves = [], [], [None] * n
                    for i in range(n):
                        times.append(r.float())
                        end = r.varint()
                        if end == 0:
                            deform = np.zeros(length) if weighted else att.vertices.copy()
                        else:
                            deform = np.zeros(length)
                            start = r.varint()
                            deform[start:start + end] = r.floats(end)
                            if not weighted:
                                deform += att.vertices
                        values.append(deform)
                        self._curves(r, n, i, curves)
                    timelines.append(('deform', (slot, att), times, np.array(values), curves))
                    duration = max(duration, times[-1])

        n = r.varint()                               # draw order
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
            timelines.append(('draworder', None, times, values, [None] * n))
            duration = max(duration, times[-1])

        n = r.varint()                               # events
        if n:
            times, values = [], []
            for _ in range(n):
                times.append(r.float())
                e = self.events[r.varint()]
                i, f = r.varint(False), r.float()
                s = r.string() if r.bool() else e.string
                if e.audio is not None:
                    r.float()
                    r.float()
                values.append((e.name, i, f, s, e.audio))
            timelines.append(('event', None, times, values, [None] * n))
            duration = max(duration, times[-1])

        return Animation(name, timelines, duration)


# --------------------------------------------------------------------------- animation

class Animation:
    def __init__(self, name, timelines, duration):
        self.name, self.duration = name, duration
        # Precompute the curves as dense arrays for fast lookups.
        self.timelines = [Timeline(*t) for t in timelines]


def _bezier_percent(curve, p):
    """y of a cubic bezier (0,0)-(cx1,cy1)-(cx2,cy2)-(1,1) at x = p."""
    cx1, cy1, cx2, cy2 = curve
    lo, hi = 0.0, 1.0
    t = p
    for _ in range(12):                              # Newton with bisection fallback
        x = ((1 - t) * (1 - t) * 3 * cx1 + (1 - t) * 3 * t * cx2 + t * t) * t
        if abs(x - p) < 1e-5:
            break
        if x < p:
            lo = t
        else:
            hi = t
        dx = 3 * (1 - t) * (1 - t) * cx1 + 6 * (1 - t) * t * (cx2 - cx1) + 3 * t * t * (1 - cx2)
        t2 = t - (x - p) / dx if abs(dx) > 1e-6 else -1
        t = t2 if lo < t2 < hi else (lo + hi) * 0.5
    return ((1 - t) * (1 - t) * 3 * cy1 + (1 - t) * 3 * t * cy2 + t * t) * t


class Timeline:
    __slots__ = ('kind', 'target', 'times', 'values', 'curves')

    def __init__(self, kind, target, times, values, curves):
        self.kind, self.target, self.times, self.values, self.curves = kind, target, times, values, curves

    def frame(self, t):
        """(i, percent) for interpolating values[i] -> values[i+1], or (i, None) to hold values[i]."""
        times = self.times
        if t >= times[-1]:
            return len(times) - 1, None
        lo, hi = 0, len(times) - 1                  # last frame with time <= t
        while hi - lo > 1:
            mid = (lo + hi) >> 1
            if times[mid] <= t:
                lo = mid
            else:
                hi = mid
        c = self.curves[lo]
        if c == 'stepped':
            return lo, None
        p = (t - times[lo]) / (times[lo + 1] - times[lo])
        if c is not None:
            p = _bezier_percent(c, p)
        return lo, p


# --------------------------------------------------------------------------- runtime

class Bone:
    __slots__ = ('data', 'parent', 'children', 'x', 'y', 'rotation', 'scale_x', 'scale_y', 'shear_x', 'shear_y',
                 'ax', 'ay', 'arotation', 'ascale_x', 'ascale_y', 'ashear_x', 'ashear_y', 'applied_valid',
                 'a', 'b', 'c', 'd', 'world_x', 'world_y', 'sorted', 'active', 'index')

    def __init__(self, data, parent):
        self.data, self.parent, self.children = data, parent, []
        self.index = data.index
        self.a = self.d = 1.0
        self.b = self.c = self.world_x = self.world_y = 0.0
        self.active = True
        self.set_to_setup()
        self.ax, self.ay, self.arotation = self.x, self.y, self.rotation
        self.ascale_x, self.ascale_y, self.ashear_x, self.ashear_y = self.scale_x, self.scale_y, self.shear_x, self.shear_y
        self.applied_valid = True

    def set_to_setup(self):
        d = self.data
        self.x, self.y, self.rotation = d.x, d.y, d.rotation
        self.scale_x, self.scale_y, self.shear_x, self.shear_y = d.scale_x, d.scale_y, d.shear_x, d.shear_y

    def update(self):
        self.world(self.x, self.y, self.rotation, self.scale_x, self.scale_y, self.shear_x, self.shear_y)

    def world(self, x, y, rotation, sx, sy, shx, shy):
        self.ax, self.ay, self.arotation, self.ascale_x, self.ascale_y, self.ashear_x, self.ashear_y = x, y, rotation, sx, sy, shx, shy
        self.applied_valid = True
        p = self.parent
        if p is None:
            ry = rotation + 90 + shy
            self.a, self.b = cos_d(rotation + shx) * sx, cos_d(ry) * sy
            self.c, self.d = sin_d(rotation + shx) * sx, sin_d(ry) * sy
            self.world_x, self.world_y = x, y
            return
        pa, pb, pc, pd = p.a, p.b, p.c, p.d
        self.world_x = pa * x + pb * y + p.world_x
        self.world_y = pc * x + pd * y + p.world_y
        mode = self.data.mode
        if mode == 0:                                # normal
            ry = rotation + 90 + shy
            la, lb = cos_d(rotation + shx) * sx, cos_d(ry) * sy
            lc, ld = sin_d(rotation + shx) * sx, sin_d(ry) * sy
            self.a, self.b = pa * la + pb * lc, pa * lb + pb * ld
            self.c, self.d = pc * la + pd * lc, pc * lb + pd * ld
        elif mode == 1:                              # only translation
            ry = rotation + 90 + shy
            self.a, self.b = cos_d(rotation + shx) * sx, cos_d(ry) * sy
            self.c, self.d = sin_d(rotation + shx) * sx, sin_d(ry) * sy
        elif mode == 2:                              # no rotation or reflection
            s = pa * pa + pc * pc
            if s > 0.0001:
                s = abs(pa * pd - pb * pc) / s
                pb, pd = pc * s, pa * s
                prx = math.atan2(pc, pa) / DEG
            else:
                pa = pc = 0.0
                prx = 90 - math.atan2(pd, pb) / DEG
            rx, ry = rotation + shx - prx, rotation + shy - prx + 90
            la, lb = cos_d(rx) * sx, cos_d(ry) * sy
            lc, ld = sin_d(rx) * sx, sin_d(ry) * sy
            self.a, self.b = pa * la - pb * lc, pa * lb - pb * ld
            self.c, self.d = pc * la + pd * lc, pc * lb + pd * ld
        else:                                        # no scale (or reflection)
            co, si = cos_d(rotation), sin_d(rotation)
            za, zc = pa * co + pb * si, pc * co + pd * si
            s = math.hypot(za, zc)
            if s > 0.00001:
                s = 1 / s
            za, zc = za * s, zc * s
            s = math.hypot(za, zc)
            if mode == 3 and pa * pd - pb * pc < 0:
                s = -s
            r = math.pi / 2 + math.atan2(zc, za)
            zb, zd = math.cos(r) * s, math.sin(r) * s
            la, lb = cos_d(shx) * sx, cos_d(90 + shy) * sy
            lc, ld = sin_d(shx) * sx, sin_d(90 + shy) * sy
            self.a, self.b = za * la + zb * lc, za * lb + zb * ld
            self.c, self.d = zc * la + zd * lc, zc * lb + zd * ld

    def update_applied(self):
        self.applied_valid = True
        p = self.parent
        if p is None:
            self.ax, self.ay = self.world_x, self.world_y
            self.arotation = math.atan2(self.c, self.a) / DEG
            self.ascale_x, self.ascale_y = math.hypot(self.a, self.c), math.hypot(self.b, self.d)
            self.ashear_x = 0.0
            self.ashear_y = math.atan2(self.a * self.b + self.c * self.d, self.a * self.d - self.b * self.c) / DEG
            return
        pa, pb, pc, pd = p.a, p.b, p.c, p.d
        pid = 1 / (pa * pd - pb * pc)
        dx, dy = self.world_x - p.world_x, self.world_y - p.world_y
        self.ax = dx * pd * pid - dy * pb * pid
        self.ay = dy * pa * pid - dx * pc * pid
        ia, idd, ib, ic = pid * pd, pid * pa, pid * pb, pid * pc
        ra, rb = ia * self.a - ib * self.c, ia * self.b - ib * self.d
        rc, rd = idd * self.c - ic * self.a, idd * self.d - ic * self.b
        self.ashear_x = 0.0
        self.ascale_x = math.hypot(ra, rc)
        if self.ascale_x > 0.0001:
            det = ra * rd - rb * rc
            self.ascale_y = det / self.ascale_x
            self.ashear_y = math.atan2(ra * rb + rc * rd, det) / DEG
            self.arotation = math.atan2(rc, ra) / DEG
        else:
            self.ascale_x = 0.0
            self.ascale_y = math.hypot(rb, rd)
            self.ashear_y = 0.0
            self.arotation = 90 - math.atan2(rd, rb) / DEG

    def world_to_local(self, x, y):
        det = self.a * self.d - self.b * self.c
        x, y = x - self.world_x, y - self.world_y
        return (x * self.d - y * self.b) / det, (y * self.a - x * self.c) / det

    def local_to_world(self, x, y):
        return x * self.a + y * self.b + self.world_x, x * self.c + y * self.d + self.world_y


class Slot:
    __slots__ = ('data', 'bone', 'color', 'attachment', 'index')

    def __init__(self, data, bone):
        self.data, self.bone, self.index = data, bone, data.index
        self.color = list(data.color)
        self.attachment = None


class IkConstraint:
    def __init__(self, data, skel):
        self.data = data
        self.bones = [skel.bones[b.index] for b in data.bones]
        self.target = skel.bones[data.target.index]
        self.reset()

    def reset(self):
        d = self.data
        self.mix, self.softness, self.bend, self.compress, self.stretch = d.mix, d.softness, d.bend, d.compress, d.stretch

    def update(self):
        if self.mix == 0:
            return
        t = self.target
        if len(self.bones) == 1:
            ik1(self.bones[0], t.world_x, t.world_y, self.compress, self.stretch, self.data.uniform, self.mix)
        else:
            ik2(self.bones[0], self.bones[1], t.world_x, t.world_y, self.bend, self.stretch, self.softness, self.mix)


def ik1(bone, tx_, ty_, compress, stretch, uniform, alpha):
    if not bone.applied_valid:
        bone.update_applied()
    p = bone.parent
    pa, pb, pc, pd = p.a, p.b, p.c, p.d
    rot_ik = -bone.ashear_x - bone.arotation
    mode = bone.data.mode
    if mode == 1:
        tx, ty = tx_ - bone.world_x, ty_ - bone.world_y
    else:
        if mode == 2:
            s = abs(pa * pd - pb * pc) / (pa * pa + pc * pc)
            pb, pd = -pc * s, pa * s
            rot_ik += math.atan2(pc, pa) / DEG
        x, y = tx_ - p.world_x, ty_ - p.world_y
        d = pa * pd - pb * pc
        tx = (x * pd - y * pb) / d - bone.ax
        ty = (y * pa - x * pc) / d - bone.ay
    rot_ik += math.atan2(ty, tx) / DEG
    if bone.ascale_x < 0:
        rot_ik += 180
    if rot_ik > 180:
        rot_ik -= 360
    elif rot_ik < -180:
        rot_ik += 360
    sx, sy = bone.ascale_x, bone.ascale_y
    if compress or stretch:
        if mode in (3, 4):
            tx, ty = tx_ - bone.world_x, ty_ - bone.world_y
        b = bone.data.length * sx
        dd = math.hypot(tx, ty)
        if (compress and dd < b) or (stretch and dd > b and b > 0.0001):
            s = (dd / b - 1) * alpha + 1
            sx *= s
            if uniform:
                sy *= s
    bone.world(bone.ax, bone.ay, bone.arotation + rot_ik * alpha, sx, sy, bone.ashear_x, bone.ashear_y)


def ik2(parent, child, target_x, target_y, bend, stretch, softness, alpha):
    if alpha == 0:
        child.update()
        return
    if not parent.applied_valid:
        parent.update_applied()
    if not child.applied_valid:
        child.update_applied()
    px, py, psx, psy, csx = parent.ax, parent.ay, parent.ascale_x, parent.ascale_y, child.ascale_x
    sx = psx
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
    if not u:
        cy = 0.0
        cwx, cwy = a * cx + parent.world_x, c * cx + parent.world_y
    else:
        cy = child.ay
        cwx, cwy = a * cx + b * cy + parent.world_x, c * cx + d * cy + parent.world_y
    pp = parent.parent
    a, b, c, d = pp.a, pp.b, pp.c, pp.d
    idet = 1 / (a * d - b * c)
    x, y = cwx - pp.world_x, cwy - pp.world_y
    dx, dy = (x * d - y * b) * idet - px, (y * a - x * c) * idet - py
    l1, l2 = math.hypot(dx, dy), child.data.length * csx
    if l1 < 0.0001:
        ik1(parent, target_x, target_y, False, stretch, False, alpha)
        child.world(cx, cy, 0, child.ascale_x, child.ascale_y, child.ashear_x, child.ashear_y)
        return
    x, y = target_x - pp.world_x, target_y - pp.world_y
    tx, ty = (x * d - y * b) * idet - px, (y * a - x * c) * idet - py
    dd = tx * tx + ty * ty
    if softness != 0:
        softness *= psx * (csx + 1) / 2
        td = math.sqrt(dd)
        sd = td - l1 - l2 * psx + softness
        if sd > 0:
            p = min(1, sd / (softness * 2)) - 1
            p = (sd - softness * (1 - p * p)) / td
            tx -= p * tx
            ty -= p * ty
            dd = tx * tx + ty * ty
    done = False
    if u:
        l2 *= psx
        co = (dd - l1 * l1 - l2 * l2) / (2 * l1 * l2)
        if co < -1:
            co = -1
        elif co > 1:
            co = 1
            if stretch:
                sx *= (math.sqrt(dd) / (l1 + l2) - 1) * alpha + 1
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
        if d >= 0:
            q = math.sqrt(d)
            if c1 < 0:
                q = -q
            q = -(c1 + q) / 2
            r0, r1 = q / c2, c / q
            r = r0 if abs(r0) < abs(r1) else r1
            if r * r <= dd:
                y = math.sqrt(dd - r * r) * bend
                a1 = ta - math.atan2(y, r)
                a2 = math.atan2(y / psy, (r - l1) / psx)
                done = True
        if not done:
            min_a, min_x, min_y = math.pi, l1 - a, 0.0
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
            if dd <= (min_d + max_d) / 2:
                a1, a2 = ta - math.atan2(min_y * bend, min_x), min_a * bend
            else:
                a1, a2 = ta - math.atan2(max_y * bend, max_x), max_a * bend
    os = math.atan2(cy, cx) * s2
    rotation = parent.arotation
    a1 = (a1 - os) / DEG + os1 - rotation
    if a1 > 180:
        a1 -= 360
    elif a1 < -180:
        a1 += 360
    parent.world(px, py, rotation + a1 * alpha, sx, parent.ascale_y, 0, 0)
    rotation = child.arotation
    a2 = ((a2 + os) / DEG - child.ashear_x) * s2 + os2 - rotation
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
        self.reset()

    def reset(self):
        d = self.data
        self.rotate_mix, self.translate_mix, self.scale_mix, self.shear_mix = d.rotate_mix, d.translate_mix, d.scale_mix, d.shear_mix

    def update(self):
        if not (self.rotate_mix or self.translate_mix or self.scale_mix or self.shear_mix):
            return
        if self.data.local:
            self._relative_local() if self.data.relative else self._absolute_local()
        else:
            self._relative_world() if self.data.relative else self._absolute_world()

    def _world(self, relative):
        d, t = self.data, self.target
        rm, tm, sm, shm = self.rotate_mix, self.translate_mix, self.scale_mix, self.shear_mix
        ta, tb, tc, td = t.a, t.b, t.c, t.d
        refl = DEG if ta * td - tb * tc > 0 else -DEG
        off_rot, off_shy = d.off_rot * refl, d.off_shy * refl
        for bone in self.bones:
            if rm:
                a, b, c, dd = bone.a, bone.b, bone.c, bone.d
                r = math.atan2(tc, ta) + off_rot if relative else math.atan2(tc, ta) - math.atan2(c, a) + off_rot
                if r > math.pi:
                    r -= 2 * math.pi
                elif r < -math.pi:
                    r += 2 * math.pi
                r *= rm
                co, si = math.cos(r), math.sin(r)
                bone.a, bone.b = co * a - si * c, co * b - si * dd
                bone.c, bone.d = si * a + co * c, si * b + co * dd
            if tm:
                wx, wy = t.local_to_world(d.off_x, d.off_y)
                if relative:
                    bone.world_x += wx * tm
                    bone.world_y += wy * tm
                else:
                    bone.world_x += (wx - bone.world_x) * tm
                    bone.world_y += (wy - bone.world_y) * tm
            if sm > 0:
                if relative:
                    s = (math.hypot(ta, tc) - 1 + d.off_sx) * sm + 1
                    bone.a *= s
                    bone.c *= s
                    s = (math.hypot(tb, td) - 1 + d.off_sy) * sm + 1
                    bone.b *= s
                    bone.d *= s
                else:
                    s = math.hypot(bone.a, bone.c)
                    if s:
                        s = (s + (math.hypot(ta, tc) - s + d.off_sx) * sm) / s
                    bone.a *= s
                    bone.c *= s
                    s = math.hypot(bone.b, bone.d)
                    if s:
                        s = (s + (math.hypot(tb, td) - s + d.off_sy) * sm) / s
                    bone.b *= s
                    bone.d *= s
            if shm > 0:
                b, dd = bone.b, bone.d
                by = math.atan2(dd, b)
                if relative:
                    r = math.atan2(td, tb) - math.atan2(tc, ta)
                else:
                    r = math.atan2(td, tb) - math.atan2(tc, ta) - (by - math.atan2(bone.c, bone.a))
                if r > math.pi:
                    r -= 2 * math.pi
                elif r < -math.pi:
                    r += 2 * math.pi
                r = by + ((r - math.pi / 2 if relative else r) + off_shy) * shm
                s = math.hypot(b, dd)
                bone.b, bone.d = math.cos(r) * s, math.sin(r) * s
            bone.applied_valid = False

    def _absolute_world(self):
        self._world(False)

    def _relative_world(self):
        self._world(True)

    def _absolute_local(self):
        d, t = self.data, self.target
        if not t.applied_valid:
            t.update_applied()
        for bone in self.bones:
            if not bone.applied_valid:
                bone.update_applied()
            rotation = bone.arotation
            if self.rotate_mix:
                rotation += wrap180(t.arotation - rotation + d.off_rot) * self.rotate_mix
            x, y = bone.ax, bone.ay
            if self.translate_mix:
                x += (t.ax - x + d.off_x) * self.translate_mix
                y += (t.ay - y + d.off_y) * self.translate_mix
            sx, sy = bone.ascale_x, bone.ascale_y
            if self.scale_mix:
                if sx:
                    sx = (sx + (t.ascale_x - sx + d.off_sx) * self.scale_mix) / sx
                if sy:
                    sy = (sy + (t.ascale_y - sy + d.off_sy) * self.scale_mix) / sy
            shy = bone.ashear_y
            if self.shear_mix:
                shy += wrap180(t.ashear_y - shy + d.off_shy) * self.shear_mix
            bone.world(x, y, rotation, sx, sy, bone.ashear_x, shy)

    def _relative_local(self):
        d, t = self.data, self.target
        if not t.applied_valid:
            t.update_applied()
        for bone in self.bones:
            if not bone.applied_valid:
                bone.update_applied()
            rotation = bone.arotation + (t.arotation + d.off_rot) * self.rotate_mix
            x = bone.ax + (t.ax + d.off_x) * self.translate_mix
            y = bone.ay + (t.ay + d.off_y) * self.translate_mix
            sx = bone.ascale_x * (((t.ascale_x - 1 + d.off_sx) * self.scale_mix) + 1)
            sy = bone.ascale_y * (((t.ascale_y - 1 + d.off_sy) * self.scale_mix) + 1)
            shy = bone.ashear_y + (t.ashear_y + d.off_shy) * self.shear_mix
            bone.world(x, y, rotation, sx, sy, bone.ashear_x, shy)


class _Skeleton38:
    """Posed instance of SkeletonData. Call update_world() after posing, then vertices()."""

    def __init__(self, data, regions):
        self.data = data
        self.bones = []
        for bd in data.bones:
            parent = self.bones[bd.parent.index] if bd.parent else None
            b = Bone(bd, parent)
            if parent:
                parent.children.append(b)
            self.bones.append(b)
        self.slots = [Slot(sd, self.bones[sd.bone.index]) for sd in data.slots]
        self.ik = [IkConstraint(c, self) for c in data.ik]
        self.transform = [TransformConstraint(c, self) for c in data.transform]
        self.skin = data.skins[0]
        self.draw_order = list(range(len(self.slots)))
        self.post_pose = []                          # callables run after bones are posed (eg. physics)
        self._sort()
        self._build_mesh(regions)
        self.set_to_setup()

    # ---- update order (Skeleton.updateCache)

    def _sort(self):
        cache, reset = [], []
        for b in self.bones:
            b.sorted = False

        def sort_bone(b):
            if b.sorted:
                return
            if b.parent:
                sort_bone(b.parent)
            b.sorted = True
            cache.append(b)

        def sort_reset(bones):
            for b in bones:
                if b.sorted:
                    sort_reset(b.children)
                b.sorted = False

        constraints = [(c.data.order, 'ik', c) for c in self.ik] + [(c.data.order, 'tc', c) for c in self.transform]
        for _, kind, c in sorted(constraints, key=lambda t: t[0]):
            if c.data.skin_required:
                continue                             # not in the default skin
            sort_bone(c.target)
            if kind == 'ik':
                parent = c.bones[0]
                sort_bone(parent)
                if len(c.bones) > 1 and c.bones[-1] not in cache:
                    reset.append(c.bones[-1])
                cache.append(c)
                sort_reset(parent.children)
                c.bones[-1].sorted = True
            else:
                for b in c.bones:
                    if c.data.local:
                        sort_bone(b.parent)
                        if b not in cache:
                            reset.append(b)
                    else:
                        sort_bone(b)
                cache.append(c)
                for b in c.bones:
                    sort_reset(b.children)
                for b in c.bones:
                    b.sorted = True
        for b in self.bones:
            sort_bone(b)
        self.cache, self.cache_reset = cache, reset

    def set_to_setup(self):
        for b in self.bones:
            b.set_to_setup()
        for c in self.ik + self.transform:
            c.reset()
        self.slots_to_setup()

    def slots_to_setup(self):
        self.draw_order = list(range(len(self.slots)))
        for s in self.slots:
            s.color = list(s.data.color)
            self.set_attachment(s, s.data.attachment)

    def set_attachment(self, slot, name):
        att = None if name is None else self.skin['attachments'].get(slot.index, {}).get(name)
        if att is not slot.attachment:
            slot.attachment = att

    def find_bone(self, name):
        return next((b for b in self.bones if b.data.name == name), None)

    def find_slot(self, name):
        return next((s for s in self.slots if s.data.name == name), None)

    def update_world(self):
        for b in self.cache_reset:
            b.ax, b.ay, b.arotation = b.x, b.y, b.rotation
            b.ascale_x, b.ascale_y, b.ashear_x, b.ashear_y = b.scale_x, b.scale_y, b.shear_x, b.shear_y
            b.applied_valid = True
        for item in self.cache:
            item.update()
        for f in self.post_pose:
            f(self)

    # ---- geometry: every attachment in one skinned vertex array

    def _build_mesh(self, regions):
        """Each drawable attachment gets a range of a global vertex array. Every vertex is a weighted sum
        of bone-local points ("influences"); region and unweighted meshes have one influence (their
        slot's bone). Deforms edit the influence points, then all vertices are skinned at once."""
        inf_vertex, inf_bone, inf_xy, inf_w = [], [], [], []
        uvs, pages, tris = [], [], {}
        self.ranges = {}                             # attachment -> (first vertex, count, first influence, count)
        nv = 0
        for slot_index, entries in sorted(self.skin['attachments'].items()):
            slot_bone = self.data.slots[slot_index].bone.index
            for att in entries.values():
                if att.kind not in ('region', 'mesh', 'clipping'):
                    continue
                first_inf = len(inf_vertex)
                if att.kind == 'region':
                    reg = regions[att.path]
                    w, h = att.width, att.height
                    # trimmed quad, in original-image units (y up from the bottom)
                    x0 = reg.off_x / reg.orig_w
                    x1 = (reg.off_x + reg.w) / reg.orig_w
                    y0 = reg.off_y / reg.orig_h
                    y1 = (reg.off_y + reg.h) / reg.orig_h
                    corners = [(x0, y0), (x0, y1), (x1, y1), (x1, y0)]       # BL UL UR BR
                    co, si = cos_d(att.rotation), sin_d(att.rotation)
                    for fx, fy in corners:
                        lx = (fx - 0.5) * w * att.scale_x
                        ly = (fy - 0.5) * h * att.scale_y
                        inf_xy.append((lx * co - ly * si + att.x, lx * si + ly * co + att.y))
                        inf_vertex.append(nv + len(inf_vertex) - first_inf)
                        inf_bone.append(slot_bone)
                        inf_w.append(1.0)
                        uvs.append(reg.uv(fx, 1.0 - fy))
                        pages.append(reg.page)
                    count = 4
                    tris[att] = np.array([0, 1, 2, 2, 3, 0], dtype=np.int32) + nv
                else:
                    if att.kind == 'mesh':
                        count = len(att.uvs) // 2
                    elif att.bones is None:
                        count = len(att.vertices) // 2
                    else:                            # weighted clipping polygon: walk the bone counts
                        count, vi = 0, 0
                        while vi < len(att.bones):
                            vi += att.bones[vi] + 1
                            count += 1
                    if att.bones is None:
                        v = att.vertices.reshape(-1, 2)
                        for k in range(count):
                            inf_vertex.append(nv + k)
                            inf_bone.append(slot_bone)
                            inf_xy.append(tuple(v[k]))
                            inf_w.append(1.0)
                    else:
                        vi = wi = 0
                        bones, wts = att.bones, att.vertices
                        for k in range(count):
                            n = bones[vi]
                            vi += 1
                            for _ in range(n):
                                inf_vertex.append(nv + k)
                                inf_bone.append(bones[vi])
                                inf_xy.append((wts[wi], wts[wi + 1]))
                                inf_w.append(wts[wi + 2])
                                vi += 1
                                wi += 3
                    if att.kind == 'mesh':
                        reg = regions[att.path]
                        ruv = att.uvs.reshape(-1, 2)
                        for k in range(count):
                            uvs.append(reg.uv(ruv[k, 0], ruv[k, 1]))
                            pages.append(reg.page)
                        tris[att] = att.triangles + nv
                    else:                            # clipping polygon: positions only
                        uvs += [(0.0, 0.0)] * count
                        pages += [0] * count
                        tris[att] = None
                self.ranges[att] = (nv, count, first_inf, len(inf_vertex) - first_inf)
                nv += count
        self.vertex_count = nv
        self.inf_vertex = np.array(inf_vertex, dtype=np.int64)
        self.inf_bone = np.array(inf_bone, dtype=np.int64)
        self.inf_base = np.array(inf_xy, dtype=np.float64)
        self.inf_xy = self.inf_base.copy()
        self.inf_w = np.array(inf_w, dtype=np.float64)
        self.uvs = np.array(uvs, dtype=np.float32)
        self.pages = np.array(pages, dtype=np.float32)
        self.triangles = tris

    def reset_deform(self):
        self.inf_xy[:] = self.inf_base

    def deform_view(self, att):
        """Writable (n, 2) view of the attachment's influence points: weighted meshes per influence,
        unweighted ones per vertex (same layout as spine's deform arrays)."""
        fi, ni = self.ranges[att][2:]
        return self.inf_xy[fi:fi + ni]

    def deform_base(self, att):
        fi, ni = self.ranges[att][2:]
        return self.inf_base[fi:fi + ni]

    def vertices(self):
        """World positions (vertex_count, 2) of every attachment vertex, posed and deformed."""
        bones = self.bones
        m = np.array([(b.a, b.b, b.c, b.d, b.world_x, b.world_y) for b in bones], dtype=np.float64)
        mb = m[self.inf_bone]
        x, y = self.inf_xy[:, 0], self.inf_xy[:, 1]
        wx = (x * mb[:, 0] + y * mb[:, 1] + mb[:, 4]) * self.inf_w
        wy = (x * mb[:, 2] + y * mb[:, 3] + mb[:, 5]) * self.inf_w
        out = np.empty((self.vertex_count, 2), dtype=np.float32)
        out[:, 0] = np.bincount(self.inf_vertex, wx, self.vertex_count)
        out[:, 1] = np.bincount(self.inf_vertex, wy, self.vertex_count)
        return out


# --------------------------------------------------------------------------- applying animations

def apply_timeline(tl, skel, time, alpha, setup, events=None, last_time=-1.0):
    """Pose skel from one timeline at `time`. alpha mixes from the current pose (setup=False) or from the
    setup pose (setup=True: Spine's MixBlend.setup/first)."""
    kind = tl.kind
    times = tl.times
    if kind == 'event':
        if events is not None:
            for t, v in zip(times, tl.values):
                if last_time < t <= time or (last_time > time and (t > last_time or t <= time)):
                    events.append(v)
        return
    if time < times[0]:
        if setup:                                    # before the first key: setup pose
            _to_setup(tl, skel, alpha)
        return
    i, p = tl.frame(time)
    v = tl.values
    if kind == 'rotate':
        bone = skel.bones[tl.target]
        r = v[i] if p is None else v[i] + wrap180(v[i + 1] - v[i]) * p
        base = bone.data.rotation
        if setup:
            bone.rotation = base + wrap180(r) * alpha
        else:
            r = base + r - bone.rotation
            bone.rotation += wrap180(r) * alpha
    elif kind in ('translate', 'scale', 'shear'):
        bone = skel.bones[tl.target]
        x, y = v[i]
        if p is not None:
            x += (v[i + 1][0] - x) * p
            y += (v[i + 1][1] - y) * p
        d = bone.data
        if kind == 'translate':
            tx, ty = d.x + x, d.y + y
            if setup:
                bone.x, bone.y = d.x + (tx - d.x) * alpha, d.y + (ty - d.y) * alpha
            else:
                bone.x += (tx - bone.x) * alpha
                bone.y += (ty - bone.y) * alpha
        elif kind == 'scale':
            tx, ty = x * d.scale_x, y * d.scale_y
            if alpha == 1:
                bone.scale_x, bone.scale_y = tx, ty
            else:
                bx, by = (d.scale_x, d.scale_y) if setup else (bone.scale_x, bone.scale_y)
                bone.scale_x, bone.scale_y = bx + (tx - bx) * alpha, by + (ty - by) * alpha
        else:
            tx, ty = d.shear_x + x, d.shear_y + y
            bx, by = (d.shear_x, d.shear_y) if setup else (bone.shear_x, bone.shear_y)
            bone.shear_x, bone.shear_y = bx + (tx - bx) * alpha, by + (ty - by) * alpha
    elif kind == 'attachment':
        if alpha >= 0.5 or setup:                    # attachments switch, they don't blend
            slot = skel.slots[tl.target]
            skel.set_attachment(slot, v[i])
    elif kind in ('color', 'twocolor'):
        slot = skel.slots[tl.target]
        c = v[i][:4]
        if p is not None:
            c = tuple(a + (b - a) * p for a, b in zip(c, v[i + 1][:4]))
        if alpha == 1:
            slot.color = list(c)
        else:
            base = slot.data.color if setup else slot.color
            slot.color = [a + (b - a) * alpha for a, b in zip(base, c)]
    elif kind == 'deform':
        slot_index, att = tl.target
        slot = skel.slots[slot_index]
        cur = slot.attachment
        if cur is None or (cur is not att and getattr(cur, 'deform_parent', None) is not att):
            return
        target = att if cur is att else cur
        vals = v[i] if p is None else v[i] + (v[i + 1] - v[i]) * p
        view = skel.deform_view(target)
        vals = vals.reshape(-1, 2)
        if att.bones is not None:                    # weighted: offsets per influence, setup is zero
            base = skel.deform_base(target)
            cur_off = (view - base) if not setup else 0.0
            view[:] = base + cur_off + (vals - cur_off) * alpha
        else:
            base = skel.deform_base(target) if setup else view.copy()
            view[:] = base + (vals - base) * alpha
    elif kind == 'ik':
        c = skel.ik[tl.target]
        mix, soft, bend, compress, stretch = v[i]
        if p is not None:
            mix += (v[i + 1][0] - mix) * p
            soft += (v[i + 1][1] - soft) * p
        base_mix, base_soft = (c.data.mix, c.data.softness) if setup else (c.mix, c.softness)
        c.mix = base_mix + (mix - base_mix) * alpha
        c.softness = base_soft + (soft - base_soft) * alpha
        if alpha >= 0.5 or setup:
            c.bend, c.compress, c.stretch = bend, compress, stretch
    elif kind == 'transform':
        c = skel.transform[tl.target]
        vals = list(v[i])
        if p is not None:
            vals = [a + (b - a) * p for a, b in zip(vals, v[i + 1])]
        d = c.data
        base = (d.rotate_mix, d.translate_mix, d.scale_mix, d.shear_mix) if setup else \
            (c.rotate_mix, c.translate_mix, c.scale_mix, c.shear_mix)
        c.rotate_mix, c.translate_mix, c.scale_mix, c.shear_mix = (b + (t - b) * alpha for b, t in zip(base, vals))
    elif kind == 'draworder':
        if alpha >= 0.5 or setup:
            order = v[i]
            skel.draw_order = list(range(len(skel.slots))) if order is None else list(order)


def _to_setup(tl, skel, alpha):
    kind = tl.kind
    if kind in ('rotate', 'translate', 'scale', 'shear'):
        b = skel.bones[tl.target]
        d = b.data
        if kind == 'rotate':
            b.rotation += (d.rotation - b.rotation) * alpha
        elif kind == 'translate':
            b.x += (d.x - b.x) * alpha
            b.y += (d.y - b.y) * alpha
        elif kind == 'scale':
            b.scale_x += (d.scale_x - b.scale_x) * alpha
            b.scale_y += (d.scale_y - b.scale_y) * alpha
        else:
            b.shear_x += (d.shear_x - b.shear_x) * alpha
            b.shear_y += (d.shear_y - b.shear_y) * alpha


class Track:
    def __init__(self, anim, loop):
        self.anim, self.loop = anim, loop
        self.time, self.last = 0.0, -1.0
        self.mix_from, self.mix_time, self.mix_duration = None, 0.0, 0.0
        self.alpha = 1.0
        self.done = False
        self.ease = False                            # True: the crossfade eases in and out (smoothstep) instead of linear

    def anim_time(self, t):
        d = self.anim.duration
        if self.loop and d > 0:
            return t % d
        return min(t, d)


_BLENDED = ('rotate', 'translate', 'scale', 'shear', 'color', 'twocolor', 'transform', 'ik')


def _get(skel, key, tl):
    kind, i = key
    if kind == 'rotate':
        return skel.bones[i].rotation
    if kind in ('translate', 'scale', 'shear'):
        b = skel.bones[i]
        return {'translate': (b.x, b.y), 'scale': (b.scale_x, b.scale_y), 'shear': (b.shear_x, b.shear_y)}[kind]
    if kind in ('color', 'twocolor'):
        return tuple(skel.slots[i].color)
    if kind == 'transform':
        c = skel.transform[i]
        return (c.rotate_mix, c.translate_mix, c.scale_mix, c.shear_mix)
    c = skel.ik[i]
    return (c.mix, c.softness)


def _set(skel, key, tl, v):
    kind, i = key
    if kind == 'rotate':
        skel.bones[i].rotation = v
    elif kind == 'translate':
        skel.bones[i].x, skel.bones[i].y = v
    elif kind == 'scale':
        skel.bones[i].scale_x, skel.bones[i].scale_y = v
    elif kind == 'shear':
        skel.bones[i].shear_x, skel.bones[i].shear_y = v
    elif kind in ('color', 'twocolor'):
        skel.slots[i].color = list(v)
    elif kind == 'transform':
        c = skel.transform[i]
        c.rotate_mix, c.translate_mix, c.scale_mix, c.shear_mix = v
    else:
        skel.ik[i].mix, skel.ik[i].softness = v


class _AnimationState38:
    """Tracks of animations; higher tracks are applied over lower ones. Setting a new animation on a track
    crossfades from the old one over `mix` seconds. on_event(name, int, float, str, audio) is called for
    keyed events; on_complete(track_index, animation name) when a non-looping animation ends."""

    MAX_CHAIN = 4

    def __init__(self, skel):
        self.skel = skel
        self.tracks = {}
        self.queue = {}
        self.on_event = None
        self.on_complete = None

    def set(self, index, name, loop=True, mix=0.2):
        old = self.tracks.get(index)
        t = Track(self.skel.data.animations[name], loop)
        if old is not None and mix > 0:
            # a crossfade interrupted by another keeps playing out underneath (a chain, as Spine's mixingFrom):
            # dropping its unfinished part snapped the whole pose (a pat started while a talk gesture faded out:
            # the head jumped 26 units in a frame). Chains are cut after MAX_CHAIN (the oldest weighs least).
            t.mix_from, t.mix_duration = old, mix
            link, depth = old, 1
            while link.mix_from is not None:
                if depth >= self.MAX_CHAIN:
                    link.mix_from = None
                    break
                link, depth = link.mix_from, depth + 1
        self.tracks[index] = t
        self.queue.pop(index, None)
        return t

    def add(self, index, name, loop=True, mix=0.2):
        """Plays after the current animation on this track finishes (or now, if the track is empty)."""
        cur = self.tracks.get(index)
        if cur is None or cur.done:
            return self.set(index, name, loop, mix)
        self.queue[index] = (name, loop, mix)

    def clear(self, index, mix=0.2):
        """Fades the track out (back to the poses of the lower tracks)."""
        old = self.tracks.pop(index, None)
        self.queue.pop(index, None)
        if old is not None and mix > 0:
            ghost = Track(Animation('<empty>', [], 0.0), False)
            ghost.mix_from, ghost.mix_duration = old, mix
            self.tracks[index] = ghost
            link, depth = old, 1
            while link.mix_from is not None:
                if depth >= self.MAX_CHAIN:
                    link.mix_from = None
                    break
                link, depth = link.mix_from, depth + 1

    def update(self, dt):
        for index, t in list(self.tracks.items()):
            t.last = t.time
            t.time += dt
            link = t                                 # the crossfades underneath play on too
            while link.mix_from is not None:
                f = link.mix_from
                f.last = f.time
                f.time += dt
                link.mix_time += dt
                if link.mix_time >= link.mix_duration:
                    link.mix_from = None             # (and everything under it)
                    break
                link = f
            if t.mix_from is None and t.anim.name == '<empty>':
                del self.tracks[index]
                continue
            if not t.loop and not t.done and t.time >= t.anim.duration:
                t.done = True
                if self.on_complete:
                    self.on_complete(index, t.anim.name)
                if index in self.queue:
                    name, loop, mix = self.queue.pop(index)
                    self.set(index, name, loop, mix)

    @staticmethod
    def _chain_timelines(t):
        out = []
        while t is not None:
            out += t.anim.timelines
            t = t.mix_from
        return out

    def _mix_of(self, t):
        mix = min(1.0, t.mix_time / t.mix_duration) if t.mix_duration else 1.0
        if t.ease:
            mix = mix * mix * (3.0 - 2.0 * mix)
        return mix

    def _pose_alone(self, skel, t, attachments, deform):
        """Track t's pose over what is set now, with its own crossfade (a chain) if it is still in one; no events.
        deform: the weight of its mesh deforms (they keep the plain alpha mix)."""
        if t.mix_from is not None:
            self._blend(skel, t.mix_from, t.mix_from.anim_time(t.mix_from.time), t, self._mix_of(t), None,
                        attachments, deform)
            return
        at = t.anim_time(t.time)
        for tl in t.anim.timelines:
            if tl.kind == 'event' or (tl.kind in ('attachment', 'draworder') and not attachments):
                continue
            apply_timeline(tl, skel, at, t.alpha * deform if tl.kind == 'deform' else t.alpha, False)

    def _blend(self, skel, f, ft, t, mix, events, attachments=True, deform=1.0):
        """Crossfade on an upper track: pose the old animation alone and the new one alone, each over the pose
        below, and set lerp(old, new, mix). (Applying old at 1-mix then new at mix over it left the pose below
        showing through mid-fade: the body sagged toward it and swung back, up to 44 px.) Attachments and draw
        order switch at the midpoint; the new track's events fire as usual."""
        targets = {(tl.kind, tl.target if tl.kind != 'deform' else id(tl)): tl
                   for tl in self._chain_timelines(f) + t.anim.timelines if tl.kind in _BLENDED}
        before = [_get(skel, k, tl) for k, tl in targets.items()]
        self._pose_alone(skel, f, attachments and mix < 0.5, deform * (1.0 - mix))   # (a chain: its own blend)
        old = [_get(skel, k, tl) for k, tl in targets.items()]
        for (k, tl), v in zip(targets.items(), before):
            _set(skel, k, tl, v)
        at = t.anim_time(t.time)
        last = t.anim_time(t.last) if t.last >= 0 else -1.0
        for tl in t.anim.timelines:
            if tl.kind == 'event':
                if events is not None:
                    apply_timeline(tl, skel, at, 1.0, False, events, last)
            elif tl.kind in ('attachment', 'draworder'):
                if mix >= 0.5 and attachments:
                    apply_timeline(tl, skel, at, 1.0, False)
            else:                                    # (mesh deforms keep the plain alpha mix)
                apply_timeline(tl, skel, at, t.alpha * mix * deform if tl.kind == 'deform' else t.alpha, False)
        for (k, tl), a in zip(targets.items(), old):
            b = _get(skel, k, tl)
            if k[0] == 'rotate':
                v = a + wrap180(b - a) * mix
            else:
                v = tuple(x + (y - x) * mix for x, y in zip(a, b))
            _set(skel, k, tl, v)

    def apply(self):
        skel = self.skel
        skel.set_to_setup()                          # every frame starts from setup (MixBlend.setup)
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
                if not first:                        # a true blend of the two poses over the tracks below
                    self._blend(skel, f, ft, t, mix, events)
                    continue
                for tl in f.anim.timelines:
                    if tl.kind == 'event' or (tl.kind in ('attachment', 'draworder') and mix >= 0.5):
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


# --------------------------------------------------------------------------- version dispatch
#
# 3.8 files start with a string hash and a short version string; 4.2 files start
# with an 8 byte long hash and then the version string.  The 3.8 classes above
# stay untouched; 4.2 data is read and posed by spine42.py.

def _version(data):
    """The skeleton version in a .skel byte string ('3.8.96', '4.2.33' ...), or None if it can't be read.
    3.x: a hash string, then the version string. 4.x: an 8-byte hash, then the version string. The 3.x layout is
    tried first; a version only counts if it looks like one (digits and dots), so the bytes of a hash can't pass."""
    import re
    ok = re.compile(r'^\d+\.\d+(\.\d+)?$')
    try:
        r = Reader(data)
        r.string()
        v = r.string()
        if v and ok.match(v) and v.startswith('3.'):
            return v
    except Exception:
        pass
    try:
        r = Reader(data)
        r.p = 8
        v = r.string()
        if v and ok.match(v):
            return v
    except Exception:
        pass
    return None


def _json_version(data):
    """'4.2.22' ... from a Spine JSON export (the file is a JSON object whose "skeleton" block has the editor version), else None."""
    head = data.lstrip(b'\xef\xbb\xbf \t\r\n')[:1]
    if head != b'{':
        return None
    import json
    try:
        return str(json.loads(data.decode('utf-8-sig')).get('skeleton', {}).get('spine', '')) or None
    except (ValueError, AttributeError):
        return None


def _is_dragonbones_json(data):
    head = data.lstrip(b'\xef\xbb\xbf \t\r\n')[:1]
    if head != b'{':
        return False
    import json
    try:
        d = json.loads(data.decode('utf-8-sig'))
    except ValueError:
        return False
    return isinstance(d, dict) and isinstance(d.get('armature'), list) and 'skeleton' not in d


def SkeletonData(path):
    data = open(path, 'rb').read()
    if _is_dragonbones_json(data):                       # DragonBones 5.x: converted into the Spine 3.x data on load
        from . import dragonbones
        return dragonbones.SkeletonData(path)
    jv = _json_version(data)
    if jv is not None:                                   # a .json export: the same data the binary reader makes
        if jv.startswith('4.'):
            from . import spine42_json
            return spine42_json.SkeletonData(path)
        if jv.startswith('3.'):
            from . import spine38_json
            return spine38_json.SkeletonData(path)
        raise ValueError(f'{path}: Spine {jv} is not supported')
    v = _version(data)
    if v is not None and not v.startswith(('3.', '4.')):
        raise ValueError(f'{path}: Spine {v} is not supported (3.8 and 4.2 are)')
    if v is not None and v.startswith('4.'):
        from . import spine42
        return spine42.SkeletonData(path)
    return _SkeletonData38(path)


def Skeleton(data, regions):
    if getattr(data, 'is42', False):
        from . import spine42
        return spine42.Skeleton(data, regions)
    return _Skeleton38(data, regions)


def AnimationState(skel):
    if getattr(skel, 'is42', False):
        from . import spine42
        return spine42.AnimationState(skel)
    return _AnimationState38(skel)
