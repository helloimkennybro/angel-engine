"""Reader for Live2D Cubism .moc3 model files (versions 1-5: Cubism 3.0 to 5.0). Pure python + numpy.

A moc3 file is a header, then a flat table of u32 offsets at 0x40; each offset points at one array (ids, parent indices,
keyform values ...). The table order and the array types come from the public format description by the OpenL2D project
(moc3ingbird, src/moc3.hexpat, Free Development Public License 1.0), which is credited here; the code below is our own.

`Moc3(data)` exposes the arrays as attributes grouped by object kind (m.parts, m.deformers, m.warps, m.rotations,
m.meshes, m.params, m.part_kf, m.warp_kf, m.rot_kf, m.mesh_kf, m.kf_pos, m.pbi, m.kfb, m.pb, m.keys, m.uvs, m.idx,
m.masks, m.dog, m.dogo, m.glue, m.glue_info, m.glue_kf, m.mul, m.scr), every field a numpy array (ids are lists of str).
Nothing here evaluates the model: see cubism.py for that.
"""
import struct

import numpy as np

# the count table, in file order (a field exists from the given version on)
COUNTS = [('parts', 1), ('deformers', 1), ('warps', 1), ('rotations', 1), ('meshes', 1), ('params', 1), ('part_kf', 1),
          ('warp_kf', 1), ('rot_kf', 1), ('mesh_kf', 1), ('kf_pos', 1), ('pbi', 1), ('kfb', 1), ('pb', 1), ('keys', 1),
          ('uvs', 1), ('idx', 1), ('masks', 1), ('dog', 1), ('dogo', 1), ('glue', 1), ('glue_info', 1), ('glue_kf', 1),
          ('mul', 4), ('scr', 4), ('bs_pb', 4), ('bs_kfb', 4), ('bs_warp', 4), ('bs_mesh', 4), ('bs_ci', 4), ('bs_c', 4),
          ('bs_cv', 4), ('bs_part', 5), ('bs_rot', 5), ('bs_glue', 5)]

# the offset table, in file order: (group, count key, [(field, type, since version)]); type: id i32 u32 f32 i16 skip
# ('skip' = the runtime-space block of N*8 bytes: it still has an offset slot)
T = [
    ('parts', 'parts', [('rt', 'skip', 1), ('ids', 'id', 1), ('kfb', 'i32', 1), ('kf_begin', 'i32', 1), ('kf_count', 'i32', 1),
                        ('visible', 'u32', 1), ('enabled', 'u32', 1), ('parent', 'i32', 1)]),
    ('deformers', 'deformers', [('rt', 'skip', 1), ('ids', 'id', 1), ('kfb', 'i32', 1), ('visible', 'u32', 1), ('enabled', 'u32', 1),
                                ('parent_part', 'i32', 1), ('parent', 'i32', 1), ('type', 'u32', 1), ('specific', 'i32', 1)]),
    ('warps', 'warps', [('kfb', 'i32', 1), ('kf_begin', 'i32', 1), ('kf_count', 'i32', 1), ('vcount', 'i32', 1),
                        ('rows', 'u32', 1), ('cols', 'u32', 1)]),
    ('rotations', 'rotations', [('kfb', 'i32', 1), ('kf_begin', 'i32', 1), ('kf_count', 'i32', 1), ('base_angle', 'f32', 1)]),
    ('meshes', 'meshes', [('rt0', 'skip', 1), ('rt1', 'skip', 1), ('rt2', 'skip', 1), ('rt3', 'skip', 1), ('ids', 'id', 1),
                          ('kfb', 'i32', 1), ('kf_begin', 'i32', 1), ('kf_count', 'i32', 1), ('visible', 'u32', 1),
                          ('enabled', 'u32', 1), ('parent_part', 'i32', 1), ('parent', 'i32', 1), ('texture', 'u32', 1),
                          ('flags', 'u8', 1), ('vcount', 'i32', 1), ('uv_begin', 'i32', 1), ('idx_begin', 'i32', 1),
                          ('idx_count', 'i32', 1), ('mask_begin', 'i32', 1), ('mask_count', 'i32', 1)]),
    ('params', 'params', [('rt', 'skip', 1), ('ids', 'id', 1), ('max', 'f32', 1), ('min', 'f32', 1), ('default', 'f32', 1),
                          ('repeat', 'u32', 1), ('decimals', 'u32', 1), ('pb_begin', 'i32', 1), ('pb_count', 'i32', 1)]),
    ('part_kf', 'part_kf', [('draw_order', 'f32', 1)]),
    ('warp_kf', 'warp_kf', [('opacity', 'f32', 1), ('pos_begin', 'i32', 1)]),
    ('rot_kf', 'rot_kf', [('opacity', 'f32', 1), ('angle', 'f32', 1), ('ox', 'f32', 1), ('oy', 'f32', 1), ('scale', 'f32', 1),
                          ('flip_x', 'u32', 1), ('flip_y', 'u32', 1)]),
    ('mesh_kf', 'mesh_kf', [('opacity', 'f32', 1), ('draw_order', 'f32', 1), ('pos_begin', 'i32', 1)]),
    ('kf_pos', 'kf_pos', [('xy', 'f32', 1)]),
    ('pbi', 'pbi', [('binding', 'i32', 1)]),
    ('kfb', 'kfb', [('pbi_begin', 'i32', 1), ('pbi_count', 'i32', 1)]),
    ('pb', 'pb', [('keys_begin', 'i32', 1), ('keys_count', 'i32', 1)]),
    ('keys', 'keys', [('value', 'f32', 1)]),
    ('uvs', 'uvs', [('uv', 'f32', 1)]),
    ('idx', 'idx', [('i', 'i16', 1)]),
    ('masks', 'masks', [('mesh', 'i32', 1)]),
    ('dog', 'dog', [('begin', 'i32', 1), ('count', 'i32', 1), ('total', 'i32', 1), ('max', 'u32', 1), ('min', 'u32', 1)]),
    ('dogo', 'dogo', [('type', 'u32', 1), ('index', 'i32', 1), ('self', 'i32', 1)]),
    ('glue', 'glue', [('rt', 'skip', 1), ('ids', 'id', 1), ('kfb', 'i32', 1), ('kf_begin', 'i32', 1), ('kf_count', 'i32', 1),
                      ('mesh_a', 'i32', 1), ('mesh_b', 'i32', 1), ('info_begin', 'i32', 1), ('info_count', 'i32', 1)]),
    ('glue_info', 'glue_info', [('weight', 'f32', 1), ('pos_index', 'i16', 1)]),
    ('glue_kf', 'glue_kf', [('intensity', 'f32', 1)]),
    ('warps3', 'warps', [('quad', 'u32', 2)]),
    ('param_ext', 'params', [('rt', 'skip', 4), ('keys_begin', 'i32', 4), ('keys_count', 'i32', 4)]),
    ('warps42', 'warps', [('color_begin', 'i32', 4)]),
    ('rot42', 'rotations', [('color_begin', 'i32', 4)]),
    ('mesh42', 'meshes', [('color_begin', 'i32', 4)]),
    ('mul', 'mul', [('r', 'f32', 4), ('g', 'f32', 4), ('b', 'f32', 4)]),
    ('scr', 'scr', [('r', 'f32', 4), ('g', 'f32', 4), ('b', 'f32', 4)]),
    ('params42', 'params', [('type', 'u32', 4), ('bs_begin', 'i32', 4), ('bs_count', 'i32', 4)]),
    ('bs_pb', 'bs_pb', [('keys_begin', 'i32', 4), ('keys_count', 'i32', 4), ('base_key', 'i32', 4)]),
    ('bs_kfb', 'bs_kfb', [('pb', 'i32', 4), ('kf_begin', 'i32', 4), ('kf_count', 'i32', 4), ('ci_begin', 'i32', 4),
                          ('ci_count', 'i32', 4)]),
    ('bs_warp', 'bs_warp', [('target', 'i32', 4), ('kfb_begin', 'i32', 4), ('kfb_count', 'i32', 4)]),
    ('bs_mesh', 'bs_mesh', [('target', 'i32', 4), ('kfb_begin', 'i32', 4), ('kfb_count', 'i32', 4)]),
    ('bs_ci', 'bs_ci', [('c', 'i32', 4)]),
    ('bs_c', 'bs_c', [('param', 'i32', 4), ('v_begin', 'i32', 4), ('v_count', 'i32', 4)]),
    ('bs_cv', 'bs_cv', [('key', 'f32', 4), ('weight', 'f32', 4)]),
    ('warp_kf5', 'warp_kf', [('mul_begin', 'i32', 5), ('scr_begin', 'i32', 5)]),
    ('rot_kf5', 'rot_kf', [('mul_begin', 'i32', 5), ('scr_begin', 'i32', 5)]),
    ('mesh_kf5', 'mesh_kf', [('mul_begin', 'i32', 5), ('scr_begin', 'i32', 5)]),
    ('bs_part', 'bs_part', [('target', 'i32', 5), ('kfb_begin', 'i32', 5), ('kfb_count', 'i32', 5)]),
    ('bs_rot', 'bs_rot', [('target', 'i32', 5), ('kfb_begin', 'i32', 5), ('kfb_count', 'i32', 5)]),
    ('bs_glue', 'bs_glue', [('target', 'i32', 5), ('kfb_begin', 'i32', 5), ('kfb_count', 'i32', 5)]),
]
DT = {'u8': ('<u1', 1), 'i32': ('<i4', 4), 'u32': ('<u4', 4), 'f32': ('<f4', 4), 'i16': ('<i2', 2)}


class Group:
    """One object kind's arrays as attributes (numpy), plus `n`, the object count."""

    def __init__(self, n):
        self.n = n


class Moc3:
    def __init__(self, data):
        if data[:4] != b'MOC3':
            raise ValueError('not a .moc3 file (no MOC3 header)')
        self.version = data[4]
        if not 1 <= self.version <= 5:
            raise ValueError('moc3 version %d is not supported (1 to 5 are)' % self.version)
        if data[5]:
            raise ValueError('big-endian moc3 files are not supported')
        v = self.version
        self.size = len(data)
        offs = np.frombuffer(data, '<u4', count=0x280 // 4, offset=0x40)
        pos = [0]

        def nxt():
            o = int(offs[pos[0]]); pos[0] += 1
            return o

        ci = nxt()
        names = [k for k, since in COUNTS if v >= since]
        raw = struct.unpack_from('<%dI' % len(names), data, ci)
        self.counts = dict(zip(names, raw))
        for k, since in COUNTS:
            self.counts.setdefault(k, 0)
        cv = nxt()
        pxu, ox, oy, cw, ch, flags = struct.unpack_from('<5fB', data, cv)
        self.canvas = {'ppu': pxu, 'origin': (ox, oy), 'size': (cw, ch), 'reverse_y': bool(flags & 1)}
        self.g = {}
        for name, ck, fields in T:
            n = self.counts.get(ck, 0)
            grp = self.g.setdefault(name, Group(n))
            for fname, ftype, since in fields:
                if v < since:
                    continue
                o = nxt()
                if ftype == 'skip':
                    continue
                if ftype == 'id':
                    if n == 0:
                        arr = []
                    else:
                        self._check(o, n * 64, name, fname)
                        arr = [bytes(data[o + i * 64:o + i * 64 + 64]).split(b'\0')[0].decode('utf-8', 'replace') for i in range(n)]
                else:
                    dt, w = DT[ftype]
                    if n == 0:
                        arr = np.zeros(0, dt)
                    else:
                        self._check(o, n * w, name, fname)
                        arr = np.frombuffer(data, dt, count=n, offset=o)
                setattr(grp, fname, arr)
        for name, grp in self.g.items():                    # m.meshes, m.params ... (the later 4.2/5.0 groups merge in)
            base = {'warps3': 'warps', 'warps42': 'warps', 'rot42': 'rotations', 'mesh42': 'meshes', 'param_ext': 'params',
                    'params42': 'params', 'warp_kf5': 'warp_kf', 'rot_kf5': 'rot_kf', 'mesh_kf5': 'mesh_kf'}.get(name, name)
            tgt = self.g[base] if base != name else None
            if tgt is not None:
                for k, val in grp.__dict__.items():
                    if k != 'n':
                        setattr(tgt, k, val)
        for name in ('parts', 'deformers', 'warps', 'rotations', 'meshes', 'params', 'part_kf', 'warp_kf', 'rot_kf', 'mesh_kf',
                     'kf_pos', 'pbi', 'kfb', 'pb', 'keys', 'uvs', 'idx', 'masks', 'dog', 'dogo', 'glue', 'glue_info', 'glue_kf',
                     'mul', 'scr'):
            setattr(self, name, self.g[name])

    def _check(self, off, nbytes, group, field):
        if off < 0 or off + nbytes > self.size:
            raise ValueError('moc3: %s.%s points outside the file (offset %d, %d bytes of %d)' % (group, field, off, nbytes, self.size))


def load(path):
    with open(path, 'rb') as f:
        return Moc3(f.read())
