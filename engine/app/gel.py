"""GelUI: software "liquid glass" for the arcade/OpenGL UI. Cheap, portable (plain GLSL 3.30, no OS effect, so it
looks the same on macOS and Windows), and built from open-source work rather than invented from scratch:

  * the glass shader is a port of the fragment shader in @ybouane/liquidglass (MIT, (c) its authors):
    rounded-rect SDF + bevel height field, biconvex (entry + exit) refraction, chromatic dispersion, edge-weighted
    sharp/blur mix, Fresnel, multi-light Blinn-Phong specular, inner stroke, rim light, shaped drop shadow.
    The approach (SDF bevel normals -> bent backdrop lookup) is the same one used by liquidGL (MIT).
  * the blur is a dual-Kawase chain (4 tiny downsamples + 2 upsamples), far cheaper than a wide Gaussian.

Per frame: one MSAA-resolving blit of what is drawn so far, ~6 small blur passes, then one quad per glass panel.
Coordinates: all GL framebuffer pixels, origin bottom-left, y up (the original shader is DOM y-down, so the
light directions and gradient signs below are flipped to match).
"""
from arcade.gl import geometry
from pyglet import gl

VERT = """
#version 330
in vec2 in_vert;
in vec2 in_uv;
out vec2 uv;
void main() { gl_Position = vec4(in_vert, 0.0, 1.0); uv = in_uv; }
"""

DOWN = """
#version 330
uniform sampler2D u_tex;
uniform vec2 u_texel;
in vec2 uv;
out vec4 f;
void main() {
    vec4 s = texture(u_tex, uv) * 4.0;
    s += texture(u_tex, uv + vec2(-u_texel.x, -u_texel.y));
    s += texture(u_tex, uv + vec2( u_texel.x, -u_texel.y));
    s += texture(u_tex, uv + vec2(-u_texel.x,  u_texel.y));
    s += texture(u_tex, uv + vec2( u_texel.x,  u_texel.y));
    f = s / 8.0;
}
"""

UP = """
#version 330
uniform sampler2D u_tex;
uniform vec2 u_texel;
in vec2 uv;
out vec4 f;
void main() {
    vec2 h = u_texel * 0.5;
    vec4 s = texture(u_tex, uv + vec2(-h.x * 2.0, 0.0));
    s += texture(u_tex, uv + vec2(-h.x,  h.y)) * 2.0;
    s += texture(u_tex, uv + vec2(0.0,  h.y * 2.0));
    s += texture(u_tex, uv + vec2( h.x,  h.y)) * 2.0;
    s += texture(u_tex, uv + vec2( h.x * 2.0, 0.0));
    s += texture(u_tex, uv + vec2( h.x, -h.y)) * 2.0;
    s += texture(u_tex, uv + vec2(0.0, -h.y * 2.0));
    s += texture(u_tex, uv + vec2(-h.x, -h.y)) * 2.0;
    f = s / 12.0;
}
"""

GLASS_VERT = """
#version 330
uniform vec4 u_quad;      // l, b, r, t of the shadow-expanded quad, fb px
uniform vec2 u_fb;
in vec2 in_vert;
void main() {
    vec2 p = mix(u_quad.xy, u_quad.zw, in_vert * 0.5 + 0.5);
    gl_Position = vec4(p / u_fb * 2.0 - 1.0, 0.0, 1.0);
}
"""

GLASS = """
#version 330
uniform sampler2D u_bg;       // the scene, sharp
uniform sampler2D u_blurTex;  // the scene, blurred
uniform vec4  u_rect;         // l, b, r, t of the glass, fb px
uniform vec2  u_fb;
uniform float u_radius;       // corner radius, px
uniform float u_zr;           // bevel width / z radius, px
uniform float u_refract;      // peak rim displacement, px
uniform float u_chroma;       // dispersion, 0..1
uniform float u_frost;        // 0 clear .. 1 fully blurred body
uniform float u_sat;          // saturation lift (0.45 ~ css saturate(1.45))
uniform float u_bright;
uniform vec4  u_tint;         // rgb 0..1, mix amount
uniform float u_edgeHL;       // rim / stroke strength
uniform float u_inner;        // inner shading: darker toward the lower rim, so the body reads as a convex gel bead
uniform float u_adapt;        // extra tint over dark backdrops, so text on the glass stays readable
uniform float u_spec;
uniform float u_fresnel;
uniform float u_alpha;
uniform float u_shadowAlpha;
uniform float u_shadowSpread; // px
uniform float u_shadowOffY;   // px, negative = down
out vec4 f;

float rrSDF(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - b + vec2(r);
    return min(max(q.x, q.y), 0.0) + length(max(q, vec2(0.0))) - r;
}
float bevelHeight(float d, float zR) {               // half-circle profile: steep at the rim, flat in the middle
    if (d <= 0.0) return 0.0;
    if (d >= zR) return zR;
    return sqrt(d * (2.0 * zR - d));
}
float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }

void main() {
    vec2 c = 0.5 * (u_rect.xy + u_rect.zw);
    vec2 hs = 0.5 * (u_rect.zw - u_rect.xy);
    vec2 lp = gl_FragCoord.xy - c;                    // px from the panel centre, y up
    float r = min(u_radius, min(hs.x, hs.y));
    float sdf = rrSDF(lp, hs, r);

    // ---- drop shadow (outside + under the glass)
    float sdS = rrSDF(lp - vec2(0.0, u_shadowOffY), hs, r);
    float dS = max(sdS - 1.0, 0.0);
    float spread = max(u_shadowSpread, 1.0);
    float shadow = (exp(-dS * dS / (spread * spread)) * 0.65 + exp(-dS * 0.08 / max(spread * 0.04, 0.01)) * 0.35)
                   * u_shadowAlpha;

    float mask = 1.0 - smoothstep(-1.5, 0.5, sdf);
    if (mask <= 0.002) { f = vec4(0.0, 0.0, 0.0, shadow * u_alpha); return; }

    float zR = max(u_zr, 2.0);
    float inside = max(-sdf, 0.0);
    float maxD = min(hs.x, hs.y);
    float edge = smoothstep(maxD * 0.35, 0.0, inside);

    // ---- surface normal from the bevel height field
    float e = 2.0;
    float hC = bevelHeight(inside, zR);
    float hR = bevelHeight(-rrSDF(lp + vec2(e, 0.0), hs, r), zR);
    float hL = bevelHeight(-rrSDF(lp - vec2(e, 0.0), hs, r), zR);
    float hU = bevelHeight(-rrSDF(lp + vec2(0.0, e), hs, r), zR);
    float hD = bevelHeight(-rrSDF(lp - vec2(0.0, e), hs, r), zR);
    vec2 hGrad = vec2(hR - hL, hU - hD) / (2.0 * e);
    float gmag = length(hGrad);
    if (gmag > 1.6) hGrad *= 1.6 / gmag;             // tame the infinite slope right at the rim
    vec3 N = normalize(vec3(-hGrad, 1.0));
    float depth = smoothstep(0.0, zR, inside);

    // ---- biconvex refraction: bend the backdrop lookup (entry + exit surface + through-glass term)
    float refrPow = 1.0 - 1.0 / 1.5;
    float thickNorm = (hC * 2.0) / max(zR * 2.0, 1.0);
    vec2 refrPx = hGrad * refrPow * (2.0 + thickNorm * 0.5) * (u_refract / 1.5);
    refrPx += (-lp / max(hs, vec2(1.0))) * (u_refract * 0.09) * depth;      // gentle overall magnification
    vec2 base = gl_FragCoord.xy + refrPx + (vec2(hash(lp * 0.08), hash(lp * 0.08 + 37.0)) - 0.5) * 0.8;

    // ---- chromatic dispersion, strongest on the bevel
    float caS = u_chroma * 9.0 * (edge * 0.7 + 0.3);
    vec2 caD = N.xy * caS;
    vec2 u0 = (base + caD) / u_fb, u1 = base / u_fb, u2 = (base - caD) / u_fb;
    vec3 sharp = vec3(texture(u_bg, u0).r, texture(u_bg, u1).g, texture(u_bg, u2).b);
    vec3 blur  = vec3(texture(u_blurTex, u0).r, texture(u_blurTex, u1).g, texture(u_blurTex, u2).b);
    vec3 col = mix(sharp, blur, clamp(u_frost * (1.0 - edge * 0.35), 0.0, 1.0));

    col *= 1.0 + u_bright;
    float lum = dot(col, vec3(0.299, 0.587, 0.114));
    col = mix(vec3(lum), col, 1.0 + u_sat);
    col = mix(col, u_tint.rgb, clamp(u_tint.a + u_adapt * (1.0 - dot(col, vec3(0.299, 0.587, 0.114))), 0.0, 0.9));
    col *= 1.0 + 0.04 * depth;
    float botk = clamp(-lp.y / max(hs.y, 1.0), 0.0, 1.0);
    col *= 1.0 - u_inner * edge * (0.35 + 0.65 * botk);                       // soft shade hugging the lower rim
    col = mix(col, col * (0.82 + 0.18 * u_tint.rgb), u_inner * 2.5 * depth * (1.0 - edge));   // body takes the tint's colour

    // ---- light: fresnel, 3-4 specular lobes (key light upper-left), inner stroke, rim, glow
    float fres = pow(1.0 - abs(N.z), 4.0) * u_fresnel;
    vec3 V = vec3(0.0, 0.0, 1.0);
    vec3 L1 = normalize(vec3(-0.45, 0.70, 1.0));
    float sp1 = pow(max(dot(N, normalize(L1 + V)), 0.0), 90.0);
    vec3 L2 = normalize(vec3(0.35, -0.50, 1.0));
    float sp2 = pow(max(dot(N, normalize(L2 + V)), 0.0), 50.0) * 0.30;
    vec3 L3 = normalize(vec3(-0.1, 0.3, 1.0));
    float spB = pow(max(dot(N, L3), 0.0), 6.0) * 0.10;
    vec3 L4 = normalize(vec3(0.0, 0.9, 0.4));
    float sp4 = pow(max(dot(N, normalize(L4 + V)), 0.0), 120.0) * 0.60;
    float totalSpec = (sp1 + sp2 + spB + sp4) * u_spec;

    float stroke = smoothstep(-2.5, -1.5, sdf) * (1.0 - smoothstep(-1.0, 0.0, sdf));
    stroke *= 0.45 + 0.55 * (0.5 + 0.5 * (lp.y / max(hs.y, 1.0)));          // brighter along the top
    float rim = edge * u_edgeHL * 0.22;
    float glow = smoothstep(7.0, 0.0, inside) * u_edgeHL * 0.15;

    vec3 fin = col + vec3(totalSpec) + vec3(rim + glow) + vec3(stroke * u_edgeHL * 0.62);
    fin += vec3((N.y * 0.5 + 0.5) * fres * 0.08);
    fin = mix(fin, vec3(1.0), fres * 0.2);
    fin += (hash(gl_FragCoord.xy) - 0.5) / 255.0;                           // dither

    float a = mask * u_alpha;
    // premultiplied: glass over its own shadow
    f = vec4(clamp(fin, 0.0, 1.0) * a, a) + (1.0 - a) * vec4(0.0, 0.0, 0.0, shadow * u_alpha);
}
"""


class Gel:
    LEVELS = 4

    def __init__(self, ctx):
        self.ctx = ctx
        self.quad = geometry.quad_2d_fs()
        self.p_down = ctx.program(vertex_shader=VERT, fragment_shader=DOWN)
        self.p_up = ctx.program(vertex_shader=VERT, fragment_shader=UP)
        self.p_glass = ctx.program(vertex_shader=GLASS_VERT, fragment_shader=GLASS)
        self.size = None
        self.captured = False
        self.frame = 0
        self.cap_frame = -1

    # ---------------------------------------------------------------- resources
    def _tex(self, w, h):
        c = self.ctx
        return c.texture((max(w, 1), max(h, 1)), components=4, filter=(c.LINEAR, c.LINEAR),
                         wrap_x=c.CLAMP_TO_EDGE, wrap_y=c.CLAMP_TO_EDGE)

    def _ensure(self, w, h):
        if self.size == (w, h):
            return
        self.size = (w, h)
        self.full = self._tex(w, h)
        self.fbo_full = self.ctx.framebuffer(color_attachments=[self.full])
        self.down = []                                   # 1/2, 1/4, 1/8, 1/16
        for i in range(1, self.LEVELS + 1):
            t = self._tex(w >> i, h >> i)
            self.down.append((t, self.ctx.framebuffer(color_attachments=[t])))
        self.up = []                                     # 1/8, 1/4
        for i in (self.LEVELS - 1, self.LEVELS - 2):
            t = self._tex(w >> i, h >> i)
            self.up.append((t, self.ctx.framebuffer(color_attachments=[t])))
        self.blur = self.up[-1][0]

    def _pass(self, prog, src, dst):
        tex, _ = src
        _, fbo = dst
        fbo.use()
        tex.use(0)
        prog['u_tex'] = 0
        prog['u_texel'] = (1.0 / tex.width, 1.0 / tex.height)
        self.quad.render(prog)

    # ---------------------------------------------------------------- per frame
    def release(self):
        """Give the video memory back (the Advanced setting 'Glass effects' turned off)."""
        for obj in ([self.full, self.fbo_full] if getattr(self, 'full', None) is not None else []) \
                + [x for pair in (self.down + self.up if getattr(self, 'down', None) is not None else []) for x in pair]:
            try:
                obj.delete()
            except Exception:
                pass
        self.full = self.fbo_full = None
        self.down, self.up, self.blur, self.size, self.captured = [], [], None, None, False

    def new_frame(self):
        self.frame += 1

    def ensure(self):
        """Capture only if nothing was captured yet this frame (small controls that don't sit on other glass)."""
        if self.cap_frame != self.frame:
            self.capture()

    def capture(self):
        """Resolve what has been drawn so far and blur it. Call once before drawing glass."""
        ctx = self.ctx
        w, h = ctx.screen.size
        self._ensure(w, h)
        vp, sc = (gl.GLint * 4)(), (gl.GLint * 4)()
        gl.glGetIntegerv(gl.GL_VIEWPORT, vp)               # arcade's screen.use() re-applies a viewport it has
        gl.glGetIntegerv(gl.GL_SCISSOR_BOX, sc)            # already scaled by the retina ratio (2x too big):
        # the window's own framebuffer has no colour attachment, so arcade's copy_framebuffer can't read it:
        # blit from GL_BACK ourselves (this also resolves the 4x MSAA samples into the plain texture)
        src = getattr(ctx.screen.glo, 'value', 0)
        gl.glBindFramebuffer(gl.GL_READ_FRAMEBUFFER, src)
        gl.glBindFramebuffer(gl.GL_DRAW_FRAMEBUFFER, self.fbo_full.glo.value)
        gl.glReadBuffer(gl.GL_BACK)
        gl.glBlitFramebuffer(0, 0, w, h, 0, 0, w, h, gl.GL_COLOR_BUFFER_BIT, gl.GL_NEAREST)
        ctx.disable(ctx.BLEND)
        src = (self.full, None)
        for lvl in self.down:
            self._pass(self.p_down, src, lvl)
            src = lvl
        self._pass(self.p_up, self.down[-1], self.up[0])
        self._pass(self.p_up, self.up[0], self.up[1])
        ctx.screen.use(force=True)
        gl.glViewport(*vp)                                  # ...so put back what the app had before the capture
        gl.glScissor(*sc)
        ctx.enable(ctx.BLEND)
        self.captured = True
        self.cap_frame = self.frame

    def draw(self, rect, rad, tint, alpha=1.0, edge=30.0, refract=24.0, disp=0.35, shadow=0.33, frost=0.85,
             sat=0.45, bright=0.0, rim=1.0, spec=0.6, fresnel=0.7, spread=44.0, drop=-18.0, adapt=0.0, inner=0.10):
        """rect = (l, b, r, t) in framebuffer pixels; rad/edge/refract/spread/drop are pixels.
        tint = (r, g, b 0-255, strength 0-1)."""
        ctx = self.ctx
        w, h = ctx.screen.size
        l, b, r, t = rect
        m = spread * 2.4 + abs(drop) + 4.0
        pg = self.p_glass
        self.full.use(0)
        self.blur.use(1)
        pg['u_bg'] = 0
        pg['u_blurTex'] = 1
        pg['u_fb'] = (float(w), float(h))
        pg['u_quad'] = (l - m, b - m, r + m, t + m)
        pg['u_rect'] = (float(l), float(b), float(r), float(t))
        pg['u_radius'], pg['u_zr'], pg['u_refract'] = float(rad), float(edge), float(refract)
        pg['u_chroma'], pg['u_frost'], pg['u_sat'], pg['u_bright'] = float(disp), float(frost), float(sat), float(bright)
        tr, tg, tb, ta = tint                                # callers pass 0-255 colour + 0-1 strength
        pg['u_tint'] = (tr / 255.0, tg / 255.0, tb / 255.0, float(ta))
        pg['u_edgeHL'], pg['u_spec'], pg['u_fresnel'], pg['u_alpha'] = float(rim), float(spec), float(fresnel), float(alpha)
        pg['u_shadowAlpha'], pg['u_shadowSpread'], pg['u_shadowOffY'] = float(shadow), float(spread), float(drop)
        pg['u_adapt'] = float(adapt)
        pg['u_inner'] = float(inner)
        gl.glViewport(0, 0, int(w), int(h))                 # the quad maths assume the viewport is the whole framebuffer
        ctx.enable(ctx.BLEND)                               # a shared capture skips capture()'s own re-enable
        prev = ctx.blend_func
        ctx.blend_func = ctx.ONE, ctx.ONE_MINUS_SRC_ALPHA   # true premultiplied alpha (arcade's own constant is additive)
        self.quad.render(pg)
        ctx.blend_func = prev
