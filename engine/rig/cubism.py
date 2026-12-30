"""Live2D Cubism model evaluator (moc3 v1-5): parameters in, deformed art meshes out. Pure python + numpy.

    m = CubismModel('folder/model.model3.json')        # or a .moc3 path
    m.set('ParamAngleX', 20.0); m.update()             # evaluate keyforms, deformers, draw order
    m.pos[i]   (n,2) float32 vertex positions of art mesh i, in canvas units (1 unit = pixelsPerUnit px; y up; origin = the model origin)
    m.opacity[i], m.draw_order[i], m.mul[i], m.scr[i]; m.order = art mesh indices in drawing order

How a frame is evaluated (the same scheme Cubism uses):
  every parameter value picks, per binding, a key segment and a blend weight; an object (deformer, art mesh, glue) is the
  multilinear blend of its keyform grid (the corners of the segments its bindings select);
  deformers are visited parents first: a warp deformer's blended control grid and a rotation deformer's origin/angle/scale
  are carried through the parent chain into canvas space, so an art mesh only needs ONE transform by its direct parent.
"""
import json
import math
import os
from bisect import bisect_right

import numpy as np

from .moc3 import Moc3


class _Axis:
    __slots__ = ('binding', 'param', 'stride', 'n')


class _Blend:
    """The keyform grid of one object: which bindings (axes) select among its kf_count keyforms."""
    __slots__ = ('axes', 'begin', 'count', 'cache_key', 'cache')

    def __init__(self, axes, begin, count):
        self.axes, self.begin, self.count = axes, begin, count
        self.cache_key = None
        self.cache = None


class CubismModel:
    LAST_AXIS_FASTEST = False                                              # keyform grid order: which binding's key index changes fastest

    def __init__(self, path):
        folder = os.path.dirname(os.path.abspath(path))
        self.folder = folder
        self.settings = {}
        if path.lower().endswith('.json'):
            with open(path, encoding='utf-8') as f:
                self.settings = json.load(f)
            refs = self.settings.get('FileReferences', {})
            moc_path = os.path.join(folder, refs['Moc'])
            self.texture_paths = [os.path.join(folder, t) for t in refs.get('Textures', [])]
        else:
            moc_path, self.texture_paths = path, []
        with open(moc_path, 'rb') as f:
            m = self.moc = Moc3(f.read())
        self.canvas = m.canvas
        # ---- parameters
        P = m.params
        self.param_ids = list(P.ids)
        self.param_index = {pid: i for i, pid in enumerate(self.param_ids)}
        self.pmin = np.array(P.min, np.float64); self.pmax = np.array(P.max, np.float64); self.pdef = np.array(P.default, np.float64)
        self.value = self.pdef.copy()
        # ---- bindings: which parameter a binding belongs to, and its key list
        self.bind_param = np.full(m.pb.n, -1, np.int32)
        for p in range(P.n):
            self.bind_param[int(P.pb_begin[p]):int(P.pb_begin[p]) + int(P.pb_count[p])] = p
        self.bind_keys = [list(map(float, m.keys.value[int(b):int(b) + int(c)])) for b, c in zip(m.pb.keys_begin, m.pb.keys_count)]
        self.seg_i = [0] * m.pb.n
        self.seg_t = [0.0] * m.pb.n
        self.param_bindings = [[] for _ in range(P.n)]
        for j, p in enumerate(self.bind_param):
            if p >= 0:
                self.param_bindings[int(p)].append(j)
        self._dirty = set(range(P.n))
        # ---- objects with keyforms
        self.part_blend = [self._blend(m.parts.kfb[i], m.parts.kf_begin[i], m.parts.kf_count[i]) for i in range(m.parts.n)]
        self.def_blend = []
        for d in range(m.deformers.n):
            s = int(m.deformers.specific[d])
            if m.deformers.type[d] == 0:
                self.def_blend.append(self._blend(m.warps.kfb[s], m.warps.kf_begin[s], m.warps.kf_count[s]))
            else:
                self.def_blend.append(self._blend(m.rotations.kfb[s], m.rotations.kf_begin[s], m.rotations.kf_count[s]))
        self.mesh_blend = [self._blend(m.meshes.kfb[i], m.meshes.kf_begin[i], m.meshes.kf_count[i]) for i in range(m.meshes.n)]
        self.glue_blend = [self._blend(m.glue.kfb[i], m.glue.kf_begin[i], m.glue.kf_count[i]) for i in range(m.glue.n)]
        # ---- deformer order: parents first
        parent = np.array(m.deformers.parent, np.int64)
        order, seen = [], set()

        def visit(d):
            if d in seen:
                return
            seen.add(d)
            if parent[d] >= 0:
                visit(int(parent[d]))
            order.append(d)
        for d in range(m.deformers.n):
            visit(d)
        self.def_order = order
        # ---- per-mesh static data
        self.mesh_vc = [int(v) for v in m.meshes.vcount]
        self.uv = []                                                       # (n,2): v is already in image row order (0 = top)
        for i in range(m.meshes.n):
            b = int(m.meshes.uv_begin[i]); vc = self.mesh_vc[i]
            uv = np.array(m.uvs.uv[b:b + vc * 2], np.float32).reshape(-1, 2).copy()           # uv_begin counts floats
            self.uv.append(uv)
        self.index = [np.array(m.idx.i[int(b):int(b) + int(c)], np.uint16) for b, c in zip(m.meshes.idx_begin, m.meshes.idx_count)]
        self.texture_no = [int(t) for t in m.meshes.texture]
        self.flags = [int(f) for f in m.meshes.flags]
        self.blend_mode = [f & 3 for f in self.flags]                        # 0 normal, 1 additive, 2 multiply
        self.double_sided = [bool(f & 4) for f in self.flags]
        self.inverted = [bool(f & 8) for f in self.flags]
        self.masks = [[int(x) for x in m.masks.mesh[int(b):int(b) + int(c)]] for b, c in zip(m.meshes.mask_begin, m.meshes.mask_count)]
        self.mesh_ids = list(m.meshes.ids)
        rank = np.zeros(m.meshes.n, np.float64)                              # equal draw orders keep the draw-order group's own sequence
        for pos in range(m.dogo.n):
            if int(m.dogo.type[pos]) == 0 and 0 <= int(m.dogo.index[pos]) < m.meshes.n:
                rank[int(m.dogo.index[pos])] = pos
        self._rank = rank
        self.mesh_index = {k: i for i, k in enumerate(self.mesh_ids)}
        self.part_ids = list(m.parts.ids)
        self.n_meshes = m.meshes.n
        # ---- results
        self.pos = [np.zeros((self.mesh_vc[i], 2), np.float32) for i in range(self.n_meshes)]
        self.opacity = np.ones(self.n_meshes, np.float32)
        self.draw_order = np.zeros(self.n_meshes, np.float32)
        self.mul = np.ones((self.n_meshes, 3), np.float32)
        self.scr = np.zeros((self.n_meshes, 3), np.float32)
        self.order = list(range(self.n_meshes))
        self.part_opacity = np.ones(m.parts.n, np.float32)                   # set by expressions / pose, multiplies its meshes
        self.hidden_mesh = np.zeros(self.n_meshes, bool)
        self.mesh_visible_part = [int(p) for p in m.meshes.parent_part]
        self.mesh_user_opacity = np.ones(self.n_meshes, np.float32)
        self._root = {}                                                      # deformer -> ('warp', grid(r+1,c+1,2), cols, rows, opacity) | ('rot', affine 2x3, opacity)
        self.update()

    # ------------------------------------------------------------------ parameters
    def _blend(self, kfb, begin, count):
        m = self.moc
        kfb = int(kfb)
        axes = []
        if kfb >= 0:
            b, c = int(m.kfb.pbi_begin[kfb]), int(m.kfb.pbi_count[kfb])
            for k in range(c):
                ax = _Axis()
                ax.binding = int(m.pbi.binding[b + k])
                ax.param = int(self.bind_param[ax.binding])
                ax.n = len(self.bind_keys[ax.binding])
                axes.append(ax)
            stride = 1
            for ax in (reversed(axes) if self.LAST_AXIS_FASTEST else axes):
                ax.stride = stride
                stride *= ax.n
        return _Blend(axes, int(begin), int(count))

    def has(self, pid):
        return pid in self.param_index

    def set(self, pid, value):
        i = self.param_index.get(pid)
        if i is None:
            return
        v = min(max(float(value), self.pmin[i]), self.pmax[i])
        if v != self.value[i]:
            self.value[i] = v
            self._dirty.add(i)

    def add(self, pid, delta, weight=1.0):
        i = self.param_index.get(pid)
        if i is not None:
            self.set(pid, self.value[i] + delta * weight)

    def get(self, pid, default=0.0):
        i = self.param_index.get(pid)
        return float(self.value[i]) if i is not None else default

    def reset(self):
        self.value[:] = self.pdef
        self._dirty = set(range(len(self.value)))

    def _refresh_segments(self):
        for p in self._dirty:
            v = float(self.value[p])
            for j in self.param_bindings[p]:
                keys = self.bind_keys[j]
                if len(keys) < 2:
                    self.seg_i[j], self.seg_t[j] = 0, 0.0
                    continue
                if v <= keys[0]:
                    i, t = 0, 0.0
                elif v >= keys[-1]:
                    i, t = len(keys) - 2, 1.0
                else:
                    i = bisect_right(keys, v) - 1
                    t = (v - keys[i]) / (keys[i + 1] - keys[i])
                self.seg_i[j], self.seg_t[j] = i, t
        self._dirty_params = self._dirty
        self._dirty = set()

    def _corners(self, bl):
        """[(keyform number, weight)] for a blend; cached while its bindings' segments do not change."""
        self._blend_moved = False
        if not bl.axes:
            return ((bl.begin, 1.0),)
        key = tuple((self.seg_i[a.binding], self.seg_t[a.binding]) for a in bl.axes)
        if key == bl.cache_key:
            return bl.cache
        self._blend_moved = True
        base = 0
        ts = []
        for a in bl.axes:
            base += self.seg_i[a.binding] * a.stride
            ts.append(self.seg_t[a.binding])
        out = []
        for mask in range(1 << len(ts)):
            w = 1.0; off = base
            for k, a in enumerate(bl.axes):
                if mask >> k & 1:
                    w *= ts[k]; off += a.stride
                else:
                    w *= 1.0 - ts[k]
            if w > 1e-7:
                out.append((bl.begin + off, w))
        bl.cache_key, bl.cache = key, tuple(out)
        return bl.cache

    def _mix(self, corners, table):
        """sum of weight * table[keyform] for a per-keyform scalar table."""
        return sum(w * float(table[k]) for k, w in corners)

    def _mix_pos(self, corners, pos_begin, nfloats):
        kp = self.moc.kf_pos.xy
        out = None
        for k, w in corners:
            b = int(pos_begin[k])
            a = kp[b:b + nfloats]
            out = a * w if out is None else out + a * w
        return out

    # ------------------------------------------------------------------ one frame
    def update(self):
        m = self.moc
        self._refresh_segments()
        root = self._root
        D = m.deformers
        first = not getattr(self, '_evaluated', False)
        self._evaluated = True
        self._out = {}                                                       # warp -> its control grid in the PARENT's input space
        moved = self._moved = set()                                          # deformers recomputed this frame (children follow them)
        self.changed_meshes = changed = set()                                # meshes whose points / opacity / order were recomputed
        for d in self.def_order:
            cs = self._corners(self.def_blend[d])
            par = int(D.parent[d])
            if not (first or self._blend_moved or par in moved):             # nothing it depends on changed: keep last frame's
                continue
            moved.add(d)
            s = int(D.specific[d])
            popa = root[par][-1] if par >= 0 else 1.0
            if D.type[d] == 0:                                               # warp: a (rows+1)x(cols+1) grid of control points
                rows, cols = int(m.warps.rows[s]), int(m.warps.cols[s])
                n = (rows + 1) * (cols + 1)
                grid = self._mix_pos(cs, m.warp_kf.pos_begin, n * 2).reshape(rows + 1, cols + 1, 2).astype(np.float64)
                op = self._mix(cs, m.warp_kf.opacity) * popa
                self._out[d] = grid
                if par >= 0:
                    grid = self._through(par, grid.reshape(-1, 2)).reshape(rows + 1, cols + 1, 2)
                root[d] = ('warp', grid, cols, rows, op)
            else:                                                            # rotation: origin, angle, scale, flips
                ang = self._mix(cs, m.rot_kf.angle); sc = self._mix(cs, m.rot_kf.scale)
                ox = self._mix(cs, m.rot_kf.ox); oy = self._mix(cs, m.rot_kf.oy)
                fx = -1.0 if self._mix(cs, m.rot_kf.flip_x) > 0.5 else 1.0
                fy = -1.0 if self._mix(cs, m.rot_kf.flip_y) > 0.5 else 1.0
                op = self._mix(cs, m.rot_kf.opacity) * popa
                if par >= 0 and D.type[par] == 0:
                    # under a warp: the warp places the pivot (origin) and turns the frame (its grid direction there); it never
                    # rescales the offsets: those are pixels * this deformer's scale (1/pixelsPerUnit), times the scale of the
                    # nearest rotation ancestor (a rotation higher up already turned pixels into canvas units for its children)
                    h = 1e-3
                    o = np.array([[ox, oy], [ox, oy + h]], np.float64)
                    po = self._warp_pts(root[par][1], root[par][2], root[par][3], o)
                    # the warp's turn is measured on the UP axis (as Cubism does), not the x axis: under a mirrored warp
                    # (x flipped, y kept) the x axis would read as a 180 degree turn and hang a hand upside down
                    ang += math.degrees(math.atan2(po[1, 1] - po[0, 1], po[1, 0] - po[0, 0])) - 90.0
                    anc = int(D.parent[par])
                    while anc >= 0 and D.type[anc] == 0:
                        anc = int(D.parent[anc])
                    sc_out = math.hypot(root[anc][1][0, 0], root[anc][1][1, 0]) if anc >= 0 else 1.0
                    a = math.radians(ang)
                    ca, sa = math.cos(a) * sc * sc_out, math.sin(a) * sc * sc_out
                    lin = np.array([[ca * fx, -sa * fy], [sa * fx, ca * fy]], np.float64)
                    aff = np.concatenate([lin, po[0][:, None]], axis=1)
                else:
                    a = math.radians(ang)
                    ca, sa = math.cos(a) * sc, math.sin(a) * sc
                    local = np.array([[ca * fx, -sa * fy, ox], [sa * fx, ca * fy, oy]], np.float64)   # local -> parent space
                    if par < 0:
                        aff = local
                    else:                                                    # parent is a rotation: compose the affines
                        pa = root[par][1]
                        aff = np.zeros((2, 3))
                        aff[:, :2] = pa[:, :2] @ local[:, :2]
                        aff[:, 2] = pa[:, :2] @ local[:, 2] + pa[:, 2]
                root[d] = ('rot', aff, op)
        # ---- art meshes
        M, MK = m.meshes, m.mesh_kf
        for i in range(self.n_meshes):
            cs = self._corners(self.mesh_blend[i])
            par = int(M.parent[i])
            if not (first or self._blend_moved or par in moved):
                continue
            changed.add(i)
            vc = self.mesh_vc[i]
            local = self._mix_pos(cs, MK.pos_begin, vc * 2).reshape(vc, 2)
            if par >= 0:
                p = self._through(par, local.astype(np.float64)).astype(np.float32)
                popa = root[par][-1]
            else:
                p = local.astype(np.float32)
                popa = 1.0
            p[:, 1] *= -1.0                                                  # the file's y axis points down: ours points up
            self.pos[i] = p
            self.opacity[i] = self._mix(cs, MK.opacity) * popa
            self.draw_order[i] = self._mix(cs, MK.draw_order)
        self._colors(changed)
        # (interpolating keyforms that all say 500 gives 500 +- 1e-5 and the sign of that noise changes from frame to frame: equal draw orders
        # must stay equal so their fixed rank decides, otherwise layers of a skirt or a sleeve swap for a single frame and flicker)
        keys = np.round(np.array([float(x) for x in self.draw_order], dtype=np.float64), 2)
        self.order = [int(k) for k in np.lexsort((self._rank, keys))]

    def draw_after(self, pairs):
        """{mesh id: reference mesh id}: draw the first right after the second (a character's own fix for a part the
        file's draw-order list buries, e.g. a hand under its sleeve). Unknown ids are ignored."""
        for mid, ref in (pairs or {}).items():
            if mid in self.mesh_ids and ref in self.mesh_ids:
                self._rank[self.mesh_ids.index(mid)] = self._rank[self.mesh_ids.index(ref)] + 0.5
        self._evaluated = False

    def _colors(self, only=None):
        m = self.moc
        MK = m.mesh_kf
        if not hasattr(MK, 'mul_begin') or m.mul.n == 0:
            return
        for i in (range(self.n_meshes) if only is None else only):
            cs = self._corners(self.mesh_blend[i])
            for table, dst in ((m.mul, self.mul), (m.scr, self.scr)):
                begin = MK.mul_begin if table is m.mul else MK.scr_begin
                r = g = b = 0.0
                for k, w in cs:
                    c = int(begin[k])
                    r += w * table.r[c]; g += w * table.g[c]; b += w * table.b[c]
                dst[i] = (r, g, b)

    def _through(self, d, pts):
        """Points in deformer d's input space -> canvas space (d's own transform, with its ancestors already folded in)."""
        r = self._root[d]
        if r[0] == 'rot':
            aff = r[1]
            return pts @ aff[:, :2].T + aff[:, 2]
        return self._warp_pts(r[1], r[2], r[3], pts)

    @staticmethod
    def _warp_pts(grid, cols, rows, pts):
        """Bilinear map of normalized points through a (rows+1)x(cols+1) grid; beyond the grid the edge cell is extended.
        (Three lerps on flat-indexed corners: 2-4x faster than the four-product form, equal to 1e-14.)"""
        u = pts[:, 0] * cols
        v = pts[:, 1] * rows
        iu = np.minimum(np.maximum(np.floor(u), 0.0), cols - 1.0)
        iv = np.minimum(np.maximum(np.floor(v), 0.0), rows - 1.0)
        fu = (u - iu)[:, None]
        fv = (v - iv)[:, None]
        idx = (iv * (cols + 1) + iu).astype(np.intp)
        g = grid.reshape(-1, 2)
        p00 = g.take(idx, axis=0)
        a = p00 + (g.take(idx + 1, axis=0) - p00) * fu
        p10 = g.take(idx + (cols + 1), axis=0)
        b = p10 + (g.take(idx + (cols + 2), axis=0) - p10) * fu
        return a + (b - a) * fv
