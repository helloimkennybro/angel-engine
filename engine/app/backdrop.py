"""Backdrop: a sleek procedural background for a character that has no room of its own (a Live2D / VTuber model).

One full-screen quad, one fragment shader (plain GLSL 3.30, the same on macOS, Windows and Linux): a soft vertical gradient,
a wide glow behind where she stands, a few slowly drifting soft light discs (bokeh), a vignette, and a little dither so the
gradient never bands. Drawn behind the model, so it also becomes part of what the glass UI blurs.

Configured per character in character.json "stage" -> "BACKDROP" (every key optional):
    {"top": "#f4f1f8", "bottom": "#e3d6e6", "glow": "#f2b8c6", "bokeh": "#ffffff",
     "glow_strength": 0.55, "bokeh_strength": 0.35, "vignette": 0.18, "speed": 1.0, "glow_at": [0.5, 0.58]}
A plain "BACKGROUND": "#rrggbb" with no BACKDROP gets a gradient derived from that colour. B toggles it like any background."""
import time

from arcade.gl import geometry

VERT = '''#version 330
in vec2 in_vert;
out vec2 uv;
void main() { uv = in_vert * 0.5 + 0.5; gl_Position = vec4(in_vert, 0.0, 1.0); }
'''

FRAG = '''#version 330
in vec2 uv;
out vec4 out_color;
uniform vec2 u_res;
uniform float u_time;
uniform vec3 u_top;
uniform vec3 u_bottom;
uniform vec3 u_glow;
uniform vec3 u_bokeh;
uniform vec2 u_glow_at;
uniform vec4 u_params;            // glow strength, bokeh strength, vignette, speed

float hash(float n) { return fract(sin(n * 127.1) * 43758.5453); }

void main() {
    float aspect = u_res.x / u_res.y;
    vec2 p = vec2(uv.x * aspect, uv.y);
    vec3 col = mix(u_bottom, u_top, smoothstep(0.0, 1.0, uv.y));

    vec2 g = vec2(u_glow_at.x * aspect, u_glow_at.y);
    float d = length((p - g) * vec2(0.85, 1.0));
    col += u_glow * (u_params.x * (exp(-d * d * 3.2) * 0.75 + exp(-d * 1.4) * 0.25));

    float t = u_time * u_params.w;
    float bok = 0.0;
    for (int i = 0; i < 9; i++) {
        float fi = float(i);
        float sz = 0.045 + hash(fi + 3.0) * 0.07;
        vec2 c = vec2(hash(fi + 11.0) * aspect, hash(fi + 29.0));
        c.x += sin(t * (0.05 + hash(fi + 5.0) * 0.07) + fi * 2.1) * 0.12;
        c.y = fract(c.y + t * (0.006 + hash(fi + 17.0) * 0.012));           // drifts slowly upward and wraps
        float edge = smoothstep(0.0, 0.12, c.y) * (1.0 - smoothstep(0.88, 1.0, c.y));
        float r = length(p - c) / sz;
        float disc = smoothstep(1.0, 0.82, r) * (0.55 + 0.45 * smoothstep(0.55, 1.0, r));   // a soft disc with a brighter rim
        bok += disc * edge * (0.45 + 0.55 * hash(fi + 41.0));
    }
    col += u_bokeh * bok * u_params.y * 0.28;

    float vig = smoothstep(0.35, 1.25, length((uv - 0.5) * vec2(1.0, 0.9)) * 1.6);
    col *= 1.0 - u_params.z * vig;
    col += (hash(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) - 0.5) / 255.0;        // dither: no banding in the soft gradient
    out_color = vec4(clamp(col, 0.0, 1.0), 1.0);
}
'''


def _rgb(value, default):
    try:
        v = str(value).lstrip('#')
        return tuple(int(v[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except (ValueError, TypeError, IndexError):
        return default


def from_stage(backdrop, background):
    """The settings the shader needs from a stage's BACKDROP (a dict) or, failing that, its flat BACKGROUND colour. None = no backdrop."""
    if isinstance(backdrop, dict):
        cfg = dict(backdrop)
    elif background:
        base = _rgb(background, (0.9, 0.92, 0.96))
        cfg = {'top': '#%02x%02x%02x' % tuple(int(min(1.0, c * 1.04 + 0.02) * 255) for c in base),
               'bottom': '#%02x%02x%02x' % tuple(int(max(0.0, c * 0.93) * 255) for c in base)}
    else:
        return None
    top = _rgb(cfg.get('top'), (0.93, 0.94, 0.97))
    bottom = _rgb(cfg.get('bottom'), (0.85, 0.88, 0.94))
    return {
        'top': top, 'bottom': bottom,
        'glow': _rgb(cfg.get('glow'), (0.62, 0.74, 0.96)),
        'bokeh': _rgb(cfg.get('bokeh'), (1.0, 1.0, 1.0)),
        'glow_at': tuple(cfg.get('glow_at') or (0.5, 0.56)),
        'params': (float(cfg.get('glow_strength', 0.5)), float(cfg.get('bokeh_strength', 0.35)),
                   float(cfg.get('vignette', 0.16)), float(cfg.get('speed', 1.0))),
    }


class Backdrop:
    def __init__(self, ctx):
        self.ctx = ctx
        self.program = ctx.program(vertex_shader=VERT, fragment_shader=FRAG)
        self.quad = geometry.quad_2d_fs()
        self.cfg = None
        self.t0 = time.perf_counter()

    def configure(self, backdrop, background):
        self.cfg = from_stage(backdrop, background)

    def draw(self, size):
        if not self.cfg:
            return
        c, p = self.cfg, self.program
        p['u_res'] = (float(size[0]), float(size[1]))
        p['u_time'] = time.perf_counter() - self.t0
        p['u_top'], p['u_bottom'], p['u_glow'], p['u_bokeh'] = c['top'], c['bottom'], c['glow'], c['bokeh']
        p['u_glow_at'] = c['glow_at']
        p['u_params'] = c['params']
        self.ctx.disable(self.ctx.BLEND)
        self.quad.render(p)
        self.ctx.enable(self.ctx.BLEND)
