"""OpenGL drawing of an evaluated CubismModel (arcade / pyglet context).

All meshes live in one vertex buffer (positions streamed every frame, UVs static, per-vertex opacity and the
multiply / screen colours). Consecutive meshes in draw order that share texture, blend mode and clip mask are one draw
call. Clipping follows the reference renderer: every distinct mask set (the meshes that clip a drawable) is drawn into a
tile of a shared RGBA mask texture (one set per tile and colour channel), and masked drawables read it back; inverted
masks use 1 - mask. Premultiplied alpha throughout.

    r = CubismGL(ctx, model)
    r.draw((sx, sy, ox, oy))        # clip = canvas_position * (sx, sy) + (ox, oy); canvas units, y up
"""
import numpy as np
import arcade
from PIL import Image
from pyglet import gl

VERT = """
#version 330
in vec2 in_pos; in vec2 in_uv; in vec4 in_col; in vec3 in_mul; in vec3 in_scr;
uniform vec4 u_xf;
out vec2 v_uv; out vec4 v_col; out vec3 v_mul; out vec3 v_scr; out vec2 v_frac;
uniform vec4 u_bounds;                     // masked drawables: the mask set's bounds (min x, min y, size x, size y)
void main() {
    gl_Position = vec4(in_pos * u_xf.xy + u_xf.zw, 0.0, 1.0);
    v_uv = in_uv; v_col = in_col; v_mul = in_mul; v_scr = in_scr;
    v_frac = (in_pos - u_bounds.xy) / u_bounds.zw;
}
"""
FRAG = """
#version 330
in vec2 v_uv; in vec4 v_col; in vec3 v_mul; in vec3 v_scr; in vec2 v_frac;
uniform sampler2D u_tex;
uniform sampler2D u_mask;
uniform int u_masked;                       // 0 none, 1 masked, 2 inverted mask
uniform vec4 u_channel;
uniform vec4 u_tile;                        // the set's tile in the mask texture (origin xy, size zw), 0..1
out vec4 frag;
void main() {
    vec4 t = texture(u_tex, v_uv);
    t.rgb *= v_mul;
    t.rgb = (t.rgb + v_scr * t.a) - (t.rgb * v_scr);
    vec4 c = t * v_col;
    if (u_masked != 0) {
        vec2 f = v_frac;
        float inside = step(0.0, f.x) * step(0.0, f.y) * step(f.x, 1.0) * step(f.y, 1.0);
        vec2 q = u_tile.xy + clamp(f, 0.002, 0.998) * u_tile.zw;
        vec4 m = (1.0 - texture(u_mask, q)) * u_channel;
        float mv = (m.r + m.g + m.b + m.a) * inside;
        c *= (u_masked == 2) ? (1.0 - mv) : mv;
    }
    frag = c;
}
"""
MASK_VERT = """
#version 330
in vec2 in_pos; in vec2 in_uv; in vec4 in_col; in vec3 in_mul; in vec3 in_scr;
uniform vec4 u_bounds;
out vec2 v_uv;
void main() {
    vec2 f = (in_pos - u_bounds.xy) / u_bounds.zw;
    gl_Position = vec4(f * 2.0 - 1.0, 0.0, 1.0);
    v_uv = in_uv;
}
"""
MASK_FRAG = """
#version 330
in vec2 v_uv;
uniform sampler2D u_tex;
uniform vec4 u_channel;
out vec4 frag;
void main() { frag = u_channel * texture(u_tex, v_uv).a; }
"""
def _snap_bounds(lo, hi, ts):
    """The area a mask tile covers, snapped: its size in steps of 1/8 octave and its corner to a whole texel of that size, so a mask that only
    drifts a little keeps the very same tile mapping from frame to frame (a tile re-fitted to the pixel every frame makes the clipped edges crawl)."""
    size = np.maximum(hi - lo, 1e-6)
    snapped = 2.0 ** (np.ceil(np.log2(size) * 8.0) / 8.0)
    for _ in range(4):
        texel = snapped / ts
        corner = np.floor(lo / texel) * texel
        short = corner + snapped < hi + texel
        if not short.any():
            break
        snapped = np.where(short, snapped * 2.0 ** 0.125, snapped)
    texel = snapped / ts
    return np.floor(lo / texel) * texel, snapped


TILES = 4                                           # tiles per side of the mask texture; four colour channels each


class CubismGL:
    MASK_SIZE = 2048

    def __init__(self, ctx, model, tex_filter=True):
        self.ctx, self.m = ctx, model
        self.prog = ctx.program(vertex_shader=VERT, fragment_shader=FRAG)
        self.mprog = ctx.program(vertex_shader=MASK_VERT, fragment_shader=MASK_FRAG)
        self.prog['u_tex'] = 0
        self.prog['u_mask'] = 1
        self.mprog['u_tex'] = 0
        self.textures = []
        for p in model.texture_paths:
            im = np.asarray(Image.open(p).convert('RGBA')).astype(np.float32)
            im[..., :3] *= im[..., 3:] / 255.0                                  # premultiply: no fringes when filtering
            t = ctx.texture(im.shape[1::-1], components=4, data=im.astype(np.uint8).tobytes(),
                            filter=(ctx.LINEAR_MIPMAP_LINEAR, ctx.LINEAR))
            t.build_mipmaps()
            self.textures.append(t)
        n = model.n_meshes
        self.counts = np.array(model.mesh_vc, np.int64)
        self.base = np.concatenate([[0], np.cumsum(self.counts)])[:-1]
        nv = int(self.counts.sum())
        uv = np.zeros((nv, 2), np.float32)
        for i in range(n):
            if self.counts[i]:
                uv[self.base[i]:self.base[i] + self.counts[i]] = model.uv[i]
        self.vbo_pos = ctx.buffer(reserve=max(nv, 1) * 8, usage='stream')
        self.vbo_uv = ctx.buffer(data=uv.tobytes())
        self.vbo_col = ctx.buffer(reserve=max(nv, 1) * 16, usage='stream')
        self.vbo_mul = ctx.buffer(reserve=max(nv, 1) * 12, usage='stream')
        self.vbo_scr = ctx.buffer(reserve=max(nv, 1) * 12, usage='stream')
        self.max_idx = int(sum(len(x) for x in model.index))
        self.ibo = ctx.buffer(reserve=max(self.max_idx, 1) * 4, usage='stream')
        self.geom = ctx.geometry(
            [arcade.gl.BufferDescription(self.vbo_pos, '2f', ['in_pos']),
             arcade.gl.BufferDescription(self.vbo_uv, '2f', ['in_uv']),
             arcade.gl.BufferDescription(self.vbo_col, '4f', ['in_col']),
             arcade.gl.BufferDescription(self.vbo_mul, '3f', ['in_mul']),
             arcade.gl.BufferDescription(self.vbo_scr, '3f', ['in_scr'])],
            index_buffer=self.ibo, index_element_size=4, mode=ctx.TRIANGLES)
        allidx, self.idx_off = [], []
        for i in range(n):                                                     # every mesh's triangles, static: the mask passes draw from it
            self.idx_off.append(sum(len(a) for a in allidx))
            allidx.append((model.index[i].astype(np.int64) + self.base[i]).astype(np.int32))
        self.ibo_all = ctx.buffer(data=np.concatenate(allidx).tobytes() if allidx else b'')
        self.mgeom = ctx.geometry(
            [arcade.gl.BufferDescription(self.vbo_pos, '2f', ['in_pos']),
             arcade.gl.BufferDescription(self.vbo_uv, '2f', ['in_uv'])],
            index_buffer=self.ibo_all, index_element_size=4, mode=ctx.TRIANGLES)
        self.pos = np.zeros((nv, 2), np.float32)
        self.col = np.ones((nv, 4), np.float32)
        self.mul = np.ones((nv, 3), np.float32)
        self.scr = np.zeros((nv, 3), np.float32)
        self.idx = [m.astype(np.int64) for m in model.index]
        self.sets = {}                                                         # mask set -> (tile number)
        for i in range(n):
            key = tuple(model.masks[i])
            if key and key not in self.sets:
                self.sets[key] = len(self.sets)
        if len(self.sets) > TILES * TILES * 4:
            raise ValueError('more mask sets than the mask texture holds: %d' % len(self.sets))
        self.mask_tex = ctx.texture((self.MASK_SIZE, self.MASK_SIZE), components=4, filter=(ctx.LINEAR, ctx.LINEAR))
        self.mask_tex.wrap_x = self.mask_tex.wrap_y = ctx.CLAMP_TO_EDGE
        self.mask_fbo = ctx.framebuffer(color_attachments=[self.mask_tex])
        self.blend = {0: (ctx.ONE, ctx.ONE_MINUS_SRC_ALPHA, ctx.ONE, ctx.ONE_MINUS_SRC_ALPHA),
                      1: (ctx.ONE, ctx.ONE, ctx.ZERO, ctx.ONE),
                      2: (ctx.DST_COLOR, ctx.ONE_MINUS_SRC_ALPHA, ctx.ZERO, ctx.ONE)}
        self._order_key = None
        self._runs = []
        self.hidden = set()                                                   # meshes the application hides (by index)

    # ------------------------------------------------------------------
    def _upload_state(self):
        m = self.m
        for i in range(m.n_meshes):
            c = self.counts[i]
            if not c:
                continue
            b = self.base[i]
            self.pos[b:b + c] = m.pos[i]
            op = float(m.opacity[i]) * float(m.mesh_user_opacity[i])
            if i in self.hidden:
                op = 0.0
            self.col[b:b + c] = op
            self.mul[b:b + c] = m.mul[i]
            self.scr[b:b + c] = m.scr[i]
        self.vbo_pos.write(self.pos.tobytes())
        self.vbo_col.write(self.col.tobytes())
        self.vbo_mul.write(self.mul.tobytes())
        self.vbo_scr.write(self.scr.tobytes())

    def _build_runs(self):
        """Draw order -> runs of meshes sharing texture, blend and mask; rebuilds the index buffer when that changes."""
        m = self.m
        vis = []
        for i in m.order:
            if not self.counts[i] or i in self.hidden:
                continue
            if m.opacity[i] * m.mesh_user_opacity[i] <= 0.001:
                continue
            vis.append(i)
        key = tuple(vis)
        if key == self._order_key:
            return
        self._order_key = key
        parts, runs, n = [], [], 0
        for i in vis:
            tri = self.idx[i] + self.base[i]
            sig = (int(m.texture_no[i]), int(m.blend_mode[i]), tuple(m.masks[i]), bool(m.inverted[i]) if m.masks[i] else False)
            if runs and runs[-1][0] == sig:
                runs[-1][2] += len(tri)
            else:
                runs.append([sig, n, len(tri)])
            parts.append(tri)
            n += len(tri)
        self._runs = runs
        if parts:
            self.ibo.write(np.concatenate(parts).astype(np.int32).tobytes())

    def _render_masks(self):
        """Every mask set into its tile (cleared to white; each mesh multiplies its channel by 1 - alpha)."""
        if not self.sets or not any(r[0][2] for r in self._runs):
            return
        ctx, m = self.ctx, self.m
        used = {r[0][2] for r in self._runs if r[0][2]}
        prev = ctx.active_framebuffer
        vp = (gl.GLint * 4)()                                   # the window's real GL viewport: arcade's screen buffer
        gl.glGetIntegerv(gl.GL_VIEWPORT, vp)                    # re-applies a 2x one on a Retina display when it is bound again
        saved = tuple(vp)
        self.mask_fbo.use()
        self.mask_fbo.clear(color_normalized=(1.0, 1.0, 1.0, 1.0))
        ts = self.MASK_SIZE // TILES
        ctx.enable(ctx.BLEND)
        ctx.blend_func = ctx.ZERO, ctx.ONE_MINUS_SRC_COLOR
        self.bounds = {}
        for s in used:
            k = self.sets[s]
            tile, ch = k % (TILES * TILES), k // (TILES * TILES)
            tx, ty = (tile % TILES) * ts, (tile // TILES) * ts
            pts = [m.pos[j] for j in s if self.counts[j]]
            if not pts:
                self.bounds[s] = (0.0, 0.0, 1.0, 1.0)
                continue
            allp = np.concatenate(pts)
            lo, hi = allp.min(0), allp.max(0)
            size = np.maximum(hi - lo, 1e-6)
            lo, size = _snap_bounds(lo - size * 0.05, hi + size * 0.05, ts)
            self.bounds[s] = (float(lo[0]), float(lo[1]), float(size[0]), float(size[1]))
            self.mask_fbo.viewport = (tx, ty, ts, ts)
            self.mask_fbo.scissor = (tx, ty, ts, ts)
            flag = [0.0] * 4
            flag[ch] = 1.0
            self.mprog['u_bounds'] = self.bounds[s]
            self.mprog['u_channel'] = tuple(flag)
            for j in s:
                if not self.counts[j]:
                    continue
                self.textures[m.texture_no[j]].use(0)
                self.mgeom.render(self.mprog, first=self.idx_off[j], vertices=len(self.idx[j]))
        self.mask_fbo.scissor = None
        prev.use()
        gl.glViewport(*saved)

    # ------------------------------------------------------------------
    def draw(self, xf):
        """xf = (sx, sy, ox, oy): clip position = canvas position * (sx, sy) + (ox, oy)."""
        ctx, m = self.ctx, self.m
        self._upload_state()
        self._build_runs()
        self._render_masks()
        ctx.enable(ctx.BLEND)
        self.prog['u_xf'] = xf
        self.prog['u_masked'] = 0
        self.prog['u_bounds'] = (0.0, 0.0, 1.0, 1.0)
        self.mask_tex.use(1)
        cur_blend = None
        for sig, first, n in self._runs:
            tex_no, blend, mset, inv = sig
            if blend != cur_blend:
                ctx.blend_func = self.blend[blend]
                cur_blend = blend
            self.textures[tex_no].use(0)
            if mset:
                k = self.sets[mset]
                tile, ch = k % (TILES * TILES), k // (TILES * TILES)
                f = 1.0 / TILES
                flag = [0.0] * 4
                flag[ch] = 1.0
                self.prog['u_masked'] = 2 if inv else 1
                self.prog['u_channel'] = tuple(flag)
                self.prog['u_tile'] = ((tile % TILES) * f, (tile // TILES) * f, f, f)
                self.prog['u_bounds'] = self.bounds.get(mset, (0.0, 0.0, 1.0, 1.0))
            else:
                self.prog['u_masked'] = 0
            self.geom.render(self.prog, first=first, vertices=n)
