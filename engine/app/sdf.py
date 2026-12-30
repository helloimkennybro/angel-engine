"""Anti-aliased rounded boxes from a distance function: one quad per box, any colour or alpha, no triangulation.
The Studio draws every button, row and field with this (the polygon route cost milliseconds per box and could not
blend translucent fills without double-darkening the corners)."""
from arcade.gl import geometry
from pyglet import gl

VERT = """
#version 330
uniform vec4 u_quad;
uniform vec2 u_fb;
in vec2 in_vert;
out vec2 v_p;
void main() {
    vec2 p = mix(u_quad.xy, u_quad.zw, in_vert * 0.5 + 0.5);
    v_p = p;
    gl_Position = vec4(p / u_fb * 2.0 - 1.0, 0.0, 1.0);
}
"""

FRAG = """
#version 330
uniform vec4 u_rect;      // l, b, r, t (framebuffer px)
uniform float u_rad;
uniform vec4 u_fill;      // premultiplied
uniform vec4 u_line;      // premultiplied
uniform float u_w;        // outline width, px
uniform float u_gloss;    // 0..1 white sheen on the upper half (gel)
in vec2 v_p;
out vec4 f;
void main() {
    vec2 c = (u_rect.xy + u_rect.zw) * 0.5;
    vec2 hs = (u_rect.zw - u_rect.xy) * 0.5;
    vec2 q = abs(v_p - c) - hs + u_rad;
    float d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - u_rad;
    float cover = clamp(0.5 - d, 0.0, 1.0);
    vec4 fill = u_fill * cover;
    if (u_gloss > 0.0) {
        float up = clamp((v_p.y - c.y) / max(hs.y, 1.0), 0.0, 1.0);
        float edge = clamp(-d / max(hs.y * 0.9, 1.0), 0.0, 1.0);
        float sheen = u_gloss * (0.55 * up * up + 0.35 * (1.0 - edge) * up);
        fill = vec4(fill.rgb + vec3(sheen) * cover * max(u_fill.a, 0.35), fill.a + sheen * 0.25 * cover);
    }
    float ring = cover * clamp(0.5 + (d + u_w), 0.0, 1.0);
    vec4 ln = u_line * ring * step(0.01, u_w);
    f = ln + fill * (1.0 - ln.a);
}
"""


def _premult(c):
    r, g, b = c[0] / 255.0, c[1] / 255.0, c[2] / 255.0
    a = (c[3] / 255.0) if len(c) > 3 else 1.0
    return r * a, g * a, b * a, a


class Boxes:
    def __init__(self, ctx):
        self.ctx = ctx
        self.quad = geometry.quad_2d_fs()
        self.prog = ctx.program(vertex_shader=VERT, fragment_shader=FRAG)

    def box(self, l, b, r, t, rad, fill, line=None, width=1.0, gloss=0.0):
        """Coordinates in framebuffer pixels."""
        ctx = self.ctx
        w, h = ctx.screen.size
        p = self.prog
        p['u_fb'] = (float(w), float(h))
        p['u_quad'] = (l - 2.0, b - 2.0, r + 2.0, t + 2.0)
        p['u_rect'] = (float(l), float(b), float(r), float(t))
        p['u_rad'] = float(max(0.0, min(rad, (r - l) / 2, (t - b) / 2)))
        p['u_fill'] = _premult(fill) if fill is not None else (0.0, 0.0, 0.0, 0.0)
        p['u_line'] = _premult(line) if line is not None else (0.0, 0.0, 0.0, 0.0)
        p['u_w'] = float(width) if line is not None else 0.0
        p['u_gloss'] = float(gloss)
        gl.glViewport(0, 0, int(w), int(h))
        ctx.enable(ctx.BLEND)
        prev = ctx.blend_func
        ctx.blend_func = ctx.ONE, ctx.ONE_MINUS_SRC_ALPHA
        self.quad.render(p)
        ctx.blend_func = prev
