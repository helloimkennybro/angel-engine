"""The desktop assistant's UI: the character is the centerpiece, the interface stays light around her.

    top left    ☰  chats drawer (slides in from the left): new chat, search, recent chats, a chat's messages
    top right   ⚙  settings (a card over the scene): General, Appearance, Voice & Mic, Character, About
    center      the character + a speech card with what she says
    bottom      chat bar: status, message field, microphone, send

Look: warm neutrals, a restrained accent, thin borders, and quiet rounded surfaces.

How it draws:
  - Text is rasterised at the screen's real pixel density. pyglet sizes text in points but renders the glyphs
    at 1x, so on Retina the GPU stretched them 2x (blurry). Txt renders at size x pixel ratio and draws in a
    pixel-unit view.
  - Shapes are recorded each frame into Layers; a layer rebuilds its GPU shape list only when its recorded
    shapes change, so a still UI costs one draw call per layer. Animated bits (caret, pulses) draw live.

The window owns behaviour; it passes in on_send(text), on_mic(audio16k) and on_setting(key, value).
Chats and settings are kept in data/ (JSON). Her name and club text come from her character.json "ui".
"""
import json
import math
import os
import re
import sys
import threading
import time
import urllib.parse
import uuid
import colorsys

import arcade
import numpy as np
import pyglet
from engine.app import ui_params
from arcade import shape_list as sl
from pyglet.math import Mat4, Vec3

# ---- look ---------------------------------------------------------------------------------------------------------
PALETTE = {
    'canvas': (247, 246, 242),
    'surface': (255, 254, 251),
    'surface_alt': (241, 239, 233),
    'ink': (55, 58, 54),
    'muted': (132, 133, 125),
    'line': (226, 224, 217),
    'accent': (73, 132, 232),
    'accent_soft': (220, 232, 251),
    'danger': (174, 91, 83),
    'white': (255, 255, 255),
}
BLUE = PALETTE['accent']
BLUE_2 = PALETTE['accent']
SKY = PALETTE['accent_soft']
ICE = PALETTE['surface_alt']
WHITE = PALETTE['surface']
NAVY = PALETTE['ink']
MUTED = PALETTE['muted']
LINE = PALETTE['line']
GREY = PALETTE['ink']
RED = PALETTE['danger']
ACCENT_TEXT = PALETTE['white']
GEL_TINT = (255, 255, 255, 0.16)                  # glass body tint: warm white at 52%
ACCENT_PRESETS = (
    ('Blue', '#4984E8'), ('Indigo', '#705FCE'), ('Violet', '#9A68C7'), ('Rose', '#D36F91'),
    ('Coral', '#D97862'), ('Amber', '#C28A3D'), ('Sage', '#579777'), ('Teal', '#438E9A'),
)


def parse_hex_color(value):
    if not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
        return None
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))


def apply_accent(value):
    """Apply a saved hex accent to the shared UI palette and choose readable accent text."""
    global BLUE, BLUE_2, SKY, ACCENT_TEXT
    color = parse_hex_color(value)
    if color is None:
        return False
    PALETTE['accent'] = color
    PALETTE['accent_soft'] = tuple(round(255 + (channel - 255) * 0.16) for channel in color)
    BLUE = BLUE_2 = color
    SKY = PALETTE['accent_soft']
    linear = tuple((channel / 255 / 12.92 if channel / 255 <= 0.04045 else
                    ((channel / 255 + 0.055) / 1.055) ** 2.4) for channel in color)
    luminance = sum(channel * weight for channel, weight in zip(linear, (0.2126, 0.7152, 0.0722)))
    ink_linear = tuple((channel / 255 / 12.92 if channel / 255 <= 0.04045 else
                        ((channel / 255 + 0.055) / 1.055) ** 2.4) for channel in PALETTE['ink'])
    ink_luminance = sum(channel * weight for channel, weight in zip(ink_linear, (0.2126, 0.7152, 0.0722)))
    dark_contrast = (luminance + 0.05) / (ink_luminance + 0.05)
    light_contrast = 1.05 / (luminance + 0.05)
    ACCENT_TEXT = PALETTE['ink'] if dark_contrast >= light_contrast else PALETTE['white']
    STATUS.update({'ok': BLUE, 'busy': BLUE_2, 'rec': BLUE, 'load': MUTED, 'off': MUTED})
    return True

from engine.app import fonts
DISPLAY = list(fonts.stack('Avenir Next', 'Segoe UI', 'Helvetica Neue', 'Arial'))
BODY = list(fonts.stack('Hiragino Sans', 'Yu Gothic UI', 'Meiryo UI', 'Meiryo', 'Noto Sans CJK JP', 'Segoe UI', 'Arial'))

STATUS = {'ok': BLUE, 'busy': BLUE_2, 'rec': BLUE, 'load': MUTED, 'off': MUTED}
BRAND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'assets', 'brand'))

from engine import eco, pack
from engine.app import pick
from engine.paths import DATA as DATA_DIR
from engine.app.docks import DockMixin
from engine.app.ui_gallery import GalleryMixin


def _catalog_models():
    from engine.llm.catalog import models
    return models()


def _model_installed(entry):
    from engine.llm.catalog import installed
    return installed(entry)


DEFAULTS = {'bubble': True, 'save': True, 'background': True, 'speak': True, 'lecture': False, 'first_phrase': False,
            'voice': 1.0, 'music': 1.0, 'follow': True, 'touch': True,
            'character': None, 'accent': '#4984E8', 'accent_follow': True, 'subtitles': 'Both', 'bg_image': '', 'music_file': '', 'menu_track': '',  # selected UI accent
            # Advanced (sliders hold 0..1; SLIDER_RANGE says what that means)
            'glass': True, 'skip_intro': False, 'smooth_edges': False, 'eco': 'auto', 'eco_told': False,
            'frame_rate': 0.78, 'card_speed': 0.29, 'card_stay': 0.2, 'zoom_max': 0.38}

# slider key -> (low, high, text): the real value is low + v * (high - low)
SLIDER_RANGE = {'frame_rate': (30, 120, '{:.0f} fps'), 'card_speed': (6, 40, '{:.0f} chars/s'),
                'card_stay': (0.5, 3.0, '{:.1f}x'), 'zoom_max': (1.5, 8.0, '{:.1f}x')}


def slider_value(settings, key):
    """A setting's real value (a slider key goes through SLIDER_RANGE; others are returned as they are)."""
    v = settings.get(key, DEFAULTS[key])
    if key in SLIDER_RANGE:
        lo, hi, _ = SLIDER_RANGE[key]
        return lo + min(max(float(v), 0.0), 1.0) * (hi - lo)
    return v

TAG = re.compile(r'\[\s*([A-Za-z_]+)(?:\s*[:\s]\s*([0-9]*\.?[0-9]+))?\s*\]')
CJK = re.compile(r'[⺀-￿]')
# Japanese line breaking (kinsoku): these never start a line, these never end one; 。、 may hang past the margin
NO_START = set('、。，．,.・：；:;？！?!ー〜～…‥」』）)】〉》〕］]｝}ゝゞヽヾ々ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ')
NO_END = set('「『（(【〈《〔［[｛{')
HANG = set('、。，．,.')
TOKEN = re.compile(r'[A-Za-z0-9\'’\-]+|\s|.', re.S)   # Latin words and numbers stay whole


def kinsoku_wrap(text, advance, width):
    """text with line breaks at width (advance(token) -> its width): Japanese rules, Latin words kept whole."""
    out = []
    for para in text.split('\n'):
        lines, line, w = [], [], 0.0
        tokens = []
        for token in TOKEN.findall(para):
            if not token.isspace() and len(token) > 1 and advance(token) > width:
                tokens.extend(token)
            else:
                tokens.append(token)
        for tok in tokens:
            tw = advance(tok)
            if line and w + tw > width and not tok.isspace() and not (tok in HANG and w <= width):
                carry = []                           # what moves down with tok: no closing mark starts the line,
                if tok in NO_START:                  # no opening one ends the last
                    while line and len(line) > 1 and (carry[:1] or [tok])[0] in NO_START:
                        carry.insert(0, line.pop())
                while len(line) > 1 and line[-1] in NO_END:
                    carry.insert(0, line.pop())
                while line and line[-1].isspace():
                    line.pop()
                lines.append(''.join(line))
                line = carry
                w = sum(advance(t) for t in line)
            if not line and tok.isspace():
                continue                             # (no leading space on a wrapped line)
            line.append(tok)
            w += tw
        lines.append(''.join(line))
        out.append('\n'.join(lines))
    return '\n'.join(out)


def strip_tags(text):
    """'[happy 0.7]はい' -> 'はい' (what she says, without the emotion tags)."""
    return re.sub(r'\s+', ' ', TAG.sub('', text)).strip()


def ui_text(key, **kw):
    """The character's UI text (character.json "ui"), {name} filled in."""
    c = pack.current()
    return c.cfg['ui'][key].format(name=c.cfg['name'], **kw)


def a(c, alpha=255):
    return (c[0], c[1], c[2], int(max(0, min(255, alpha))))


def mix(c1, c2, t):
    return tuple(int(round(c1[i] + (c2[i] - c1[i]) * t)) for i in range(4))


def ease(p):
    return p * p * (3 - 2 * p)


def inside(x, y, r):
    return r[0] <= x <= r[2] and r[1] <= y <= r[3]


def rounded(l, b, r, t, rad, seg=6):
    """Points of a rounded rectangle, counter-clockwise."""
    rad = max(0.0, min(rad, (r - l) / 2, (t - b) / 2))
    pts = []
    for cx, cy, a0 in ((r - rad, t - rad, 0), (l + rad, t - rad, 90), (l + rad, b + rad, 180), (r - rad, b + rad, 270)):
        for i in range(seg + 1):
            ang = math.radians(a0 + 90 * i / seg)
            pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    return pts


def slanted(l, b, r, t, lean, rad, seg=5):
    """Points of a card leaning right (a parallelogram: the top edge shifted `lean` to the right of the bottom
    edge, as the game's portrait cards), corners rounded by rad, counter-clockwise."""
    corners = [(l, b), (r - lean, b), (r, t), (l + lean, t)]
    pts = []
    for i, (cx, cy) in enumerate(corners):
        px, py = corners[i - 1]
        nx, ny = corners[(i + 1) % 4]
        d0, d1 = math.hypot(px - cx, py - cy), math.hypot(nx - cx, ny - cy)
        k = min(rad, d0 / 2, d1 / 2)
        a0 = (cx + (px - cx) * k / d0, cy + (py - cy) * k / d0)      # the corner cut, rounded (quadratic)
        a1 = (cx + (nx - cx) * k / d1, cy + (ny - cy) * k / d1)
        for j in range(seg + 1):
            u = j / seg
            pts.append(((1 - u) ** 2 * a0[0] + 2 * u * (1 - u) * cx + u * u * a1[0],
                        (1 - u) ** 2 * a0[1] + 2 * u * (1 - u) * cy + u * u * a1[1]))
    return pts


def card_texture(path, w, h, lean, rad):
    """The thumbnail at path, cover-cropped to w x h pixels and cut to the slanted card's shape (transparent
    outside), as an arcade texture; None if it can't be read."""
    from PIL import Image, ImageDraw
    try:
        img = Image.open(path).convert('RGBA')
    except (OSError, ValueError):
        return None
    sc = max(w / img.width, h / img.height)
    img = img.resize((max(w, round(img.width * sc)), max(h, round(img.height * sc))), Image.LANCZOS)
    x0, y0 = (img.width - w) // 2, (img.height - h) // 2
    img = img.crop((x0, y0, x0 + w, y0 + h))
    ss = 4                                           # the mask drawn 4x and scaled down: smooth edges
    mask = Image.new('L', (w * ss, h * ss), 0)
    pts = [(x * ss, (h - y) * ss) for x, y in slanted(0, 0, w, h, lean, rad, 8)]
    ImageDraw.Draw(mask).polygon(pts, fill=255)
    mask = mask.resize((w, h), Image.LANCZOS)
    img.putalpha(Image.fromarray((np.asarray(img)[..., 3].astype(np.float32) * np.asarray(mask) / 255).astype(np.uint8)))
    return arcade.Texture(img, hash='card:%s:%dx%d' % (path, w, h))


def cog(cx, cy, outer, root, teeth=8):
    """A cog outline: `teeth` trapezoid teeth between the root and outer radius."""
    pts = []
    for i in range(teeth):
        a0 = i * 2 * math.pi / teeth
        step = 2 * math.pi / teeth
        for da, rad in ((-0.30 * step, root), (-0.17 * step, outer), (0.17 * step, outer), (0.30 * step, root)):
            pts.append((cx + rad * math.cos(a0 + da), cy + rad * math.sin(a0 + da)))
    return pts


def circle(cx, cy, r, n=28):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def stamp(t):
    lt, now = time.localtime(t), time.localtime()
    if lt[:3] == now[:3]:
        return time.strftime('%H:%M', lt)
    return f"{time.strftime('%b', lt)} {lt.tm_mday}"


# ---- drawing primitives -------------------------------------------------------------------------------------------

class Txt:
    """A label rendered at the display's pixel density. Positions and sizes are in points."""

    def __init__(self, ui, text='', size=12, color=NAVY, font=BODY, weight='normal', italic=False,
                 anchor_x='left', anchor_y='baseline', width=None):
        self.ui, self._text = ui, text
        self.style = dict(size=size, font=font, weight=weight, italic=italic, anchor_x=anchor_x, anchor_y=anchor_y)
        self.width, self.color = width, a(color)
        self.label, self.k, self._color, self._fs = None, None, None, None

    def set(self, text):
        if text != self._text:
            self._text = text
            if self.label is not None:
                if self.width is not None:
                    self.label = None                 # rewrap (char vs word wrap depends on the text)
                else:
                    self.label.text = text
        return self

    @property
    def text(self):
        return self._text

    def _ensure(self):
        k = self.ui.k
        fs = ui_params.get('font_scale')
        if self.label is None or self.k != k or self._fs != fs:
            s, ml = self.style, self.width is not None
            self.k, self._color, self._fs = k, self.color, fs
            z = k * fs                               # (a word's size in pixels: the interface size, then the text size)
            text, width = self._text, int(self.width * k) if ml else None
            if ml and CJK.search(text):              # Japanese has no spaces: broken here by its own rules (pyglet's
                font = pyglet.font.load(s['font'], s['size'] * z, weight=s['weight'], italic=s['italic'])
                cache = {}                           # char wrap put a lone 。 on a line of its own)

                def advance(tok):
                    if tok not in cache:
                        glyphs, offsets = font.get_glyphs(tok)
                        cache[tok] = sum(g.advance for g in glyphs)
                    return cache[tok]
                text = kinsoku_wrap(text, advance, width)
                width = int(width + 3 * s['size'] * z)   # (room for a hanging 。 and measuring slack: no rewrap)
            self.label = pyglet.text.Label(text, font_name=s['font'], font_size=s['size'] * z, weight=s['weight'],
                                           italic=s['italic'], color=self.color, anchor_x=s['anchor_x'],
                                           anchor_y=s['anchor_y'], multiline=ml, width=width)
            if ml and '\n' in self.label.document.text or (ml and self.label.content_height > 1.6 * s['size'] * z):
                # several lines: Japanese needs room between them (pyglet's default set them nearly touching)
                self.label.set_style('line_spacing', round((1.55 if CJK.search(text) else 1.35) * s['size'] * z * 96 / 72))
        return self.label

    def w(self):
        return self._ensure().content_width / self.k

    def h(self):
        return self._ensure().content_height / self.k

    def draw(self, x, y, alpha=1.0):
        lab, k = self._ensure(), self.k
        c = a(self.color, self.color[3] * alpha)
        if c != self._color:
            lab.color, self._color = c, c
        pos = (round(x * k), round(y * k), 0)
        if (lab.x, lab.y, lab.z) != pos:
            lab.position = pos
        self.ui.view(pixels=True)
        lab.draw()


class Layer:
    """Shapes recorded per frame; the GPU shape list is rebuilt only when the recording changes."""

    def __init__(self, ui):
        self.ui, self.ops, self.after, self.last, self.shapes, self.clip = ui, [], [], None, None, None
        self.share = False                        # True: glass here reuses this frame's capture instead of taking its own

    def begin(self, clip=None):
        self.ops, self.after, self.clip = [], [], clip

    def fill(self, pts, top, bottom=None, axis='y'):
        """Convex (or star-shaped) polygon; with bottom, a gradient top->bottom (axis 'x': left->right)."""
        self.ops.append(('fill', tuple(pts), a(top, top[3] if len(top) > 3 else 255),
                         None if bottom is None else a(bottom, bottom[3] if len(bottom) > 3 else 255), axis))

    def outline(self, pts, color, w=1.0, closed=True):
        self.ops.append(('loop' if closed else 'strip', tuple(pts), a(color, color[3] if len(color) > 3 else 255), w))

    def line(self, x0, y0, x1, y1, color, w=1.0):
        self.ops.append(('line', (x0, y0, x1, y1), a(color, color[3] if len(color) > 3 else 255), w))

    def text(self, txt, x, y, alpha=1.0):
        self.after.append((txt, x, y, alpha))

    def live(self, fn):
        self.after.append(fn)

    def glass(self, l, b, r, t, rad=26, tint=GEL_TINT, alpha=1.0, **style):
        """GelUI liquid-glass panel (drawn before this layer's shapes); flat translucent fill if GL fails."""
        if self.ui.gel is None:
            self.fill(rounded(l, b, r, t, rad), a(tuple(int(c) for c in tint[:3]), int(255 * min(1.0, tint[3] + 0.25) * alpha)))
        else:
            self.ops.append(('glass', (l, b, r, t), rad, tuple(tint), alpha, dict(style)))

    def _glass(self, ops):
        ui = self.ui
        try:
            ctx = ui.win.ctx
            ctx.scissor = None
            (ui.gel.ensure if self.share else ui.gel.capture)()
            fw, fh = ctx.screen.size
            sx, sy = fw / ui.w, fh / ui.h
            P = ui_params.get
            for _, (l, b, r, t), rad, tint, alpha, st in ops:
                if alpha <= 0.004:
                    continue
                tint = (tint[0], tint[1], tint[2], min(1.0, tint[3] * P('tint')))
                ui.gel.draw((l * sx, b * sy, r * sx, t * sy), rad * sx, tint, alpha,
                            edge=st.get('edge', 16.0) * P('edge') * sx, refract=st.get('refract', 12.0) * P('refraction') * sx,
                            disp=st.get('disp', 0.35) * P('dispersion'), shadow=st.get('shadow', 0.33) * P('shadow'),
                            frost=min(st.get('frost', 0.78) * P('frost'), 1.0),
                            sat=st.get('sat', 0.45) * P('saturation'), spec=st.get('spec', 0.6) * P('specular'),
                            adapt=st.get('adapt', 0.55),
                            rim=st.get('rim', 1.0) * P('rim'), fresnel=st.get('fresnel', 0.7) * P('fresnel'),
                            inner=st.get('inner', 0.10) * P('inner_glow'),
                            spread=st.get('spread', 22.0) * sx, drop=-st.get('drop', 9.0) * sx)
        except Exception as e:                      # never take the UI down for an effect
            import traceback
            traceback.print_exc()
            print('GelUI disabled:', repr(e))
            ui.gel = None

    def _build(self):
        shapes = sl.ShapeElementList()
        for op in self.ops:
            kind = op[0]
            if kind == 'fill':
                _, pts, top, bottom, axis = op
                n = len(pts)
                cx, cy = sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n
                if bottom is None:
                    col = lambda p: top
                else:
                    i = 0 if axis == 'x' else 1
                    lo, hi = min(p[i] for p in pts), max(p[i] for p in pts)
                    span = max(hi - lo, 1e-6)
                    if axis == 'x':                   # top = left color, bottom = right color
                        col = lambda p: mix(top, bottom, (p[0] - lo) / span)
                    else:
                        col = lambda p: mix(bottom, top, (p[1] - lo) / span)
                tri, cols = [], []
                c0 = col((cx, cy))
                for j in range(n):
                    p, q = pts[j], pts[(j + 1) % n]
                    tri += [(cx, cy), p, q]
                    cols += [c0, col(p), col(q)]
                shapes.append(sl.create_triangles_filled_with_colors(tri, cols))
            elif kind == 'loop':
                shapes.append(sl.create_line_loop(op[1], op[2], op[3]))
            elif kind == 'strip':
                shapes.append(sl.create_line_strip(op[1], op[2], op[3]))
            elif kind == 'line':
                x0, y0, x1, y1 = op[1]
                shapes.append(sl.create_line(x0, y0, x1, y1, op[2], op[3]))
        return shapes

    def draw(self):
        if self.ops != self.last:
            self.shapes = self._build() if self.ops else None
            self.last = self.ops
        ctx = self.ui.win.ctx
        glass = [op for op in self.ops if op[0] == 'glass']
        if glass and self.ui.gel is not None:
            self._glass(glass)
            self.ui.view(pixels=False)
        if self.clip:
            l, b, r, t = (v * self.ui.scale for v in self.clip)      # (the scissor is in window points, the clip in canvas points)
            ctx.scissor = (int(l), int(b), max(int(r - l), 1), max(int(t - b), 1))
        if self.shapes is not None:
            self.ui.view(pixels=False)
            self.shapes.draw()
        for item in self.after:
            if callable(item):
                self.ui.view(pixels=False)
                item()
            else:
                txt, x, y, alpha = item
                txt.draw(x, y, alpha)
        if self.clip:
            ctx.scissor = None


class TextField:
    """One line of editable text: typing, IME text, arrows, word jumps, backspace/delete, select all, copy/paste."""

    def __init__(self, ui, size, placeholder):
        self.ui, self.text, self.caret, self.focus, self.all, self.t0, self.scroll = ui, '', 0, False, False, 0.0, 0.0
        self.label = Txt(ui, '', size, NAVY, BODY, anchor_y='center')
        self.pre = Txt(ui, '', size, NAVY, BODY)
        self.ph_src = placeholder if callable(placeholder) else None             # a function: the text follows the character (she can change)
        self.ph = Txt(ui, placeholder() if callable(placeholder) else placeholder, size, MUTED, BODY, anchor_y='center')

    def set(self, s):
        self.text, self.caret, self.all, self.t0 = s, len(s), False, time.perf_counter()

    def insert(self, s):
        s = s.replace('\r', '').replace('\n', ' ')
        if not s:
            return
        if self.all:
            self.text, self.caret, self.all = '', 0, False
        self.text = self.text[:self.caret] + s + self.text[self.caret:]
        self.caret += len(s)
        self.t0 = time.perf_counter()

    def motion(self, m):
        K = pyglet.window.key
        t, c = self.text, self.caret
        if m == K.MOTION_COPY:
            self.ui.win.set_clipboard_text(t)
            return
        if m == K.MOTION_PASTE:
            self.insert(self.ui.win.get_clipboard_text() or '')
            return
        if self.all and m in (K.MOTION_BACKSPACE, K.MOTION_DELETE):
            self.set('')
            return
        self.all = False
        if m == K.MOTION_LEFT:
            c = max(c - 1, 0)
        elif m == K.MOTION_RIGHT:
            c = min(c + 1, len(t))
        elif m in (K.MOTION_BEGINNING_OF_LINE, K.MOTION_BEGINNING_OF_FILE, K.MOTION_UP):
            c = 0
        elif m in (K.MOTION_END_OF_LINE, K.MOTION_END_OF_FILE, K.MOTION_DOWN):
            c = len(t)
        elif m == K.MOTION_PREVIOUS_WORD:
            while c > 0 and t[c - 1] == ' ':
                c -= 1
            while c > 0 and t[c - 1] != ' ':
                c -= 1
        elif m == K.MOTION_NEXT_WORD:
            while c < len(t) and t[c] == ' ':
                c += 1
            while c < len(t) and t[c] != ' ':
                c += 1
        elif m == K.MOTION_BACKSPACE and c > 0:
            t, c = t[:c - 1] + t[c:], c - 1
        elif m == K.MOTION_DELETE:
            t = t[:c] + t[c + 1:]
        self.text, self.caret, self.t0 = t, c, time.perf_counter()

    def draw(self, layer, l, b, r, t, alpha=1.0):
        cy, w = (b + t) / 2, r - l
        self.label.set(self.text)
        self.pre.set(self.text[:self.caret])
        cx = self.pre.w() if self.caret else 0.0
        full = self.label.w() if self.text else 0.0
        if cx - self.scroll > w - 3:
            self.scroll = cx - w + 3
        if cx - self.scroll < 0:
            self.scroll = cx
        self.scroll = max(min(self.scroll, max(full - w + 3, 0.0)), 0.0)
        if self.all and self.text:
            layer.fill(rounded(l - 2, cy - 11, min(l + full - self.scroll + 2, r), cy + 11, 4), a(SKY, 150))
        if not self.text:
            if self.ph_src is not None:
                self.ph.set(self.ph_src())
            layer.text(self.ph, l, cy, alpha)
        else:
            ctx, s = self.ui.win.ctx, self.scroll

            def text():
                z = self.ui.scale
                ctx.scissor = (int((l - 1) * z), int(b * z), int((w + 2) * z), int((t - b) * z))
                self.label.draw(l - s, cy, alpha)
                ctx.scissor = None
            layer.live(text)
        if self.focus:
            t0, x = self.t0, l + cx - self.scroll

            def caret():
                if (time.perf_counter() - t0) % 1.06 < 0.6:
                    arcade.draw_line(x + 0.5, cy - 10, x + 0.5, cy + 10, BLUE, 1.6)
            layer.live(caret)


class Mic:
    """Microphone capture at 16 kHz mono (sounddevice / PortAudio: macOS, Windows, Linux)."""
    SR = 16000

    def __init__(self):
        self.stream, self.chunks, self.level, self.t0, self.name = None, [], 0.0, 0.0, None
        try:
            import sounddevice as sd
            self.sd = sd
            dev = sd.query_devices(kind='input')
            self.name = dev.get('name') if dev else None
        except Exception:
            self.sd = None
        self.available = self.name is not None

    def start(self):
        if not self.available or self.stream is not None:
            return False
        self.chunks, self.level, self.t0 = [], 0.0, time.perf_counter()

        def cb(data, frames, t, status):
            x = data[:, 0].copy()
            self.chunks.append(x)
            self.level = float(np.sqrt(np.mean(x * x)))

        try:
            self.stream = self.sd.InputStream(samplerate=self.SR, channels=1, dtype='float32', callback=cb)
            self.stream.start()
        except Exception:
            self.stream = None
            return False
        return True

    def stop(self):
        """-> the recording (float32, 16 kHz), or None."""
        if self.stream is None:
            return None
        try:
            self.stream.stop()
            self.stream.close()
        finally:
            self.stream = None
        return np.concatenate(self.chunks) if self.chunks else None

    @property
    def recording(self):
        return self.stream is not None

    @property
    def seconds(self):
        return time.perf_counter() - self.t0 if self.recording else 0.0


# ---- the UI -------------------------------------------------------------------------------------------------------

SECTIONS = ['General', 'Appearance', 'Scene', 'Voice & Mic', 'Character', 'Library', 'Model', 'Advanced', 'Manual', 'About']


def char_name():
    """The name the current character goes by (card display name, else its name): never a hard-coded one."""
    try:
        cfg = pack.current().cfg
        return str(cfg.get('card', {}).get('display_name') or cfg.get('name') or cfg.get('full_name') or 'She')
    except Exception:
        return 'She'


class AssistantUI(GalleryMixin, DockMixin):
    BTN = 40                     # top buttons
    BAR_H, BAR_W, BAR_Y = 52, 680, 22

    def __init__(self, window, on_send, on_mic, on_setting):
        self.win, self.on_send, self.on_mic, self.on_setting = window, on_send, on_mic, on_setting
        self.k = window.get_pixel_ratio()
        self.scale = 1.0                          # interface size (data/ui_params.json ui_scale): the canvas is the window / scale
        self._pixels = None
        self.layers = {n: Layer(self) for n in ('base', 'base2', 'card', 'drawer', 'drawer2', 'list', 'dock', 'dock2',
                                                 'dock-list', 'top', 'scrim', 'modal', 'modal2', 'model-list')}
        for n in ('base2', 'list', 'top'):         # small controls that don't sit on other glass reuse a capture
            self.layers[n].share = True
        self.pressed = None                       # control under the mouse button right now (for the squish)
        self.jf = {}                              # jelly springs per control: [hover, hover_v, press, press_v]
        self.an = {}                              # generic springs: key -> [value, velocity, target, k, c]
        self.drawer_s = float(getattr(self, 'drawer_p', 0.0))     # springy drawer travel (overshoots a little)
        self.drawer_v = 0.0
        self.modal_s = float(getattr(self, 'modal_p', 0.0))
        self.modal_v = 0.0
        from PIL import Image
        try:
            from engine.app.gel import Gel
            self.gel = Gel(window.ctx)
        except Exception as e:
            print('GelUI unavailable, using flat panels:', repr(e))
            self.gel = None
        from engine.app import brand
        self.logo = arcade.Texture(brand.logo_image('auto', surface=PALETTE['surface']),
                                   hash='angel-engine-logo')
        self.field = TextField(self, 14, lambda: ui_text('message'))
        self.scroll_goal = {}                             # attr -> (where a list is scrolling to, its value last frame)
        self.del_ask = None                               # (chat id, until) after the first click on a chat's bin
        self.pt = (0.0, 0.0)                              # the last mouse position (canvas points) of a press or drag
        self.search = TextField(self, 12, 'Search chats')
        self.theme_hex = TextField(self, 11, '#4984E8')
        self.model_repo = TextField(self, 10, 'Hugging Face repo ID or search')
        self.model_api_base = TextField(self, 10, 'API base URL')
        self.model_api_name = TextField(self, 10, 'Model name')
        self.model_secret = TextField(self, 10, 'API key')
        self.model_key_draft = ''
        self.model_selected_file = ''
        self.model_browse_result = None
        self.model_catalog_selection = ''
        self.model_scroll = 0.0
        self.model_list_rect = (0, 0, 0, 0)
        self._gallery_init()
        self._docks_init()
        self.lib_search = TextField(self, 10, 'Search characters')
        manager = getattr(window, 'llm', None)
        if manager is not None:
            config = manager.config
            self.model_repo.set(config.get('repo_id', ''))
            self.model_api_base.set(config.get('base_url', ''))
            self.model_api_name.set(config.get('api_model', ''))
            self.model_catalog_selection = next(
                (m['id'] for m in _catalog_models() if m['repo_id'] == config.get('repo_id')), '')
        self.mic = Mic()
        self.transcribing = False

        self.settings = dict(DEFAULTS)
        saved = self._load('settings.json', {})
        self.settings.update({k: v for k, v in saved.items() if k in DEFAULTS})
        if 'accent_follow' not in saved and str(saved.get('accent', DEFAULTS['accent'])).lower() != DEFAULTS['accent'].lower():
            self.settings['accent_follow'] = False      # (1.0 and before: a colour the user picked themselves stays theirs)
        self._accent_cid = None
        if not apply_accent(self.settings['accent']):
            self.settings['accent'] = DEFAULTS['accent']
            apply_accent(self.settings['accent'])
        self.theme_hex.set(self.settings['accent'])
        self.follow_accent()
        self.convs = [c for c in self._load('conversations.json', []) if c.get('messages')]
        self.cur = None

        self.drawer_open, self.drawer_p, self.view_ = False, 0.0, 'list'
        self.modal_open, self.modal_p, self.section = False, 0.0, 'General'
        self.list_scroll = self.thread_scroll = 0.0
        self.content_h = {'list': 0.0, 'thread': 0.0}
        self.r_scroll, self.scroll_key = (0, 0, -1, -1), 'list'
        self.hits, self.hover, self.drag, self.cursor = [], None, None, None
        self.sliders = {}
        self.confirm_until = 0.0
        self.uninstall_confirm = ('', 0.0)           # (which removal button, until when its second click confirms)
        self._home_size = None                       # bytes in the user's folder (Remove everything says how much), None = counting
        self._files = None                           # her files' place: {'used', 'free'} (counted on a helper thread), None = not yet
        self._files_move = None                      # a move of her files: {'to', 'state': confirm | moving | failed, 'until', 'done', 'total'}
        self.status, self.state, self.info = ('LOADING', 'load'), 'IDLE', {}
        self.card_text, self.card_english, self.card_until, self.card_p, self.pending = '', '', 0.0, 0.0, None
        self._pkg_poll_started = False
        self.updater = None                          # engine.updater.Updater, created on the first frame (no network until then)
        self._update_told = None
        self.waiting = False
        self.toast_text, self.toast_until = '', 0.0
        self._tx, self._fits = {}, {}

    # ---- small helpers ------------------------------------------------------------------------------------------

    def tx(self, key, text, size=12, color=NAVY, font=BODY, weight='normal', italic=False, **kw):
        """A cached Txt per key (created once, text updated)."""
        t = self._tx.get(key)
        if t is None:
            t = self._tx[key] = Txt(self, text, size, color, font, weight, italic, **kw)
        t.color = a(color)
        return t.set(text)

    def head(self, key, text, size, color, **kw):
        """Display type: restrained bold headings."""
        return self.tx(key, text, size, color, DISPLAY, 'bold', **kw)

    def fit(self, key, text, size, color, width, weight='normal'):
        """One line, cut with … to fit width; the cut is computed once per (text, width)."""
        sig = (text, int(width), round(self.k, 3), ui_params.get('font_scale'))     # (a new size or text size refits)
        cached = self._fits.get(key)
        if cached is None or cached[0] != sig:
            t = self.tx(key, text, size, color, weight=weight)
            cut = text
            if t.w() > width:
                lo, hi = 0, len(text)
                while lo < hi:                        # longest prefix + … that fits
                    mid = (lo + hi + 1) // 2
                    if t.set(text[:mid] + '…').w() <= width:
                        lo = mid
                    else:
                        hi = mid - 1
                cut = text[:lo] + '…'
            self._fits[key] = cached = (sig, cut)
        return self.tx(key, cached[1], size, color, weight=weight)

    def view(self, pixels):
        """Points (shapes) or pixels (text) on screen; switched only when it changes."""
        if pixels == self._pixels:
            return
        self._pixels = pixels
        s = 1.0 / self.k if pixels else 1.0
        self.win.ctx.view_matrix = Mat4.from_scale(Vec3(s, s, 1.0))

    def hit(self, rect, name, cursor='hand'):
        self.hits.append((rect, name, cursor))

    def target(self, x, y):
        if not self.modal_open and self.modal_p > 0:
            for rect, name, cursor in reversed(self.hits):
                if name in ('menu', 'gear', 'full') and inside(x, y, rect):
                    return name, cursor
        for rect, name, cursor in reversed(self.hits):
            if inside(x, y, rect):
                return name, cursor
        return None, None

    def _load(self, name, default):
        try:
            with open(os.path.join(DATA_DIR, name), encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            return default

    def _save(self, name, data):
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            path = os.path.join(DATA_DIR, name)
            with open(path + '.tmp', 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(path + '.tmp', path)
        except OSError:
            pass

    def save_chats(self):
        if not self.settings['save']:
            return
        out = [{'id': c['id'], 'title': c['title'], 'created': c['created'], 'updated': c['updated'],
                'messages': [{k: v for k, v in m.items() if not k.startswith('_')} for m in c['messages']]}
               for c in self.convs if c['messages']]
        self._save('conversations.json', out)

    def set(self, key, value):
        """Change a setting (from the panel, or from the window, e.g. the B key)."""
        if key == 'accent' and not apply_accent(value):
            raise ValueError(f'Invalid accent color: {value!r}')
        self.settings[key] = value
        if key == 'accent':
            self.theme_hex.set(value)
            self.settings['accent_follow'] = False      # a colour picked by hand: hers no longer replaces it
        self._save('settings.json', self.settings)
        self.on_setting(key, value)

    def set_glass(self, on):
        """Glass effects on/off at run time (off frees its video memory; panels fall back to flat translucent fills)."""
        if on and self.gel is None:
            try:
                from engine.app.gel import Gel
                self.gel = Gel(self.win.ctx)
            except Exception as e:
                print('GelUI unavailable, using flat panels:', repr(e))
                self.gel = None
        elif not on and self.gel is not None:
            self.gel.release()
            self.gel = None

    @staticmethod
    def her_accent():
        """The current character's own accent (character.json "theme" > "accent", else her card's), as '#RRGGBB', or None."""
        cfg = pack.current().cfg
        for section in ('theme', 'card'):
            sec = cfg.get(section)
            if isinstance(sec, dict) and parse_hex_color(sec.get('accent')):
                return '#%02X%02X%02X' % parse_hex_color(sec['accent'])
        return None

    def follow_accent(self, force=False):
        """The interface takes her colours (setting accent_follow, on by default): at start and whenever she changes."""
        cid = pack.current().id
        if not force and cid == self._accent_cid:
            return
        self._accent_cid = cid
        hers = self.her_accent()
        if self.settings.get('accent_follow', True) and hers and apply_accent(hers):
            changed = hers != self.settings['accent']
            self.settings['accent'] = hers
            self.theme_hex.set(hers)
            if changed or force:
                self._save('settings.json', self.settings)
                self.on_setting('accent', hers)

    def set_accent(self, color):
        value = '#%02X%02X%02X' % color
        self.set('accent', value)

    # ---------------------------------------------------------------------------------------------------- her voice, installed later
    def _voice_need(self):
        """(bytes still missing, label) of her voice and its parts (checked every few seconds, not every frame)."""
        now = time.time()
        c = getattr(self, '_vneed', None)
        if c and now - c[0] < 5:
            return c[1]
        try:
            from engine.pkgmgr import models
            rows = [st for part, _l, st in models.needs(everything=True) if part in ('voice', 'gpu') and (part == 'voice' or st.get('wanted'))]
            need = (sum(st['bytes'] for st in rows if st['missing']), any(st['missing'] for st in rows))
        except Exception:
            need = (0, False)
        self._vneed = (now, need)
        return need

    def _models(self, key, fn, ttl=5.0):
        """fn() remembered for `ttl` s: the model-list lookups behind the quality rows (files, settings, the driver) are too slow to
        redo every frame, and Settings builds every section's rows each frame. Cleared when a quality is changed."""
        now = time.time()
        c = getattr(self, '_mcache', None)
        if c is None:
            c = self._mcache = {}
        hit = c.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
        value = fn()
        c[key] = (now, value)
        return value

    def _voice_row(self):
        """The 'Her voice' row: what it runs on when it is here; an Install button when it is not (setup can leave it out)."""
        dl = getattr(self, '_vdl', None)
        if dl and dl['state'] == 'downloading':
            frac = dl['done'] / max(1, dl['total'])
            return [('button', 'voice_install', 'Her voice', 'Downloading her voice: %d%%. Click to pause.' % (100 * frac), 'Pause', False)]
        size, missing = self._voice_need()
        if missing:
            from engine.pkgmgr import fmt_size
            why = dl['err'] if dl and dl.get('err') else 'Not installed: she answers in text only.'
            try:
                from engine.pkgmgr import models
                other = next((q for q in self._models('qv', lambda: models.qualities('voice')) if q['here'] and not q['picked']), None)
            except Exception:
                other = None
            if other and not (dl and dl.get('err')):
                why = 'This quality is not downloaded yet; she talks with %s until it is.' % other['label']
            return [('button', 'voice_install', 'Her voice', why, 'Install (%s)' % fmt_size(size), False)]
        rows = [('info', 'engine', 'Voice engine', '', f"Irodori-TTS  ·  {self.info.get('voice', 'off')}")]
        try:
            from engine.pkgmgr import fmt_size, models
            qs = self._models('qv', lambda: models.qualities('voice'))
        except Exception:
            qs = []
        now = next((q for q in qs if q['picked']), None)
        if now:
            rows.append(('button', 'voice_quality', 'Voice quality', 'Full is the one checked by ear; 8, 6 and 4-bit are smaller and may sound a little less exact.',
                         '%s  ·  %s' % (now['label'], fmt_size(now['size'])), False))
        return rows

    def _menu_music_label(self):
        if self.settings.get('music_file'):
            return 'Your song'
        dl = getattr(self, '_mdl', None)
        if dl and dl.get('state') == 'downloading':
            return 'Downloading...'
        try:
            from engine.app import menu_music
            c = menu_music.pick(self.settings.get('menu_track') or '')
        except Exception:
            c = None
        return (c['name'] + ('' if c['here'] else ' (download)')) if c else 'None'

    def _menu_music_next(self):
        """Settings > Menu music: the next track (hers, Constant Moderato, Aoharu); one not downloaded yet comes now, then plays."""
        from engine.app import menu_music
        dl = getattr(self, '_mdl', None)
        if dl and dl.get('state') == 'downloading':
            return
        cs = menu_music.choices()
        if not cs:
            return
        now = None if self.settings.get('music_file') else menu_music.pick(self.settings.get('menu_track') or '')
        i = next((k for k, c in enumerate(cs) if now and c['name'] == now['name']), -1)
        c = cs[(i + 1) % len(cs)]
        self.settings['music_file'] = ''                 # (picking a menu track ends the user's own song)
        self.set('menu_track', '' if c.get('own') else c['name'])
        if c['here']:
            self.toast('Menu music: %s.' % c['name'])
            return
        dl = self._mdl = {'state': 'downloading'}
        self.toast('Downloading %s from the Blue Archive wiki...' % c['name'], 4)

        def work():
            try:
                rep = menu_music.fetch()
                dl['state'] = 'error' if rep['failed'] or rep['nolink'] else 'done'
            except Exception as ex:
                dl['state'], rep = 'error', {'failed': [('', '%s: %s' % (type(ex).__name__, ex))]}

            def done(_dt):
                if dl['state'] == 'done':
                    apply = getattr(self.win, 'apply_music', None)
                    if apply:
                        apply()
                    self.toast('Menu music: %s.' % c['name'])
                else:
                    self.toast('%s did not download: %s' % (c['name'], (rep.get('failed') or [('', 'unknown')])[0][1][:80]), 5)
            pyglet.clock.schedule_once(done, 0)          # (the player is touched on the main thread only)
        threading.Thread(target=work, daemon=True, name='menu-music').start()

    def _voice_quality(self):
        """Settings > Voice quality: the next precision of her voice model; one that is not here yet is downloaded now."""
        from engine.pkgmgr import models
        dl = getattr(self, '_vdl', None)
        if dl and dl['state'] == 'downloading':
            self.toast('Her voice is downloading: wait for it, or pause it first.')
            return
        label = models.next_quality('voice')
        self._vneed = self._mcache = None
        if not label:
            return
        if self._voice_need()[1]:
            self._voice_install()
            self.toast('Downloading her voice at %s. She keeps the one she has until then.' % label, 5)
        else:
            self.toast('Her voice at %s: used from the next launch.' % label, 5)

    def _brain_quality_rows(self):
        """Settings > Advanced > Brain quality: the precision of her default brain (Mac: MLX 4/6/8-bit; PC: GGUF Q4_K_M ... Q8_0).
        Hidden when she runs another model or an API."""
        try:
            from engine.pkgmgr import fmt_size, models
            qs, brain, pack = self._models('qb', lambda: (models.qualities('brain'), models.default_brain(),
                                                          next((p for p in models.packs() if p['part'] == 'brain'), None)))
            cfg = self.win.llm.config
        except Exception:
            return []
        now = next((q for q in qs if q['picked']), None)
        base = (pack or {}).get('base_page') or (pack or {}).get('page', '')
        repos = {str(v.get('page') or base).split('huggingface.co/', 1)[-1] for v in (pack or {}).get('variants') or ()}
        if not now or not brain or cfg.get('provider') != 'local' or cfg.get('local_path') or cfg.get('repo_id') not in repos:
            return []                                    # (another model or an API: its quality is the user's own pick)
        dl = getattr(self, '_bdl', None)
        if dl and dl['state'] == 'downloading':
            return [('button', 'brain_quality', 'Brain quality', 'Downloading %s: %d%%. She keeps her brain until it is here.'
                     % (dl['label'], 100 * dl['done'] / max(1, dl['total'])), 'Pause', False)]
        note = dl['err'] if dl and dl.get('err') else 'Bigger is a little smarter, but slower and needs more memory.'
        return [('button', 'brain_quality', 'Brain quality', note, '%s  ·  %s' % (now['label'], fmt_size(now['size'])), False)]

    def _brain_quality(self):
        """The next precision of her brain. One that is here loads now; one that is not is downloaded first (she keeps talking with the
        brain she has), then loads."""
        from engine.pkgmgr import models
        dl = getattr(self, '_bdl', None)
        if dl and dl['state'] == 'downloading':
            dl['cancel'].set()
            return
        manager = self.win.llm
        label = models.next_quality('brain')
        self._mcache = None
        if not label:
            return
        brain = models.default_brain()
        pack = next(p for p in models.packs() if p['part'] == 'brain')
        need = sum(f['size'] for f in models.missing_files(pack))

        def switch():
            manager.update_config(provider='local', local_path='', **brain)
            manager.load_async()
            self.toast('Her brain at %s: loading it now.' % label, 5)
        if not need:
            return switch()
        problem = models.disk_problem(need)
        if problem:
            self.toast(problem)
            return
        dl = self._bdl = {'state': 'downloading', 'label': label, 'done': 0, 'total': need, 'err': '', 'cancel': threading.Event()}
        self.toast('Downloading her brain at %s. She keeps the one she has until then.' % label, 5)

        def work():
            try:
                rep = models.fetch('brain', cancel=dl['cancel'], progress=lambda info: dl.update(done=info['done']))
                if rep['cancelled']:
                    dl.update(state='paused', err='Paused: what arrived is kept. Click again to go on.')
                elif rep['failed'] or rep['nolink']:
                    dl.update(state='error', err='Some files did not download (%s).' % ((rep['failed'] or [('', 'no link')])[0][1]))
                else:
                    dl['state'] = 'done'
            except Exception as ex:
                dl.update(state='error', err='%s: %s' % (type(ex).__name__, ex))
            self._mcache = None
            pyglet.clock.schedule_once(lambda _dt: switch() if dl['state'] == 'done' else None, 0)
        threading.Thread(target=work, daemon=True, name='brain-quality').start()

    def _voice_install(self):
        """Download her voice (and, on the GPU version, its graphics-card runtime) in a thread; then start it without a restart."""
        dl = getattr(self, '_vdl', None)
        if dl and dl['state'] == 'downloading':
            dl['cancel'].set()
            return
        from engine.pkgmgr import models
        need = models.disk_problem(self._voice_need()[0])
        if need:
            self.toast(need)
            return
        dl = self._vdl = {'state': 'downloading', 'done': 0, 'total': max(1, self._voice_need()[0]), 'err': '', 'cancel': threading.Event()}
        models.set_wanted('voice', True)

        def work():
            base = 0
            try:
                for part in ('voice', 'gpu'):
                    row = next((st for q, _l, st in models.needs(everything=True) if q == part), None)
                    if not row or not row['missing'] or (part == 'gpu' and not row.get('wanted')):
                        continue

                    def progress(info, b=base):
                        dl['done'] = b + info['done']
                    rep = models.fetch(part, cancel=dl['cancel'], progress=progress)
                    base += row['bytes']
                    if rep['cancelled']:
                        dl.update(state='paused', err='Paused: what arrived is kept. Click Install to go on.')
                        return
                    if rep['failed'] or rep['nolink']:
                        dl.update(state='error', err='Some files did not download (%s). Check the connection and try again.' %
                                  ((rep['failed'] or [('', 'no link')])[0][1]))
                        return
                dl['state'] = 'done'
            except Exception as ex:
                dl.update(state='error', err='%s: %s' % (type(ex).__name__, ex))
            finally:
                self._vneed = self._mcache = None
                pyglet.clock.schedule_once(lambda _dt: self._voice_installed(), 0)      # (the voice process starts on the main thread)
        threading.Thread(target=work, daemon=True, name='voice-install').start()

    def _voice_installed(self):
        dl = getattr(self, '_vdl', None)
        if not dl or dl['state'] != 'done':
            return
        if getattr(self.win, 'voice', None) is not None:          # (she already talks: another precision was downloaded)
            self.toast('Her voice is downloaded: it is used from the next launch.', 5)
            return
        start = getattr(self.win, 'start_voice', None)
        self.toast('Her voice is installed.' + (' She is warming it up.' if start and start() else ' It starts with the next launch.'), 5)

    def toast(self, text, seconds=3.5):
        self.toast_text, self.toast_until = text, time.perf_counter() + seconds

    @property
    def chat_enabled(self):
        manager = getattr(self.win, 'llm', None)
        return bool(manager and (manager.connected or manager.loading))

    # ---- chats --------------------------------------------------------------------------------------------------

    def new_chat(self):
        if self.cur is not None and self.cur in self.convs and not self.cur['messages']:
            return self.cur
        now = time.time()
        self.cur = {'id': uuid.uuid4().hex[:12], 'title': 'New chat', 'created': now, 'updated': now, 'messages': []}
        self.convs.insert(0, self.cur)
        self.thread_scroll = 0.0
        return self.cur

    def add(self, who, text, spoken=False, english='', emotion='', raw=''):
        """A message in the current chat. who: 'you' or 'yuuka'. spoken: her card waits until she starts talking."""
        if not text:
            return
        conv = self.cur if self.cur is not None and self.cur in self.convs else self.new_chat()
        conv['messages'].append({'who': who, 'text': text, 'english': english,
                                 'emotion': emotion, 't': time.time(), **({'raw': raw} if raw else {})})
        conv['updated'] = time.time()
        if who == 'you' and conv['title'] == 'New chat':
            conv['title'] = text
        self.convs.sort(key=lambda c: -c['updated'])
        self.thread_scroll = 0.0
        if who == 'yuuka' and self.settings['bubble']:
            if spoken:
                self.pending = (text, time.perf_counter(), english)
            else:
                self.say(text, english)
        self.save_chats()

    def extend_last(self, text, english='', raw=''):
        """More of her current reply (lecture mode: it arrives line by line while she is already speaking)."""
        conv = self.cur if self.cur is not None and self.cur in self.convs else None
        if conv is None or not conv['messages'] or conv['messages'][-1]['who'] != 'yuuka':
            return
        m = conv['messages'][-1]
        m['text'] += text
        if english:
            m['english'] = (m.get('english', '') + ' ' + english).strip()
        if raw:
            m['raw'] = (m.get('raw', '') + '\n' + raw).strip()
        conv['updated'] = time.time()
        self.save_chats()

    def say(self, text, english=''):
        text = text if len(text) <= 900 else text[:900] + '…'      # (a long line turns pages in the card, see _card_pages)
        if text != self.card_text:
            self.card_t0 = time.perf_counter()       # the line types itself in (see _card)
        self.card_text = text
        self.card_english = english
        self.card_until = time.perf_counter() + (5.0 + len(text) / 12) * slider_value(self.settings, 'card_stay')

    # ---- per frame ----------------------------------------------------------------------------------------------

    def typing(self):
        return (self.chat_enabled and self.field.focus) or self.search.focus or self.dock_field() is not None or (
            self.modal_open and self.section == 'Model' and self.focused() is not None)

    def update(self, dt, status, state, info=None):
        self.status, self.state, self.info = status, state, info or {}
        k = 1 - math.exp(-dt * 12 * ui_params.get('panel_speed'))
        self._springs(min(dt, 1 / 20))
        self._ease_scrolls(dt)
        for name, target in (('drawer_p', self.drawer_open), ('modal_p', self.modal_open)):
            v = getattr(self, name)
            v += ((1.0 if target else 0.0) - v) * k
            setattr(self, name, 0.0 if v < 2e-3 else 1.0 if v > 0.998 else v)
        now = time.perf_counter()
        self.follow_accent()                         # (she may have changed: an outfit or another character)
        if not self._pkg_poll_started:               # the character repo is asked for new packages in the background, all session long
            self._pkg_poll_started = True
            try:
                self.pkgs.start_polling()
            except Exception:
                pass
        if self.updater is None:
            try:
                from engine.updater import Updater
                self.updater = Updater()
                self._update_first = now
            except Exception:
                self.updater = False
        if self.updater and self.updater.due() and now - self._update_first > 20.0:   # a release check, 20 s after the window is up, then every 6 h
            self.updater.check_async()
        if self.updater and self.updater.state in ('available', 'manual') and self.updater.latest \
                and self._update_told != self.updater.latest['version']:
            self._update_told = self.updater.latest['version']
            self.toast('Angel Engine %s is out. Settings > About.' % self.updater.latest['version'], 7.0)
        if self._pkgs is not None and self._pkgs.new_ids:
            fresh = self._pkgs.take_new()
            self._outfits_list = None
            self.toast(('New character%s in the library: %s' % ('s' if len(fresh) > 1 else '', ', '.join(n for _i, n in fresh[:3])))[:120], 6.0)
        if self.waiting and not getattr(self, '_was_waiting', False):    # a new reply is awaited: nothing of the previous one may be on the card
            self.card_text, self.card_english = '', ''
        self._was_waiting = self.waiting
        if self.pending and (state == 'SPEAKING' or now - self.pending[1] > 30):   # 30 s: the voice never started
            self.say(self.pending[0], self.pending[2] if len(self.pending) > 2 else '')
            self.pending = None
        if state == 'SPEAKING' and self.card_text:
            self.card_until = max(self.card_until, now + 3.0 * slider_value(self.settings, 'card_stay'))
        show = now < self.card_until or (
            (self.waiting or self.pending is not None) and state == 'THINKING')
        self.card_p += ((1.0 if show else 0.0) - self.card_p) * (1 - math.exp(-dt * 10 * ui_params.get('card_speed')))
        if self.card_p < 2e-3:
            self.card_p = 0.0

    @staticmethod
    def _spring(x, v, target, dt, k, c):
        n = int(dt / 0.006) + 1                   # sub-steps keep a stiff spring stable at 30-60 fps
        h = dt / n
        for _ in range(n):
            v += ((target - x) * k - v * c) * h
            x += v * h
        return x, v

    def _springs(self, dt):
        # drawer / settings card: under-damped, so they overshoot a little and settle like jelly
        self.drawer_s, self.drawer_v = self._spring(self.drawer_s, self.drawer_v, 1.0 if self.drawer_open else 0.0,
                                                    dt, 190.0, 15.5)
        self.modal_s, self.modal_v = self._spring(self.modal_s, self.modal_v, 1.0 if self.modal_open else 0.0,
                                                  dt, 210.0, 17.0)
        self._dock_springs(dt)
        for key, st in self.jf.items():           # hover grows it, a press squashes it, release wobbles back
            st[0], st[1] = self._spring(st[0], st[1], 1.0 if self.hover == key else 0.0, dt, 240.0, 19.0)
            st[2], st[3] = self._spring(st[2], st[3], 1.0 if self.pressed == key else 0.0, dt, 380.0, 17.5)
        for st in self.an.values():
            st[0], st[1] = self._spring(st[0], st[1], st[2], dt, st[3], st[4])

    def jel(self, key, r, grow=0.035, squash=0.11):
        """The rect of a control as the jelly springs currently deform it (wider and flatter when pressed)."""
        st = self.jf.get(key)
        if st is None:
            st = self.jf[key] = [0.0, 0.0, 0.0, 0.0]
        sx = 1.0 + grow * st[0] + squash * 0.75 * st[2]
        sy = 1.0 + grow * st[0] - squash * st[2]
        cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        hw, hh = (r[2] - r[0]) / 2 * sx, (r[3] - r[1]) / 2 * sy
        return (cx - hw, cy - hh, cx + hw, cy + hh)

    def anim(self, key, target, k=300.0, c=19.0, start=None):
        """A springy number that chases `target` (read it every frame; it moves in update())."""
        st = self.an.get(key)
        if st is None:
            st = self.an[key] = [target if start is None else start, 0.0, target, k, c]
        st[2] = target
        return st[0]

    def layout(self):
        w, h = self.win.get_size()
        w, h = w / self.scale, h / self.scale     # (a bigger interface is a smaller canvas drawn larger)
        self.w, self.h = w, h
        mac_bar = getattr(self.win, 'window_kind', '') == 'mac' and not self.win.fullscreen and not self._native_fs()
        self.inset = 28 if mac_bar else 0           # the traffic lights live in the window's top-left 28 pt
        self.top = h - 12 - self.inset
        B = self.BTN
        self.r_menu = (16, self.top - B, 16 + B, self.top)
        self.r_gear = (w - 16 - B, self.top - B, w - 16, self.top)
        self.r_full = (w - 26 - 2 * B, self.top - B, w - 26 - B, self.top)      # fullscreen, beside the gear
        self.off = off = self.dw_for(w) * max(0.0, self.drawer_s)    # an open drawer: bar and card center beside it
        self.off_r = off_r = (self.dw_for(w) + B + 26) * max(0.0, self.dock_s)   # an open dock, on the right, too
        self.cx = off + (w - off - off_r) / 2
        bw = min(self.BAR_W, w - off - off_r - 48)
        bl = self.cx - bw / 2
        self.r_bar = (bl, self.BAR_Y, bl + bw, self.BAR_Y + self.BAR_H)
        cy = self.BAR_Y + self.BAR_H / 2
        self.c_send = (bl + bw - 8 - 18, cy)
        self.c_mic = (self.c_send[0] - 40, cy)
        self.dw = self.dw_for(w)
        self.mw, self.mh = min(760, w - 48), min(470, h - self.inset - 64)

    def _native_fs(self):
        """True in macOS's own fullscreen (the green button): pyglet's `fullscreen` flag stays False there, but the
        traffic lights are gone, so the 28 pt title-bar inset would only push the top buttons down."""
        try:
            return bool(int(self.win._nswindow.styleMask()) & (1 << 14))
        except Exception:
            return False

    @staticmethod
    def dw_for(w):
        return min(340, max(260, w * 0.34))

    def draw(self):
        self.scale = ui_params.get('ui_scale')
        self.k = self.win.get_pixel_ratio() * self.scale
        self.layout()
        ctx = self.win.ctx
        ctx.enable(ctx.BLEND)
        ctx.blend_func = ctx.BLEND_DEFAULT
        ctx.projection_matrix = Mat4.orthogonal_projection(0, self.w, 0, self.h, -100, 100)
        self._pixels = None
        self.view(pixels=False)
        if self.gel is not None:
            self.gel.new_frame()
        self.hits = []
        self._base()
        self._card()
        self.layers['drawer'].begin()
        self.layers['drawer2'].begin()
        self.layers['list'].begin()
        self.layers['model-list'].begin()
        if self.drawer_p > 0:
            self._drawer()
        for name in ('dock', 'dock2', 'dock-list'):
            self.layers[name].begin()
        self._dock_panel()
        self._top()
        self._dock_buttons()
        self.layers['scrim'].begin()
        self.layers['modal'].begin()
        self.layers['modal2'].begin()
        if self.modal_p > 0:
            self._modal()
        for name in ('base', 'base2', 'card', 'drawer', 'drawer2', 'list', 'dock', 'dock2', 'dock-list', 'top', 'scrim', 'modal',
                     'modal2', 'model-list'):
            self.layers[name].draw()
        self.view(pixels=False)

    # ---- base: chat bar, toast ----------------------------------------------------------------------------------

    def _base(self):
        L = self.layers['base']
        L.begin()
        self.layers['base2'].begin()
        if self.chat_enabled:
            l, b, r, t = self.r_bar
            cy = (b + t) / 2
            rec = self.mic.recording
            hot = rec or self.field.focus
            L.glass(l, b, r, t, (t - b) / 2, tint=(255, 255, 255, 0.34), edge=9.0, refract=7.0, frost=0.85,
                    shadow=0.28, spread=12.0, drop=5.0, adapt=0.5)
            if hot:
                L.outline(rounded(l, b, r, t, (t - b) / 2), a(BLUE, 190), 1.4)
            self.hit(self.r_bar, 'bar', 'text')

            label, kind = self.status
            col = STATUS[kind]
            st = self.head('status', label, 9, col)
            cl, cr = l + 12, l + 12 + st.w() + 30
            L.fill(rounded(cl, cy - 12, cr, cy + 12, 12), a(col, 24))
            if kind in ('busy', 'rec', 'load'):
                L.live(lambda: arcade.draw_circle_filled(cl + 12, cy, 3.5,
                    a(col, 120 + 135 * (0.5 + 0.5 * math.sin(time.perf_counter() * 6))), num_segments=16))
            else:
                L.fill(circle(cl + 12, cy, 3.5, 16), col)
            L.text(st, cl + 21, cy - 3.5)

            fl, fr = cr + 12, self.c_mic[0] - 26
            if rec:
                lv = min(1.0, self.mic.level * 14)
                n = max(int(min(28, (fr - fl - 190) / 6)), 0)

                def wave():
                    tt = time.perf_counter()
                    for i in range(n):
                        hgt = 3 + 13 * lv * (0.45 + 0.55 * abs(math.sin(tt * 9 + i * 0.8)))
                        x = fl + 4 + i * 6
                        arcade.draw_line(x, cy - hgt / 2, x, cy + hgt / 2, a(BLUE, 210), 2.5)
                L.live(wave)
                L.text(self.tx('listen', 'Listening…  tap the mic to stop', 12, MUTED, anchor_y='center'),
                       fl + n * 6 + 12, cy)
            elif self.transcribing:
                L.text(self.tx('hearing', 'Transcribing…', 12, MUTED, anchor_y='center'), fl + 2, cy)
            else:
                self.field.draw(L, fl, b + 6, fr, t - 6)
                self.hit((fl, b, fr, t), 'field', 'text')

            L2 = self.layers['base2']                # the round buttons sit above the bar's glass
            mx, my = self.c_mic
            hot_m = self.hover == 'mic'
            mrect = self.jel('mic', (mx - 17, my - 17, mx + 17, my + 17), grow=0.08, squash=0.16)
            L2.glass(*mrect, 17, tint=((BLUE[0], BLUE[1], BLUE[2], 0.80) if rec else
                                       (255, 255, 255, 0.50 if hot_m else 0.28)), edge=8.0, refract=6.0, frost=0.4,
                     shadow=0.28, spread=7.0, drop=3.0, adapt=0.0, rim=1.3, spec=0.9, inner=0.14)
            L = L2
            if rec:
                L.live(lambda: arcade.draw_circle_outline(mx, my, 20 + 7 * min(1.0, self.mic.level * 14) +
                                                          2 * math.sin(time.perf_counter() * 5), a(BLUE, 110), 2,
                                                          num_segments=40))
                ink = WHITE
            else:
                ink = BLUE if hot_m else NAVY
            self._mic_icon(L, mx, my, ink)
            if not self.mic.available:
                L.line(mx - 8, my - 8, mx + 8, my + 8, ink, 1.8)
            self.hit((mx - 22, my - 22, mx + 22, my + 22), 'mic')

            sx, sy = self.c_send
            enabled = bool(self.field.text.strip())
            L.glass(*self.jel('send', (sx - 17, sy - 17, sx + 17, sy + 17), grow=0.08, squash=0.16), 17,
                    tint=((BLUE[0], BLUE[1], BLUE[2], 0.86) if enabled else (255, 255, 255, 0.22)), edge=8.0,
                    refract=6.0, frost=0.4, shadow=0.30, spread=7.0, drop=3.0, adapt=0.0, rim=1.3, spec=0.9, inner=0.14)
            arrow = WHITE if enabled else MUTED
            L.fill([(sx, sy + 8), (sx - 7, sy + 1), (sx + 7, sy + 1)], arrow)
            L.fill([(sx - 1.6, sy - 8), (sx + 1.6, sy - 8), (sx + 1.6, sy + 2), (sx - 1.6, sy + 2)], arrow)
            self.hit((sx - 22, sy - 22, sx + 22, sy + 22), 'send')

        if not self.chat_enabled:                    # the bar is always there: off, it says how to switch chat on
            l, b, r, t = self.r_bar
            cy = (b + t) / 2
            hot = self.hover == 'bar_off'
            L.glass(l, b, r, t, (t - b) / 2, tint=(255, 255, 255, 0.40 if hot else 0.30), edge=9.0, refract=7.0,
                    frost=0.85, shadow=0.28, spread=12.0, drop=5.0, adapt=0.5)
            head = self.tx('baroff', 'Chat is off', 12.5, NAVY, anchor_y='center')
            L.text(head, l + 26, cy)
            cl = (r - 116, cy - 16, r - 14, cy + 16)
            avail = cl[0] - 16 - (l + 26 + head.w() + 18)             # (a big interface or a narrow window: cut with …)
            if avail > 70:
                self.tx('baroff2', 'Choose a brain in Settings to talk to her.', 12, MUTED, anchor_y='center')
                L.text(self.fit('baroff2', 'Choose a brain in Settings to talk to her.', 12, MUTED, avail),
                       l + 26 + head.w() + 18, cy)
            L.glass(*self.jel('baroff', cl, grow=0.06, squash=0.12), 16, tint=(BLUE[0], BLUE[1], BLUE[2], 0.80),
                    edge=8.0, refract=6.0, frost=0.4, shadow=0.30, spread=7.0, drop=3.0, adapt=0.0, rim=1.3, spec=0.9,
                    inner=0.14)
            L.text(self.tx('baroff3', 'Set up', 12, WHITE, anchor_x='center', anchor_y='center'),
                   (cl[0] + cl[2]) / 2, cy)
            self.hit(self.r_bar, 'bar_off')

        if time.perf_counter() < self.toast_until:
            tt = self.tx('toast', self.toast_text, 11.5, NAVY, anchor_x='center', anchor_y='center')
            tw = tt.w() + 32
            ty, tx = self.top - self.BTN / 2, self.cx
            L.fill(rounded(tx - tw / 2, ty - 15, tx + tw / 2, ty + 15, 15), a(WHITE, 252))
            L.outline(rounded(tx - tw / 2, ty - 15, tx + tw / 2, ty + 15, 15), LINE)
            L.text(tt, tx, ty)

    def _mic_icon(self, L, cx, cy, ink):
        L.fill(rounded(cx - 3.8, cy - 1, cx + 3.8, cy + 9, 3.8, 4), ink)
        arc = [(cx + 7 * math.cos(math.radians(d)), cy + 2 + 7 * math.sin(math.radians(d))) for d in range(180, 361, 15)]
        L.outline(arc, ink, 1.8, closed=False)
        L.line(cx, cy - 5, cx, cy - 8.5, ink, 1.8)
        L.line(cx - 4, cy - 8.5, cx + 4, cy - 8.5, ink, 1.8)

    # ---- speech card --------------------------------------------------------------------------------------------

    # Dialogue box (Blue Archive / visual-novel style): centred above the chat bar, her name on an accent tab, the
    # Japanese line typing itself in at about speaking pace, the English subtitle under it. The character's
    # character.json "card" section names it (display_name, subtitle, accent); "style": "anchored" keeps the
    # older floating card beside her head.
    CARD_CPS = 16.0          # Japanese characters revealed per second (about her speaking pace)
    CARD_MAX_W = 820

    def _card(self):
        L = self.layers['card']
        L.begin()
        p = ease(self.card_p)
        if p <= 0:
            return
        card_cfg = pack.current().cfg.get('card', {})
        mode = self.settings.get('subtitles', 'Both')
        if mode == 'Off' and not self.waiting and self.pending is None and self.state != 'THINKING':
            return
        thinking = (self.waiting or self.pending is not None) and self.state == 'THINKING'
        if not thinking and not self.card_text:
            return                                   # (nothing to show: no empty box while the card fades)
        accent = parse_hex_color(card_cfg.get('accent')) if card_cfg.get('theme') != 'accent' else None
        accent = accent or BLUE
        jp, en = ('', '') if thinking else (self.card_text, self.card_english)
        if mode == 'English' and en:
            first, second = en, ''
        elif mode == 'Japanese' or not en:
            first, second = jp, ''
        else:
            first, second = jp, en
        bw = min(float(card_cfg.get('width', self.CARD_MAX_W)), self.w - 64)
        pad = 26
        bottom = self.r_bar[3] + 20
        # a long reply never reaches her face: the box stops at her chin and the text turns pages instead
        shown_all = int((time.perf_counter() - getattr(self, 'card_t0', 0.0)) * slider_value(self.settings, 'card_speed'))
        page = (0, 1, 0.0)                           # (index, count, typed fraction of the page)
        if not thinking and first:
            room = self._card_room(card_cfg, bottom)
            if room is not None:
                pages, en_pages = self._card_pages(first, second, bw - 2 * pad, room)
                if len(pages) > 1:
                    pos, hold = 0, max(8, int(0.9 * slider_value(self.settings, 'card_speed')))
                    k_i = len(pages) - 1
                    for k_i, pg in enumerate(pages):
                        span = len(pg) + (hold if k_i < len(pages) - 1 else 10 ** 9)
                        if shown_all < pos + span:
                            break
                        pos += span
                    pg = pages[k_i]
                    page = (k_i, len(pages), min(1.0, (shown_all - pos) / max(1, len(pg))))
                    first, second = pg, (en_pages[k_i] if en_pages else '')
        # height from the full text (the box never grows while the line types in)
        full = self.tx(('card-full', int(bw)), first, 15.5, WHITE, width=bw - 2 * pad, anchor_y='top')
        h1 = 20 if thinking else max(full.h(), 22)
        sub = None
        if second:
            sub = self.tx(('card-sub', int(bw)), second, 11, (205, 214, 232), width=bw - 2 * pad, anchor_y='top')
        bh_goal = 38 + h1 + (10 + sub.h() if sub is not None else 0) + 24
        now_t = time.perf_counter()                  # the box eases to its height (the English arriving a moment after the Japanese must not make it jump)
        if p < 0.3 or getattr(self, '_card_h', None) is None or now_t - getattr(self, '_card_h_t', 0.0) > 0.5:
            self._card_h = bh_goal
        else:
            self._card_h += (bh_goal - self._card_h) * min(0.35, (now_t - self._card_h_t) * 10.0)   # (a slow frame must not make it jump)
        if getattr(self, '_card_trace', None) is not None:    # (tests: the height of every drawn frame)
            self._card_trace.append(self._card_h)
        self._card_h_t = now_t
        bh = self._card_h
        x0 = self.cx - bw / 2
        b = bottom - (1 - p) * 12                    # rises a little as it fades in
        t = b + bh
        # shadow, translucent ink panel, hairline highlight
        L.glass(x0, b, x0 + bw, t, 18, tint=(16, 22, 40, 0.80), alpha=p, edge=8.0, refract=6.0, frost=0.85,
                shadow=0.34, spread=16.0, drop=6.0, adapt=0.0, rim=0.55, spec=0.35, fresnel=0.35, inner=0.0)
        L.line(x0 + 18, t - 1, x0 + bw - 18, t - 1, a(accent, int(150 * p)), 1.2)
        # name tab on the top edge
        name_text = card_cfg.get('display_name', pack.current().cfg.get('name', ''))
        name = self.head(('cardname', name_text), name_text, 11.5, WHITE)
        tw = name.w() + 28
        tl, tb = x0 + 22, t - 13
        L.fill(rounded(tl, tb, tl + tw, tb + 26, 13), a(accent, int(255 * p)))
        L.text(name, tl + 14, tb + 8, p)
        subtitle = card_cfg.get('subtitle') or pack.current().cfg.get('ui', {}).get('card_club', '')
        if subtitle:                                 # inside the panel, beside the tab
            L.text(self.tx(('cardclub', subtitle), subtitle, 8.5, (150, 164, 192)), tl + tw + 12, t - 17, p)
        if thinking:
            def dots():
                tt = time.perf_counter()
                for i in range(3):
                    al = 0.35 + 0.65 * max(0.0, math.sin(tt * 6 - i * 0.7))
                    arcade.draw_circle_filled(x0 + pad + 6 + i * 14, t - 44, 3.8, a(accent, 255 * al * p),
                                              num_segments=14)
            L.live(dots)
        else:
            k = (page[2] if page[1] > 1 else min(1.0, shown_all / max(1, len(jp)))) if (first is jp or page[1] > 1) else 1.0
            part = first if k >= 1.0 else first[:max(1, int(len(first) * k))]
            body = self.tx(('card-body', int(bw)), part, 15.5, WHITE, width=bw - 2 * pad, anchor_y='top')
            L.text(body, x0 + pad, t - 34, p)
            if sub is not None:
                # the subtitle fades in once the spoken line has mostly typed in
                L.text(sub, x0 + pad, t - 34 - h1 - 10, p * min(1.0, max(0.0, (k - 0.35) / 0.4)))
        self.hit((x0, b, x0 + bw, t + 14), 'card')

    def _face_scale(self):
        """How much bigger (or smaller) her face is now than where character.json's card.face_bounds were measured: those are UI pixels at the
        character's own framing, and the user's zoom (wheel / slider) or another stage zoom scales the whole picture, face included."""
        win = self.win
        ref = 1.0 if getattr(getattr(win, 'model', None), 'kind', 'spine') == 'spine' else float(getattr(win, 'START_ZOOM', 1.0) or 1.0)
        try:
            return max(0.5, min(8.0, float(win.zoom) / ref))
        except (AttributeError, TypeError, ValueError, ZeroDivisionError):
            return 1.0

    def _card_room(self, card_cfg, bottom):
        """Height the dialogue box may use: from the chat bar up to just under her chin (None: no limit known)."""
        model = getattr(self.win, 'model', None)
        name = card_cfg.get('anchor', '')
        if model is None or not name:
            return None
        try:
            bone = model.skel.find_bone(name)
            sx, sy, ox, oy = self.win.frame_view()
            ww, wh = self.win.get_size()
            ay = (bone.world_y * sy + oy + 1) * wh / 2 / self.scale
        except (AttributeError, KeyError, ValueError, TypeError):
            return None
        k = self._face_scale()
        face_h = float(card_cfg.get('face_bounds', (118, 142))[1]) * k  # UI pixels below the anchor to her chin (per character, at her framing)
        gap = float(card_cfg.get('face_gap', 18))
        return max(120.0, min(ay - face_h - gap - bottom, 0.62 * self.h))

    def _card_pages(self, first, second, width, room):
        """Split the line into pages that each fit `room` (a page ends at a sentence end where it can); the English
        subtitle is split the same number of ways. Returns (pages, english pages or [])."""
        per_line = max(8, int(width / 15.5))
        lines = max(1, int((room - 38 - 24 - (46 if second else 0)) / (15.5 * 1.5)))
        cap = max(per_line, int(per_line * lines * 0.9))
        units, cur = [], ''
        for ch in first:
            cur += ch
            if ch in '。！？!?…\n' and len(cur) >= 6:
                units.append(cur); cur = ''
        if cur:
            units.append(cur)
        pages, buf = [], ''
        for u in units:
            while len(u) > cap:                      # one very long sentence: cut it at a comma or a space, else at the cap
                cut = max(u.rfind(c, 0, cap) for c in '、, ')
                cut = cut + 1 if cut > cap // 3 else cap
                if buf:
                    pages.append(buf); buf = ''
                pages.append(u[:cut]); u = u[cut:]
            if len(buf) + len(u) > cap and buf:
                pages.append(buf); buf = ''
            buf += u
        if buf:
            pages.append(buf)
        pages = [pg.strip() for pg in pages if pg.strip()] or [first]
        en = []
        if second:
            sents = [x for x in re.split(r'(?<=[.!?])\s+', second.strip()) if x]
            n = len(pages)
            if len(sents) >= n:
                # each page gets the English sentences that cover the same share of the whole as its Japanese does
                total_jp = float(sum(len(pg) for pg in pages)); total_en = float(sum(len(x) for x in sents))
                en, i, jp_cum, en_cum = [], 0, 0.0, 0.0
                for k, pg in enumerate(pages):
                    jp_cum += len(pg); chunk = []
                    last = k == n - 1
                    while i < len(sents) and (last or en_cum + len(sents[i]) / 2.0 <= jp_cum / total_jp * total_en or not chunk):
                        if not last and len(sents) - i <= n - 1 - k:
                            break                    # keep one sentence for each page still to come
                        chunk.append(sents[i]); en_cum += len(sents[i]); i += 1
                    en.append(' '.join(chunk))
            else:
                en = [second] + [''] * (n - 1)
        return pages, en

    def _speech_card_position(self, card_cfg, width, height):
        margin = 20
        model = getattr(self.win, 'model', None)
        anchor_name = card_cfg.get('anchor', '')
        bone = None
        if model is not None and anchor_name:
            try:
                bone = model.skel.find_bone(anchor_name)
            except (AttributeError, KeyError, ValueError):
                bone = None
        if bone is None:
            return (max(margin, min(self.cx - width / 2, self.w - width - margin)),
                    (self.r_bar[3] if self.chat_enabled else 28) + 18)

        sx, sy, ox, oy = self.win.frame_view()
        ww, wh = self.win.get_size()
        ax = (bone.world_x * sx + ox + 1) * ww / 2 / self.scale
        ay = (bone.world_y * sy + oy + 1) * wh / 2 / self.scale
        offset = card_cfg.get('offset', (230, -115))
        offset_x, offset_y = (float(offset[0]), float(offset[1]))
        face = card_cfg.get('face_bounds', (118, 142))
        k = self._face_scale()
        face_w, face_h = float(face[0]) * k, float(face[1]) * k
        gap = float(card_cfg.get('face_gap', 18))
        low_x, high_x = margin, max(margin, self.w - width - margin)
        candidates = [
            ('right', ax + face_w + gap),
            ('left', ax - face_w - gap - width),
        ]
        preferred = card_cfg.get('side', 'right')
        candidates.sort(key=lambda item: item[0] != preferred)
        x0 = None
        for _side, candidate in candidates:
            candidate = max(low_x, min(candidate, high_x))
            if candidate + width <= ax - face_w or candidate >= ax + face_w:
                x0 = candidate
                break
        if x0 is None:
            x0 = max(low_x, min(ax + offset_x - width / 2, high_x))

        b = ay + offset_y
        b = max(margin, min(b, self.h - height - margin))
        if b < ay + face_h and b + height > ay - face_h:
            below = ay - face_h - height - gap
            above = ay + face_h + gap
            b = below if below >= margin else min(above, self.h - height - margin)
        return x0, b

    # ---- top buttons --------------------------------------------------------------------------------------------

    def _top(self):
        L = self.layers['top']
        L.begin()
        for r, kind, on in ((self.r_menu, 'menu', self.drawer_open), (self.r_full, 'full', bool(self.win.fullscreen)),
                            (self.r_gear, 'gear', self.modal_open)):
            if kind in ('gear', 'full') and self.modal_p > 0.5:
                continue                              # under the settings card's dim
            l, b, rr, t = r
            hot = self.hover == kind
            cx, cy = (l + rr) / 2, (b + t) / 2
            tint = (BLUE[0], BLUE[1], BLUE[2], 0.22) if on else (40, 52, 88, 0.16 if hot else 0.08)   # clear glass, a hair of shade
            L.glass(*self.jel(kind, r, grow=0.07, squash=0.14), 15, tint=tint, edge=10.0, refract=9.0, frost=0.06,
                    shadow=0.30, spread=10.0, drop=4.0, adapt=0.0, sat=0.2, spec=0.35)
            ink = BLUE if on or hot else NAVY
            if kind == 'menu':                        # ☰ morphs into ×
                p = ease(self.drawer_p)
                lerp = lambda u, v: u + (v - u) * p
                L.line(lerp(cx - 8, cx - 6), lerp(cy + 5, cy + 6), lerp(cx + 8, cx + 6), lerp(cy + 5, cy - 6), ink, 2)
                if p < 0.99:
                    L.line(cx - 8, cy, cx + 8 - 8 * p, cy, a(ink, 255 * (1 - p)), 2)
                L.line(lerp(cx - 8, cx - 6), lerp(cy - 5, cy - 6), lerp(cx + 8, cx + 6), lerp(cy - 5, cy + 6), ink, 2)
            elif kind == 'full':                      # four corner brackets: pointing out = enter, in = leave
                o, d = (9.0, -1) if not on else (4.5, 1)      # out: corners far apart, arms inward; in: corners close, arms outward
                for sx in (-1, 1):
                    for sy in (-1, 1):
                        px, py = cx + sx * o, cy + sy * o
                        L.line(px, py, px + d * sx * 5.5, py, ink, 2)
                        L.line(px, py, px, py + d * sy * 5.5, ink, 2)
            else:
                L.outline(cog(cx, cy, 10.5, 7.4, 8), ink, 2.0)         # a real cog: eight teeth and a hub hole
                L.outline(circle(cx, cy, 3.3, 20), ink, 2.0)
            self.hit(r, kind)

    # ---- chats drawer -------------------------------------------------------------------------------------------

    def _drawer(self):
        L, Lst = self.layers['drawer'], self.layers['list']
        p = ease(self.drawer_p)
        sp = self.drawer_s
        dw, h = self.dw, self.h
        l = -dw * (1 - min(sp, 1.0))
        r = l + dw + max(sp - 1.0, 0.0) * dw      # overshoot stretches the panel like jelly
        L.glass(l + 10, 10, r - 10, h - 10, 30, alpha=min(1.0, p * 1.6))
        self.hit((l, 0, r, h), 'drawer', None)
        L = self.layers['drawer2']                # controls sit on their own layer, above the panel's glass
        # brand lockup, to the right of the menu button
        wy = self.top - self.BTN / 2 - 6
        logo_size = 50
        L.live(lambda: arcade.draw_texture_rect(self.logo, arcade.LBWH(l + 57, wy - 21, logo_size, logo_size)))
        L.text(self.head('wm1', 'Angel Engine', 15, NAVY), l + 116, wy - 1)
        y = self.top - self.BTN - 18
        if self.view_ == 'thread' and self.cur is not None and self.cur in self.convs:
            self._thread(L, Lst, l, r, y)
            return
        self.view_ = 'list'
        # new chat
        nb = (l + 16, y - 38, r - 16, y)
        L.glass(*self.jel('new', nb), 16, tint=(BLUE[0], BLUE[1], BLUE[2], 0.24), edge=10.0, refract=6.0, frost=0.5,
                shadow=0.26, spread=10.0, drop=3.5, adapt=0.0, rim=1.5, spec=1.0, inner=0.16)
        L.text(self.tx('new', '+  New chat', 11.5, BLUE, weight='normal', anchor_x='center', anchor_y='center'),
               (nb[0] + nb[2]) / 2, (nb[1] + nb[3]) / 2 + 1)
        self.hit(nb, 'new')
        y -= 50
        # search
        sb = (l + 16, y - 34, r - 16, y)
        L.glass(*sb, 17, tint=(255, 255, 255, 0.42), edge=8.0, refract=4.0, frost=0.7, shadow=0.18, spread=7.0,
                drop=2.0, adapt=0.3)
        if self.search.focus:
            L.outline(rounded(*sb, 17), a(BLUE_2, 220), 1.4)
        scy = (sb[1] + sb[3]) / 2
        L.outline(circle(sb[0] + 17, scy + 1.5, 5, 18), MUTED, 1.6)
        L.line(sb[0] + 20.5, scy - 2, sb[0] + 24, scy - 5.5, MUTED, 1.8)
        self.search.draw(L, sb[0] + 32, sb[1] + 4, sb[2] - (28 if self.search.text else 10), sb[3] - 4)
        self.hit(sb, 'search', 'text')
        if self.search.text:
            xx, xy = sb[2] - 15, scy
            L.line(xx - 4, xy - 4, xx + 4, xy + 4, MUTED, 1.6)
            L.line(xx - 4, xy + 4, xx + 4, xy - 4, MUTED, 1.6)
            self.hit((xx - 15, xy - 15, xx + 15, xy + 15), 'search:clear')
        y -= 52
        recent = self.tx('recent', 'RECENT', 8.5, MUTED)
        L.text(recent, l + 18, y)
        L.line(l + 26 + recent.w(), y + 3.5, r - 16, y + 3.5, LINE)
        y -= 12
        area = (l + 8, 12, r - 8, y)
        q = self.search.text.strip().lower()
        items = [c for c in self.convs if c['messages'] and (not q or q in c['title'].lower() or
                                                              any(q in m['text'].lower() for m in c['messages']))]
        if not items:
            cy = (area[1] + area[3]) / 2 + 10
            bx = (l + r) / 2
            if q:
                L.text(self.fit('nomatch', f'No chats match “{self.search.text.strip()}”', 11.5, MUTED, r - l - 40),
                       l + 20, cy)
            else:
                L.outline(rounded(bx - 20, cy + 12, bx + 20, cy + 40, 9), SKY, 2)
                L.fill([(bx - 9, cy + 13), (bx - 1, cy + 13), (bx - 12, cy + 5)], SKY)
                L.text(self.tx('empty1', 'No conversations yet', 13, NAVY, anchor_x='center'), bx, cy - 8)
                L.text(self.tx('empty2', ui_text('empty_chat'), 11, MUTED, anchor_x='center'), bx, cy - 28)
            return
        Lst.begin(clip=area)
        self.r_scroll, self.scroll_key = area, 'list'
        self.hit(area, 'area', None)
        ih, gap = 58, 4
        total = len(items) * (ih + gap)
        self.content_h['list'] = total
        self.list_scroll = max(0.0, min(self.list_scroll, max(total - (area[3] - area[1]), 0.0)))
        yy = area[3] + self.list_scroll
        tw = (r - 16) - (l + 26) - 46
        for c in items:
            it = (l + 10, yy - ih, r - 10, yy)
            yy -= ih + gap
            if it[1] > area[3] or it[3] < area[1]:
                continue
            sel = c is self.cur
            hov = self.hover == 'conv:' + c['id']
            whole = it[1] >= area[1] and it[3] <= area[3]        # glass ignores the list's clip: only when fully inside
            if sel or hov:
                if whole:
                    Lst.glass(*self.jel('conv:' + c['id'], it, grow=0.02, squash=0.07), 14,
                              tint=((BLUE[0], BLUE[1], BLUE[2], 0.18) if sel else (255, 255, 255, 0.42)), edge=9.0,
                              refract=4.0, frost=0.5, shadow=0.18, spread=7.0, drop=2.0, adapt=0.0, inner=0.10)
                elif sel:
                    Lst.fill(rounded(*it, 10), a(SKY, 80))
                else:
                    Lst.fill(rounded(*it, 10), WHITE)
                    Lst.outline(rounded(*it, 10), LINE)
            if sel:
                Lst.fill(rounded(it[0], it[1] + 12, it[0] + 3, it[3] - 12, 1.5), BLUE)
            show = whole and self.row_hot(c['id'])               # the three buttons replace the time while the pointer is on the row
            twr = tw - (74 if show else 0)
            Lst.text(self.fit(('title', c['id'], show), c['title'], 12.5, NAVY, twr), it[0] + 16, it[3] - 23)
            if not show:
                Lst.text(self.tx(('when', c['id']), stamp(c['updated']), 9.5, MUTED, anchor_x='right'), it[2] - 12,
                         it[3] - 22)
            last = c['messages'][-1]
            who = 'You: ' if last['who'] == 'you' else ''
            asking = show and self.del_ask is not None and self.del_ask[0] == c['id'] and time.perf_counter() < self.del_ask[1]
            if asking:                                                 # the question takes the preview's line, in red, so nothing is drawn over anything
                Lst.text(self.fit(('delask', c['id']), 'Click the bin again to delete this chat', 10.5, (200, 60, 60), tw + 40), it[0] + 16, it[3] - 43)
            else:
                Lst.text(self.fit(('last', c['id']), who + last['text'], 10.5, MUTED, tw + 40), it[0] + 16, it[3] - 43)
            self.hit(it, 'conv:' + c['id'])
            if show:
                self._row_buttons(Lst, c, it)

    ROW_BUTTONS = (('cvres', 'Resume this chat'), ('cvexp', 'Export as a text file'), ('cvdel', 'Delete'))

    def row_hot(self, cid):
        return isinstance(self.hover, str) and self.hover.split(':', 1)[-1] == cid and self.hover.split(':', 1)[0] in ('conv', 'cvres', 'cvexp', 'cvdel')

    def _row_buttons(self, L, c, it):
        """Resume, export and delete for one chat: three small round buttons at the right of its row."""
        ask = self.del_ask is not None and self.del_ask[0] == c['id'] and time.perf_counter() < self.del_ask[1]
        cy = it[3] - 22
        for i, (kind, tip) in enumerate(self.ROW_BUTTONS):
            cx = it[2] - 20 - (2 - i) * 24
            name = kind + ':' + c['id']
            hot = self.hover == name
            red = kind == 'cvdel' and (hot or ask)
            L.fill(circle(cx, cy, 10.5, 24), a((220, 72, 72) if red else (BLUE if hot else SKY), 255 if (hot or red) else 120))
            ink = WHITE if (hot or red) else NAVY
            if kind == 'cvres':                                           # a play triangle
                L.fill([(cx - 3, cy - 4.5), (cx - 3, cy + 4.5), (cx + 4.5, cy)], ink)
            elif kind == 'cvexp':                                         # an arrow into a tray
                L.line(cx, cy + 5, cx, cy - 2.5, ink, 1.6)
                L.line(cx - 3.2, cy - 0.5, cx, cy - 3.6, ink, 1.6)
                L.line(cx + 3.2, cy - 0.5, cx, cy - 3.6, ink, 1.6)
                L.line(cx - 5, cy - 6, cx + 5, cy - 6, ink, 1.6)
            else:                                                          # a bin
                L.line(cx - 5, cy + 4, cx + 5, cy + 4, ink, 1.6)
                L.line(cx - 1.8, cy + 4, cx - 1.8, cy + 6, ink, 1.4)
                L.line(cx + 1.8, cy + 4, cx + 1.8, cy + 6, ink, 1.4)
                L.outline([(cx - 3.6, cy + 3), (cx + 3.6, cy + 3), (cx + 3, cy - 5.5), (cx - 3, cy - 5.5)], ink, 1.4)
            self.hit((cx - 12, cy - 12, cx + 12, cy + 12), name)

    def resume_chat(self, cid):
        """Carry on a chat: it becomes the current one (her memory of it comes from its messages), the drawer closes and the box is ready."""
        conv = next((c for c in self.convs if c['id'] == cid), None)
        if conv is None:
            return
        self.cur, self.view_, self.thread_scroll = conv, 'list', 0.0
        self.drawer_open = False
        self.field.focus, self.field.all, self.field.t0 = True, False, time.perf_counter()
        self.toast('Continuing “%s”' % conv['title'][:40])

    def delete_chat(self, cid):
        conv = next((c for c in self.convs if c['id'] == cid), None)
        if conv is None:
            return
        if self.del_ask is None or self.del_ask[0] != cid or time.perf_counter() > self.del_ask[1]:
            self.del_ask = (cid, time.perf_counter() + 3.0)           # the first click only asks
            return
        self.del_ask = None
        self.convs.remove(conv)
        if self.cur is conv:
            self.cur = None
            self.view_ = 'list'
        self.save_chats()
        self.toast('Chat deleted.')

    def export_chat(self, cid):
        """The chat as a text file in Documents/Angel Engine/Exports (it is shown there afterwards)."""
        conv = next((c for c in self.convs if c['id'] == cid), None)
        if conv is None:
            return
        who = char_name()
        lines = ['# ' + conv['title'], '', time.strftime('%Y-%m-%d %H:%M', time.localtime(conv['created'])) + '  ·  ' + who, '']
        for m in conv['messages']:
            lines.append('**%s**  %s' % ('You' if m['who'] == 'you' else who, time.strftime('%H:%M', time.localtime(m.get('t', conv['created'])))))
            lines.append(m['text'])
            if m.get('english'):
                lines.append('> ' + m['english'])
            lines.append('')
        folder = os.environ.get('ANGEL_EXPORT_DIR') or os.path.join(os.path.expanduser('~'), 'Documents', 'Angel Engine', 'Exports')
        name = re.sub(r'[^\w\- ]+', '', conv['title'])[:40].strip() or 'chat'
        path = os.path.join(folder, '%s %s.md' % (name, time.strftime('%Y%m%d-%H%M', time.localtime(conv['created']))))
        try:
            os.makedirs(folder, exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(lines))
        except OSError as e:
            self.toast("Couldn't export (%s)." % e.strerror)
            return
        self.toast('Exported to Documents/Angel Engine/Exports')
        if os.environ.get('ANGEL_EXPORT_DIR') is None:
            try:
                import subprocess
                if sys.platform == 'darwin':
                    subprocess.Popen(['open', '-R', path])
                elif sys.platform == 'win32':
                    subprocess.Popen(['explorer', '/select,', path])
            except OSError:
                pass

    def _thread(self, L, Lst, l, r, y):
        c = self.cur
        back = (l + 10, y - 30, l + 92, y)
        resume = (r - 96, y - 28, r - 14, y - 2)
        hot = self.hover == 'cvres:' + c['id']
        L.fill(rounded(*resume, 13), a(BLUE if hot else SKY, 255 if hot else 150))
        L.text(self.tx(('resume', hot), 'Resume', 11, WHITE if hot else BLUE, weight='normal', anchor_x='center', anchor_y='center'),
               (resume[0] + resume[2]) / 2, (resume[1] + resume[3]) / 2 + 1)
        self.hit(resume, 'cvres:' + c['id'])
        if self.hover == 'back':
            L.fill(rounded(*back, 10), a(SKY, 70))
        L.text(self.tx('back', '‹  Chats', 12, BLUE, anchor_y='center'), back[0] + 10,
               (back[1] + back[3]) / 2)
        self.hit(back, 'back')
        L.text(self.fit(('ttitle', c['id']), c['title'], 11.5, NAVY, resume[0] - back[2] - 24),
               back[2] + 10, (back[1] + back[3]) / 2 - 4)
        y -= 40
        L.line(l + 16, y, r - 16, y, LINE)
        area = (l + 8, 12, r - 8, y - 4)
        Lst.begin(clip=area)
        self.r_scroll, self.scroll_key = area, 'thread'
        self.hit(area, 'area', None)
        if not c['messages']:
            cy = (area[1] + area[3]) / 2
            L.text(self.tx('tempty1', 'New conversation', 13, NAVY, anchor_x='center'), (l + r) / 2, cy)
            L.text(self.tx('tempty2', 'Messages you send appear here.', 11, MUTED, anchor_x='center'), (l + r) / 2,
                   cy - 20)
            return
        grouped = []
        for message in c['messages']:
            if message['who'] == 'yuuka' and grouped and grouped[-1]['who'] == 'yuuka':
                grouped[-1]['text'] += '\n' + message['text']
                if message.get('english'):
                    grouped[-1]['english'] = ((grouped[-1].get('english', '') + '\n')
                                              if grouped[-1].get('english') else '') + message['english']
                grouped[-1]['t'] = message['t']
            else:
                grouped.append(dict(message))
        maxw = min(430.0, (area[2] - area[0] - 28) * 0.86)
        inner_w = max(40.0, maxw - 24)
        prepared = []
        for m in reversed(grouped):
            mine = m['who'] == 'you'
            display_text = m['text']
            if not mine:
                mode = self.settings.get('subtitles', 'English')
                english = m.get('english', '')
                if mode == 'English' and english:
                    display_text = english
                elif mode == 'Both' and english:
                    display_text = m['text'] + '\n' + english
                elif mode == 'Off':
                    display_text = m['text']
                elif mode == 'Japanese':
                    display_text = m['text']
            font = pyglet.font.load(BODY, 12.5 * self.k * ui_params.get('font_scale'), weight='normal')
            advance_cache = {}

            def advance(token):
                if token not in advance_cache:
                    glyphs, _offsets = font.get_glyphs(token)
                    advance_cache[token] = sum(glyph.advance for glyph in glyphs)
                return advance_cache[token]

            wrapped = kinsoku_wrap(display_text, advance, inner_w * self.k)
            body = self.tx(('msg', id(m), int(inner_w), display_text), display_text, 12.5,
                           ACCENT_TEXT if mine else NAVY, width=inner_w, anchor_y='top')
            body.set(wrapped)
            header_text = ('YOU' if mine else char_name().upper()) + '  ' + stamp(m['t'])
            header = self.tx(('who', id(m)), header_text, 8, MUTED,
                             anchor_x='right' if mine else 'left')
            bw = min(maxw, max(body.w() + 24, header.w() + 16))
            bh = body.h() + 38
            prepared.append((m, mine, body, header, bw, bh, bh + 12))

        thinking = (self.waiting or self.pending is not None) and self.state == 'THINKING'
        total = sum(item[6] for item in prepared) + (46 if thinking else 0)
        self.content_h['thread'] = total
        self.thread_scroll = max(0.0, min(self.thread_scroll, max(total - (area[3] - area[1] - 16), 0.0)))
        yb = area[1] + 8 + (46 if thinking else 0) - self.thread_scroll
        if thinking:
            bx, by = area[0] + 4, area[1] + 8 - self.thread_scroll
            Lst.fill(rounded(bx, by, bx + 62, by + 32, 14), WHITE)
            Lst.outline(rounded(bx, by, bx + 62, by + 32, 14), LINE)

            def dots():
                tt = time.perf_counter()
                for i in range(3):
                    al = 0.35 + 0.65 * max(0.0, math.sin(tt * 6 - i * 0.7))
                    arcade.draw_circle_filled(bx + 18 + i * 13, by + 16, 3.4, a(BLUE_2, 255 * al), num_segments=14)
            Lst.live(dots)
        for m, mine, body, header, bw, bh, step in prepared:
            if yb < area[3] and yb + bh > area[1]:
                if mine:
                    x1 = area[2] - 6
                    x0 = x1 - bw
                    Lst.fill(rounded(x0, yb, x1, yb + bh, 14), BLUE_2, BLUE)
                else:
                    x0 = area[0] + 4
                    x1 = x0 + bw
                    Lst.fill(rounded(x0, yb, x1, yb + bh, 14), WHITE)
                    Lst.outline(rounded(x0, yb, x1, yb + bh, 14), LINE)
                Lst.text(header, x1 - 12 if mine else x0 + 12, yb + bh - 13)
                Lst.text(body, x0 + 12, yb + bh - 27)
            yb += step

    # ---- settings -----------------------------------------------------------------------------------------------

    def _modal(self):
        L = self.layers['modal']
        p = ease(self.modal_p)
        w, h = self.w, self.h
        self.layers['scrim'].fill([(0, 0), (w, 0), (w, h), (0, h)], a(NAVY, 46 * p))   # below the glass, so it is blurred with the scene
        self.hit((0, 0, w, h), 'dim', None)
        mw, mh = self.mw, self.mh
        x0 = (w - mw) / 2
        y0 = (h - self.inset - mh) / 2 - 14 * (1 - self.modal_s)
        x1, y1 = x0 + mw, y0 + mh
        L.glass(x0, y0, x1, y1, 24, tint=(255, 255, 255, 0.52), alpha=p, edge=14.0, refract=9.0, frost=0.92,
                spread=30.0, drop=12.0, adapt=0.5)
        L = self.layers['modal2']                 # controls sit above the card's glass so they can be glass too
        sw = 190 if mw >= 600 else 150
        L.line(x0 + sw, y0 + 14, x0 + sw, y1 - 14, a(LINE, 255 * p))
        self.hit((x0, y0, x1, y1), 'panel', None)
        # sidebar
        L.text(self.head('sett', 'Settings', 18, NAVY), x0 + 22, y1 - 40, p)
        L.text(self.tx('setsub', 'PREFERENCES', 7.5, MUTED), x0 + 23, y1 - 56, p)
        ny = y1 - 76
        nh = max(30, min(38, (mh - 96) / len(SECTIONS)))
        for name in SECTIONS:
            it = (x0 + 12, ny - nh + 4, x0 + sw - 12, ny)
            sel = name == self.section
            hot = self.hover == 'nav:' + name
            if sel or hot:
                tint = (BLUE[0], BLUE[1], BLUE[2], 0.16) if sel else (255, 255, 255, 0.30)
                L.glass(*self.jel('nav:' + name, it, grow=0.03, squash=0.10), 13, tint=tint, alpha=p, edge=8.0,
                        refract=4.0, frost=0.45, shadow=0.20, spread=7.0, drop=2.0, adapt=0.0)
            if sel:
                L.fill(rounded(it[0] + 6, it[1] + 9, it[0] + 9, it[3] - 9, 1.5), a(BLUE, 255 * p))
            L.text(self.tx(('nav', name, sel, hot), name, 11.5,
                           BLUE if sel else (NAVY if hot else GREY), weight='normal', anchor_y='center'),
                   it[0] + 18, (it[1] + it[3]) / 2, p)
            self.hit(it, 'nav:' + name)
            ny -= nh
        # close
        cb = (x1 - 46, y1 - 46, x1 - 14, y1 - 14)
        L.glass(*self.jel('close', cb, grow=0.10, squash=0.16), 16,
                tint=(255, 255, 255, 0.34 if self.hover == 'close' else 0.0), alpha=p * (1.0 if self.hover == 'close' else 0.0),
                edge=7.0, refract=5.0, frost=0.4, shadow=0.22, spread=6.0, drop=2.0, adapt=0.0)
        cx, cy = (cb[0] + cb[2]) / 2, (cb[1] + cb[3]) / 2
        L.line(cx - 6, cy - 6, cx + 6, cy + 6, a(NAVY, 255 * p), 1.8)
        L.line(cx - 6, cy + 6, cx + 6, cy - 6, a(NAVY, 255 * p), 1.8)
        self.hit(cb, 'close')
        # content
        cx0, cx1 = x0 + sw + 28, x1 - 28
        L.text(self.head('stitle', self.section, 20, NAVY), cx0, y1 - 42, p)
        L.fill([(cx0 + 1, y1 - 52), (cx0 + 20, y1 - 52), (cx0 + 21, y1 - 50), (cx0 + 2, y1 - 50)],
               a(BLUE, 255 * p))
        if self.section == 'Model':
            self._model_settings(L, cx0, cx1, y1 - 68, y0, p)
            return
        if self.section == 'Library':
            self._library(L, cx0, cx1, y1 - 66, y0, p)
            return
        if self.section == 'About':
            self._about(L, cx0, cx1, y1 - 80, y0, p)
            return
        rows = self._rows()
        top = y1 - 70
        tall = sum(self.OUTFIT_ROW if r[0] == 'outfits' else self.COLOR_ROW
                   for r in rows if r[0] in ('outfits', 'colors'))
        rest = max(len([r for r in rows if r[0] not in ('outfits', 'colors')]), 1)
        rh = max(36, min(62, (top - y0 - 14 - tall) / rest))
        self.sliders = {}
        y_row = top
        for i, row in enumerate(rows):
            kind, key, label, desc = row[:4]
            if kind == 'outfits':
                self._outfits(L, cx0, cx1, y_row, p)
                y_row -= self.OUTFIT_ROW
                if i < len(rows) - 1:
                    L.line(cx0, y_row, cx1, y_row, a(LINE, 255 * p))
                continue
            if kind == 'colors':
                self._color_picker(L, cx0, cx1, y_row, p)
                y_row -= self.COLOR_ROW
                if i < len(rows) - 1:
                    L.line(cx0, y_row, cx1, y_row, a(LINE, 255 * p))
                continue
            rcy = y_row - rh / 2
            y_row -= rh
            two = rh >= 50 and desc
            L.text(self.tx(('rl', key), label, 12.5, NAVY, weight='normal', anchor_y='center'), cx0,
                   rcy + (8 if two else 0), p)
            if two:
                L.text(self.tx(('rd', key), desc, 10, MUTED, anchor_y='center'), cx0, rcy - 10, p)
            if i < len(rows) - 1:
                L.line(cx0, y_row, cx1, y_row, a(LINE, 255 * p))
            if kind == 'toggle':
                self._toggle(L, key, cx1, rcy, p)
            elif kind == 'slider':
                self._slider(L, key, cx1, rcy, p)
            elif kind == 'button':
                self._button(L, key, row[4], row[5], cx1, rcy, p)
            elif kind == 'info':
                L.text(self.fit(('ri', key), row[4], 10.5, MUTED, (cx1 - cx0) * 0.5), cx1 - min(
                    self.fit(('ri', key), row[4], 10.5, MUTED, (cx1 - cx0) * 0.5).w(), (cx1 - cx0) * 0.5), rcy - 4, p)

    def _rows(self):
        confirm = time.perf_counter() < self.confirm_until
        return {
            'General': [
                ('toggle', 'bubble', 'Speech card', 'Show a card with what she says.'),
                ('toggle', 'save', 'Keep chats', 'Save conversations on this computer (data/).'),
                ('button', 'subtitles', 'Subtitles', 'English, Japanese, Both, or Off.',
                 self.settings.get('subtitles', 'English'), False),
                ('button', 'clear', 'Clear chats', 'Delete every saved conversation.',
                 'Confirm?' if confirm else 'Clear all', True)],
            'Appearance': [
                ('toggle', 'background', 'Room background', 'Show the office behind her (B).'),
                ('toggle', 'fullscreen', 'Fullscreen', 'Fill the whole screen.'),
                ('button', 'reset', 'Camera', 'Undo zoom and pan.', 'Reset view', False),
                ('colors', 'accent', 'Accent color', '')],
            'Scene': [
                ('button', 'bg_image', 'Background picture', 'Use your own image instead of her room.',
                 os.path.basename(self.settings.get('bg_image') or '') or 'Choose...', False),
                ('button', 'bg_reset', 'Her room', 'Go back to the room behind her.', 'Use room', False),
                ('toggle', 'background', 'Show background', 'Picture or room behind her (B).'),
                ('button', 'menu_music', 'Menu music', 'Hers, or Constant Moderato and Aoharu.', self._menu_music_label(), False),
                ('button', 'music_file', 'Your own song', 'Pick a song of yours to loop instead.',
                 os.path.basename(self.settings.get('music_file') or '') or 'Choose...', False),
                ('button', 'music_reset', 'Default music', 'Go back to her own track.', 'Use default', False),
                ('slider', 'music', 'Music volume', 'It dips while she talks.')],
            'Advanced': [
                ('button', 'eco', 'Eco mode', 'For slower computers: 30 fps, flat panels, the small translator, a smaller brain window.  Now: ' + eco.describe(self.settings),
                 str(self.settings.get('eco', 'auto')).title(), False)] + self._brain_quality_rows() + [
                ('toggle', 'glass', 'Glass effects', 'Blurred, refracting panels. Off: plain translucent panels, less GPU work.'),
                ('toggle', 'smooth_edges', 'Smooth edges', 'Extra edge smoothing on her art. Needs a restart; costs about 145 MB.'),
                ('slider', 'frame_rate', 'Frame rate', 'Lower is cooler; higher is smoother.'),
                ('toggle', 'skip_intro', 'Skip the opening', 'Start straight in her idle, no cutscene.'),
                ('slider', 'card_speed', 'Speech card typing', 'How fast her line types in on the card.'),
                ('slider', 'card_stay', 'Speech card stays', 'How long the card stays after she speaks.'),
                ('slider', 'zoom_max', 'Zoom limit', 'How far scrolling zooms in.')] + self._files_rows() + self._uninstall_rows(),
            'Manual': [
                ('info', 'm1', 'Headpat', '', 'Drag over her head'),
                ('info', 'm2', 'Poke', '', 'Click her head or chest'),
                ('info', 'm3', 'Look', '', 'She follows the cursor'),
                ('info', 'm4', 'Zoom  /  move', '', 'Scroll  /  right-drag'),
                ('info', 'm5', 'Chat', '', 'Type, Enter to send'),
                ('info', 'm6', 'Hide the room', '', 'B'),
                ('info', 'm7', 'Edit her', '', 'Character > Studio')],
            'Voice & Mic': [
                ('toggle', 'speak', 'Speak replies', 'Off: she answers in text only.'),
                ('toggle', 'lecture', 'Lecture mode', 'Long explanations, spoken while she writes. Stop with Cmd/Ctrl+.'),
                ('toggle', 'first_phrase', 'Start on her first phrase', 'Her voice starts on the words before the first comma: sooner, but that pause can sound different.'),
                ('slider', 'voice', 'Voice volume', ''),
                ('slider', 'music', 'Music volume', 'Background music; it dips while she talks.'),
                ('info', 'mic', 'Microphone', '', self.mic.name or 'Not found')] + self._voice_row(),
            'Character': [                                    # (her outfits are in the Library: not repeated here)
                ('toggle', 'follow', 'Eyes follow cursor', 'She watches the pointer.'),
                ('toggle', 'touch', 'Touch reactions', 'Head pats and pokes.'),
                ('button', 'studio', 'Studio', 'Edit touch areas, reactions, clips and numbers.',
                 'Open Studio', False)],
        }[self.section]

    def _files_rows(self):
        """Settings > Advanced: where her files are (chats, characters, models: many GB) and moving them to another folder or drive
        (engine/app/home_place.py). The app restarts after a move."""
        from engine.app import home_place
        why = home_place.movable()
        if why:
            return [('info', 'files_move', 'Her files', why, 'Beside the code')]
        if self._files is None:
            self._files = {}

            def count():
                self._files = {'used': home_place.used_bytes(), 'free': home_place.free_bytes(home_place.current())}
            threading.Thread(target=count, name='files-size', daemon=True).start()
        f, mv = self._files, self._files_move
        where = home_place.current()
        size = (' · %.1f GB, %.0f GB free there' % (f['used'] / 1e9, f['free'] / 1e9)) if f.get('used') is not None else ''
        label = 'Move...'
        if mv and mv['state'] == 'moving':
            label = '%d%%' % (100 * mv['done'] / max(1, mv['total']))
            where = 'Moving to ' + mv['to']
            size = ''
        elif mv and mv['state'] == 'confirm' and time.perf_counter() < mv['until']:
            label = 'Confirm?'
            where = 'Move to ' + mv['to'] + '? Angel Engine restarts afterwards.'
            size = ''
        return [('button', 'files_move', 'Her files', where + size, label, False)]

    def _files_click(self):
        """Move...: pick a folder; Confirm?: copy her files there, then restart (the old copy goes at the next start)."""
        from engine.app import home_place
        mv = self._files_move
        if mv and mv['state'] == 'moving':
            return
        if mv and mv['state'] == 'confirm' and time.perf_counter() < mv['until']:
            mv.update(state='moving', done=0, total=1)

            def progress(done, total):
                mv['done'], mv['total'] = done, total

            def finished(err):
                pick.later(lambda _v: self._files_moved(err), None)
            home_place.move_async(mv['to'], progress, finished)
            self.toast('Moving her files... (keep Angel Engine open)')
            return

        def chosen(folder):
            if not folder:
                return
            to = home_place.target_for(folder)
            why = home_place.check(to)
            if why:
                self.toast(why)
                return
            self._files_move = {'to': to, 'state': 'confirm', 'until': time.perf_counter() + 10.0}
            self.toast('Click Confirm? to move her files to ' + to + '.')
        if not pick.pick_folder('Choose where to keep her files (chats, characters, models)', chosen):
            self.toast('A folder dialog is already open.')

    def _files_moved(self, err):
        from engine.app import home_place
        if err:
            self._files_move = None
            self.toast(err)
            return
        self.toast('Her files are moved. Restarting...')
        try:
            home_place.restart()
        except Exception as ex:
            self.toast('Moved. Please restart Angel Engine (%s).' % ex)
            return
        pyglet.clock.schedule_once(lambda _dt: self.win.close(), 0.8)

    def _uninstall_rows(self):
        """Settings > Advanced on a Mac: remove the app (keep the user's folder) or everything (engine/app/uninstall.py). Windows has its
        uninstaller, which asks the same."""
        if sys.platform != 'darwin':
            return []
        from engine.app import uninstall
        why = uninstall.available()
        if why:
            return [('info', 'uninstall', 'Remove Angel Engine', why, 'Installed app only')]
        if self._home_size is None:
            self._home_size = -1

            def count():
                from engine import paths
                self._home_size = uninstall.size_of(os.environ['ANGEL_HOME']) + (
                    uninstall.size_of(paths.HOME) if os.path.realpath(paths.HOME) != os.path.realpath(os.environ['ANGEL_HOME']) else 0)
            threading.Thread(target=count, name='home-size', daemon=True).start()
        size = '' if self._home_size is None or self._home_size < 0 else ' (%.1f GB)' % (self._home_size / 1e9)
        key, until = self.uninstall_confirm
        armed = time.perf_counter() < until
        return [
            ('button', 'uninstall_keep', 'Remove the app', 'Deletes Angel Engine; keeps your chats, settings, characters and models.',
             'Confirm?' if armed and key == 'uninstall_keep' else 'Remove app', True),
            ('button', 'uninstall_all', 'Remove everything', 'Deletes Angel Engine and all its files%s: chats, settings, characters, models.' % size,
             'Confirm?' if armed and key == 'uninstall_all' else 'Delete all', True)]

    def _uninstall(self, key):
        """Second click within 3 s: start the remover and quit (the remover waits for the app to end, then deletes)."""
        armed, until = self.uninstall_confirm
        if armed != key or time.perf_counter() >= until:
            self.uninstall_confirm = (key, time.perf_counter() + 3.0)
            self.toast('Click again to confirm.')
            return
        self.uninstall_confirm = ('', 0.0)
        from engine.app import uninstall
        try:
            uninstall.start(keep_data=key == 'uninstall_keep')
        except Exception as err:
            import logging
            logging.getLogger(__name__).exception('removing Angel Engine failed')
            self.toast('Could not remove it: %s' % err)
            return
        self.toast('Removing Angel Engine...')
        pyglet.clock.schedule_once(lambda _dt: self.win.close(), 0.6)

    def _model_settings(self, L, x0, x1, top, bottom, p):
        manager = getattr(self.win, 'llm', None)
        if manager is None:
            return
        from engine.llm.catalog import fit as model_fits
        from engine.llm.catalog import models as catalog_models
        from engine.llm.platform import summary as platform_summary
        from engine.llm.service import API_PRESETS

        L.text(self.fit('llm-platform', platform_summary(manager.hardware), 9, MUTED, x1 - x0), x0, top - 13, p)
        top -= 28
        self._model_chip(L, (x0, top - 25, x0 + (x1 - x0 - 8) / 2, top), 'Local',
                         'model:provider:local', manager.config.get('provider') == 'local', p)
        self._model_chip(L, (x0 + (x1 - x0 + 8) / 2, top - 25, x1, top), 'API',
                         'model:provider:api', manager.config.get('provider') != 'local', p)
        top -= 34

        if manager.config.get('provider') != 'local':
            names = list(API_PRESETS)
            gap = 4
            chip_w = (x1 - x0 - 4 * gap) / 5
            for i, name in enumerate(names):
                row, col = divmod(i, 5)
                l = x0 + col * (chip_w + gap)
                t = top - row * 28
                label = {'openrouter': 'OpenRouter', 'deepseek': 'DeepSeek',
                         'lmstudio': 'LM Studio'}.get(name, name.title())
                self._model_chip(L, (l, t - 23, l + chip_w, t), label,
                                 'model:api-provider:' + name,
                                 manager.config.get('api_provider') == name, p, 8)
            top -= 60
            self._model_input(L, x0, x1, top, 'Base URL', 'api_base', self.model_api_base, p)
            top -= 44
            self._model_input(L, x0, x1, top, 'Model', 'api_name', self.model_api_name, p)
            top -= 44
            secret_name = manager.config.get('secret_name') or API_PRESETS[
                manager.config.get('api_provider', 'openai')][2]
            has_key = bool(manager.secrets.get(secret_name)) if secret_name else True
            self._model_input(L, x0, x1, top, 'API key', 'api_key', self.model_secret, p,
                              masked=True, saved=has_key)
            top -= 42
            self._model_action(L, (x1 - 94, top - 27, x1, top), 'Test', 'model:test', p)
            ready = 'Connected' if manager.connected else manager.status
            L.text(self.fit('llm-api-status', ready, 9.5, BLUE if manager.connected else MUTED, x1 - x0 - 110),
                   x0, top - 18, p)
            host = (urllib.parse.urlparse(str(manager.config.get('api_base') or '')).hostname or '').lower()
            local = host in ('localhost', '127.0.0.1', '::1', '0.0.0.0') or host.endswith('.local')
            note = 'Runs on your computer: chats stay here.' if local else 'Chats are sent to %s.' % (host or 'the provider')
            L.text(self.fit('llm-api-notice', note, 9, MUTED, x1 - x0), x0, top - 42, p)
            return

        repo = self.model_repo
        self._model_input(L, x0, x1 - 88, top, 'HF repo / search', 'repo', repo, p)
        self._model_action(L, (x1 - 82, top - 33, x1, top - 13), 'Browse', 'model:browse', p)
        top -= 44
        hf_saved = bool(manager.secrets.get('hf_token'))
        self._model_input(L, x0, x1, top, 'HF token', 'hf_token', self.model_secret, p,
                          masked=True, saved=hf_saved)
        top -= 42

        results = self.model_browse_result
        if results and results.get('kind') == 'files':
            files = [f for f in results.get('items', [])
                     if f.endswith(('.gguf', '.safetensors')) or f.endswith('.safetensors.index.json')][:2]
            for file_name in files:
                self._model_chip(L, (x0, top - 22, x1, top), file_name,
                                 'model:file:' + file_name, self.model_selected_file == file_name, p, 8)
                top -= 25
        elif results and results.get('kind') == 'models':
            found = results.get('items', [])[:2]
            for item in found:
                repo_id = item.get('id', '')
                self._model_chip(L, (x0, top - 22, x1, top), repo_id,
                                 'model:found:' + repo_id, self.model_repo.text == repo_id, p, 8)
                top -= 25
        else:
            top -= 2

        entries = catalog_models()
        custom_path = manager.config.get('local_path', '')
        custom_repo = manager.config.get('repo_id', '')
        has_custom = (manager.config.get('provider') == 'local' and custom_path
                      and os.path.isdir(custom_path) and custom_repo
                      and not any(e['repo_id'] == custom_repo for e in entries))
        display_entries = ([None] if has_custom else []) + entries
        budget = manager.hardware.get('model_budget_gb', 0)
        model_layer = self.layers['model-list']
        clip_bottom = min(bottom + 62, top - 48)
        self.model_list_rect = (x0, clip_bottom, x1, top)
        from engine.pkgmgr import fmt_size
        backend_name = {'mlx': 'MLX', 'lowbit': 'MLX low-bit', 'llamacpp': 'GGUF', 'transformers': 'Transformers'}
        cards = []
        for entry in display_entries:
            if entry is None:
                cards.append({'id': 'custom', 'family': custom_repo, 'name': custom_repo.split('/')[-1] or 'Custom model',
                              'meta': 'Your own model · installed', 'tag': '', 'ram_gb': 0, 'budget_gb': 0,
                              'selected': True, 'installed': True, 'hit': 'model:custom-installed'})
                continue
            runtime_key = {'mlx': 'mlx', 'lowbit': 'lowbit', 'llamacpp': 'llamacpp_python',
                           'transformers': 'transformers'}[entry['backend']]
            runtime_ok = manager.hardware['backends'].get(runtime_key, False)
            if entry['backend'] == 'llamacpp':
                runtime_ok = runtime_ok or manager.hardware['backends'].get('llamacpp_server', False)
            meta = f"{fmt_size(entry['size_bytes'])} · {backend_name.get(entry['backend'], entry['backend'])}"
            if not runtime_ok:
                meta += ' · runtime missing'
            elif entry.get('supported_by_upstream') is False:
                meta += ' · special runtime'
            bits = re.search(r'(\d)-?bit', entry['name'], re.I) or re.search(r'\b(Q\d)\b', entry['name'])
            cards.append({'id': entry['id'], 'family': re.split(r'[\s·]+', entry['name'].strip())[0],
                          'name': entry['name'].split('·')[0].strip(), 'meta': meta,
                          'tag': (bits.group(1) + '-BIT' if bits and bits.group(1).isdigit() else (bits.group(1) if bits else '')),
                          'ram_gb': float(entry.get('estimated_ram_gb') or 0), 'budget_gb': float(budget or 0),
                          'selected': entry['id'] == self.model_catalog_selection, 'installed': _model_installed(entry),
                          'hit': 'model:catalog:' + entry['id']})
        self._model_cards(model_layer, self.model_list_rect, cards, p)

        selected_entry = next((e for e in entries if e['id'] == self.model_catalog_selection), None)
        progress = manager.download_status
        if manager.loading:
            label = ('Preparing %s’s brain — one time only' if not manager.backend else 'Loading %s’s brain') % char_name()
            bar_rect = (x0, bottom + 14, x1 - 196, bottom + 19)
            L.fill(rounded(*bar_rect, 5), a(LINE, 255 * p))
            L.fill(rounded(bar_rect[0], bar_rect[1], bar_rect[0] + (bar_rect[2] - bar_rect[0]) * 0.18,
                           bar_rect[3], 5), a(BLUE, 255 * p))
            L.text(self.fit('llm-preparing', label, 9, MUTED, x1 - x0 - 200),
                   x0, bottom + 27, p)
        if progress['state'] == 'downloading':
            label, action = progress['message'], 'model:cancel-download'
        elif selected_entry:
            label = ' · '.join((manager.status, progress.get('message', '')
                                if progress['state'] in ('error', 'cancelled') else '')).strip(' ·')
            action = 'model:load'
        else:
            label = manager.status
            action = 'model:load'
        if not manager.loading:
            L.text(self.fit('llm-local-status', label, 9, MUTED, x1 - x0 - 200), x0, bottom + 27, p)
        self._model_action(L, (x1 - 178, bottom + 16, x1 - 90, bottom + 44),
                           'Cancel' if progress['state'] == 'downloading' else 'Download',
                           'model:cancel-download' if progress['state'] == 'downloading' else 'model:download', p)
        self._model_action(L, (x1 - 82, bottom + 16, x1, bottom + 44), 'Load', action, p)

    def _model_chip(self, L, rect, label, name, selected, p, size=9.5):
        L.fill(rounded(*rect, 8), a(SKY if selected else WHITE, 220 * p))
        L.outline(rounded(*rect, 8), a(BLUE if selected else LINE, 255 * p))
        L.text(self.fit(('model-chip', name), label, size, BLUE if selected else NAVY,
                        rect[2] - rect[0] - 14, weight='bold' if selected else 'normal'),
               rect[0] + 8, (rect[1] + rect[3]) / 2 - size / 2, p)
        self.hit(rect, name)

    def _model_action(self, L, rect, label, name, p):
        self._model_chip(L, rect, label, name, False, p, 9)

    def _model_input(self, L, x0, x1, top, label, key, field, p, masked=False, saved=False):
        L.text(self.tx(('model-label', key), label, 8.5, MUTED), x0, top - 5, p)
        rect = (x0, top - 33, x1, top - 13)
        L.fill(rounded(*rect, 6), a(WHITE, 255 * p))
        L.outline(rounded(*rect, 6), a(BLUE if field.focus else LINE, 255 * p))
        if masked:
            text = ('Saved · ' + '•' * 8) if saved else ('•' * min(len(self.model_key_draft), 12) or 'Not set')
            L.text(self.tx(('model-secret', key), text, 9, MUTED, anchor_y='center'),
                   rect[0] + 8, (rect[1] + rect[3]) / 2, p)
        else:
            field.draw(L, rect[0] + 7, rect[1] + 1, rect[2] - 5, rect[3] - 1, p)
        self.hit(rect, 'model:field:' + key, 'text')

    OUTFIT_ROW = 176                 # the outfit row's height (points)
    COLOR_ROW = 214
    CARD = (132, 94, 0, 12)          # card width, height, lean, corner radius (points)

    def _color_picker(self, L, x0, x1, top, p):
        L.text(self.tx(('rl', 'accent'), 'Accent color', 12.5, NAVY, weight='normal', anchor_y='center'),
               x0, top - 17, p)
        L.text(self.tx(('rd', 'accent'), 'The first is hers: it follows the character.', 10, MUTED, anchor_y='center'),
               x0, top - 35, p)
        cy = top - 68
        x = x0 + 10
        follow = bool(self.settings.get('accent_follow', True))
        hers = self.her_accent()
        if hers:                                      # first: hers (follows the character), a white dot in the middle
            color = parse_hex_color(hers)
            L.fill(circle(x + 10, cy, 9, 24), a(color, 255 * p))
            L.fill(circle(x + 10, cy, 3.2, 16), a(WHITE, 255 * p))
            L.outline(circle(x + 10, cy, 10.5, 24), a(BLUE if follow else LINE, 255 * p), 1.8 if follow else 1.0)
            self.hit((x - 3, cy - 17, x + 23, cy + 17), 'accent:hers')
            x += 31
        for label, value in ACCENT_PRESETS:
            color = parse_hex_color(value)
            selected = not (follow and hers) and value.lower() == self.settings['accent'].lower()
            L.fill(circle(x + 10, cy, 9, 24), a(color, 255 * p))
            L.outline(circle(x + 10, cy, 10.5, 24), a(BLUE if selected else LINE, 255 * p), 1.8 if selected else 1.0)
            self.hit((x - 3, cy - 17, x + 23, cy + 17), 'accent:preset:' + label)
            x += 31

        hex_box = (x1 - 110, cy - 13, x1, cy + 13)
        L.fill(rounded(*hex_box, 7), a(WHITE, 255 * p))
        L.outline(rounded(*hex_box, 7), a(BLUE if self.theme_hex.focus else LINE, 255 * p),
                  1.4 if self.theme_hex.focus else 1.0)
        L.fill(rounded(hex_box[0] + 5, cy - 7, hex_box[0] + 19, cy + 7, 7), a(BLUE, 255 * p))
        self.theme_hex.draw(L, hex_box[0] + 25, hex_box[1] + 3, hex_box[2] - 4, hex_box[3] - 3, p)
        self.hit(hex_box, 'accent:hex', 'text')

        hue, lightness, saturation = self._accent_hls()
        R = self.WHEEL_R
        wx, wy = x0 + R + 6, top - 88 - R
        tex = self._wheel_texture()
        d = 2 * R
        L.live(lambda: arcade.draw_texture_rect(tex, arcade.LBWH(wx - R, wy - R, d, d), alpha=int(255 * p)))
        L.outline(circle(wx, wy, R, 64), a(LINE, 255 * p), 1.0)
        mx, my = wx + saturation * R * math.cos(2 * math.pi * hue), wy + saturation * R * math.sin(2 * math.pi * hue)
        accent = tuple(parse_hex_color(self.settings['accent']))

        def marker(mx=mx, my=my, accent=accent):
            arcade.draw_circle_filled(mx, my, 8.5, (255, 255, 255, int(255 * p)))
            arcade.draw_circle_filled(mx, my, 6, accent + (int(255 * p),))
            arcade.draw_circle_outline(mx, my, 8.5, (*NAVY[:3], int(200 * p)), 1.2)
        L.live(marker)
        self.sliders['accent:wheel'] = (wx, wy, R)
        self.hit((wx - R - 4, wy - R - 4, wx + R + 4, wy + R + 4), 'accent:wheel')

        light_x0, light_x1 = wx + R + 40, x1 - 12
        light_y = wy
        L.text(self.tx('theme-light-label', 'Light', 9.5, MUTED, anchor_y='center'), light_x0, light_y + 20)
        steps = 32
        L.fill(rounded(light_x0, light_y - 4, light_x1, light_y + 4, 4), a(LINE, 255 * p))
        for i in range(steps):
            left = light_x0 + (light_x1 - light_x0) * i / steps
            right = light_x0 + (light_x1 - light_x0) * (i + 1) / steps + 0.5
            level = 0.28 + 0.44 * i / (steps - 1)
            light_color = tuple(round(channel * 255) for channel in colorsys.hls_to_rgb(hue, level, max(saturation, 0.3)))
            L.fill([(left, light_y - 3), (right, light_y - 3), (right, light_y + 3), (left, light_y + 3)], a(light_color, 255 * p))
        light_pos = light_x0 + (lightness - 0.28) / 0.44 * (light_x1 - light_x0)
        L.fill(circle(light_pos, light_y, 7, 24), a(WHITE, 255 * p))
        L.outline(circle(light_pos, light_y, 7, 24), a(NAVY, 255 * p), 1.3)
        self.sliders['accent:lightness'] = (light_x0, light_x1)
        self.hit((light_x0 - 8, light_y - 15, light_x1 + 8, light_y + 15), 'accent:lightness')
        L.fill(circle(light_x0 + 14, light_y - 36, 14, 28), a(accent, 255 * p))             # what the interface will look like
        L.outline(circle(light_x0 + 14, light_y - 36, 14, 28), a(LINE, 255 * p), 1.0)
        L.text(self.tx('theme-now', 'Current accent', 9.5, MUTED, anchor_y='center'), light_x0 + 36, light_y - 36)

    WHEEL_R = 52

    def _accent_hls(self):
        """(hue 0..1, lightness, saturation) of the accent; the wheel keeps its own hue/saturation while you drag, so a grey centre never loses the hue."""
        value = self.settings['accent']
        rgb = parse_hex_color(value) or (73, 132, 232)
        hue, lightness, saturation = colorsys.rgb_to_hls(*(channel / 255 for channel in rgb))
        held = getattr(self, '_wheel_hold', None)
        if held and held[0] == value:
            hue, saturation = held[1], held[2]
        return hue, lightness, saturation

    def _wheel_texture(self):
        tex = self.__dict__.get('_wheel_tex')
        if tex is None:
            import numpy as np
            from PIL import Image
            size = 320
            yy, xx = np.mgrid[0:size, 0:size].astype(np.float64)
            dx, dy = (xx + 0.5 - size / 2) / (size / 2), (size / 2 - yy - 0.5) / (size / 2)
            dist = np.hypot(dx, dy)
            hue = (np.arctan2(dy, dx) / (2 * np.pi)) % 1.0
            sat = np.clip(dist, 0, 1)
            lig = 0.56
            c = (1 - abs(2 * lig - 1)) * sat
            h6 = hue * 6.0
            xcol = c * (1 - abs(h6 % 2 - 1))
            zero = np.zeros_like(c)
            sector = h6.astype(int) % 6
            r = np.choose(sector, [c, xcol, zero, zero, xcol, c])
            g = np.choose(sector, [xcol, c, c, xcol, zero, zero])
            b = np.choose(sector, [zero, zero, xcol, c, c, xcol])
            m = lig - c / 2
            rgba = np.stack([r + m, g + m, b + m, np.clip((1.0 - dist) * (size / 2), 0, 1)], axis=-1)
            tex = self._wheel_tex = arcade.Texture(Image.fromarray((rgba * 255 + 0.5).astype(np.uint8), 'RGBA'))
        return tex

    def outfits(self):
        """The current character's outfits (variants of its family): [(id, name, thumbnail path or None)]."""
        if getattr(self, '_outfits_list', None) is None:
            from engine.pkgmgr import assets             # an outfit whose files are not downloaded yet cannot be drawn
            self._outfits_list = [(v.id, v.cfg.get('variant', v.cfg['name']), v.cfg.get('thumbnail'))
                                  for v in pack.variants() if v.id == pack.current().id or not assets.missing(v.id)]
        return self._outfits_list

    def _outfits(self, L, x0, x1, top, p):
        """The outfit picker: a quiet portrait card per outfit, with the current one selected."""
        L.text(self.tx(('rl', 'outfit'), 'Outfit', 12.5, NAVY, weight='normal', anchor_y='center'), x0, top - 18, p)
        L.text(self.tx(('rd', 'outfit'), 'Her look. Same %s, same voice: she changes in place.' % char_name(), 10, MUTED,
                       anchor_y='center'), x0, top - 36, p)
        w, h, lean, rad = self.CARD
        cur = pack.current().id
        gap, x = 18, x0
        cb = top - 52 - h                            # card bottom
        for cid, name, thumb in self.outfits():
            if x + w > x1:
                break
            hot = self.hover == 'outfit:' + cid
            sel = cid == cur
            lift = 1 if hot and not sel else 0
            l, b, r, t = x, cb + lift, x + w, cb + h + lift
            tex = self._card_tex(cid, thumb)
            if tex is None:
                L.fill(slanted(l, b, r, t, lean, rad), a(ICE, 255 * p))
                L.text(self.head(('oc', cid), name[:1].upper(), 30, BLUE, anchor_x='center', anchor_y='center'),
                       (l + r) / 2, (b + t) / 2, p)
            else:
                L.live(lambda tex=tex, l=l, b=b, r=r, t=t: arcade.draw_texture_rect(
                    tex, arcade.LBWH(l, b, r - l, t - b), alpha=int(255 * p)))
            L.outline(slanted(l, b, r, t, lean, rad), a(BLUE if sel else (BLUE if hot else LINE), 255 * p),
                      1.8 if sel else 1.0)
            if sel:                                   # a small check tag on the top corner
                bx, by = r - 18, t - 13
                L.fill(circle(bx, by, 9, 20), a(BLUE, 255 * p))
                L.line(bx - 4, by, bx - 1, by - 3.5, a(ACCENT_TEXT, 255 * p), 1.8)
                L.line(bx - 1, by - 3.5, bx + 4.5, by + 3.5, a(ACCENT_TEXT, 255 * p), 1.8)
            L.text(self.tx(('on', cid, sel), name, 10.5, BLUE if sel else NAVY, anchor_x='center',
                           anchor_y='center'), (l + r - lean) / 2, cb - 14, p)
            self.hit((l, cb - 24, r, t), 'outfit:' + cid)
            x += w + gap

    def _card_tex(self, cid, thumb):
        cache = self.__dict__.setdefault('_cards', {})
        if cid not in cache:
            w, h, lean, rad = self.CARD
            k = max(1, round(self.k))
            cache[cid] = card_texture(thumb, w * k, h * k, lean * k, rad * k) if thumb else None
        return cache[cid]

    def value(self, key):
        if key == 'fullscreen':
            return bool(self.win.fullscreen)
        return self.settings[key]

    def _toggle(self, L, key, x1, cy, p):
        on = self.value(key)
        r = (x1 - 44, cy - 12, x1, cy + 12)
        tint = (BLUE[0], BLUE[1], BLUE[2], 0.78) if on else (255, 255, 255, 0.22)
        L.glass(*self.jel('toggle:' + key, r, grow=0.05, squash=0.12), 12, tint=tint, alpha=p, edge=8.0, refract=4.0,
                frost=0.5, shadow=0.22, spread=7.0, drop=2.5, adapt=0.0)
        # springy 0..1 (overshoots a little, settles); the knob sits relative to the track, so a window resize
        # (fullscreen) moves it with the track instead of springing it across the screen and past the end
        t = self.anim('tk01:' + key, 1.0 if on else 0.0, k=330.0, c=17.0)
        kx = (x1 - 32) + 20 * max(-0.12, min(1.12, t))
        pr = self.jf.get('toggle:' + key, (0, 0, 0, 0))[2]
        kw = 10.5 + 1.5 * pr
        L.glass(kx - kw, cy - 10.5, kx + kw, cy + 10.5, 10.5, tint=(255, 255, 255, 0.55), alpha=p, edge=7.0,
                refract=7.0, frost=0.15, shadow=0.40, spread=5.0, drop=2.0, adapt=0.0, spec=0.9)
        self.hit((r[0] - 6, r[1] - 9, r[2] + 6, r[3] + 9), 'toggle:' + key)

    def _slider(self, L, key, x1, cy, p):
        v = self.settings[key]
        x0, x1 = x1 - 166, x1 - 10                     # the knob (radius 10) stays inside the row at 0% and 100%
        L.fill(rounded(x0, cy - 2, x1, cy + 2, 2), a(LINE, 255 * p))
        if v > 0:
            L.fill(rounded(x0, cy - 2, x0 + (x1 - x0) * v, cy + 2, 2), a(BLUE, 255 * p))
        kx = x0 + (x1 - x0) * v
        L.glass(kx - 10, cy - 10, kx + 10, cy + 10, 10, tint=(255, 255, 255, 0.5), alpha=p, edge=7.0, refract=7.0,
                frost=0.15, shadow=0.40, spread=5.0, drop=2.0, adapt=0.0, spec=0.9)
        shown = SLIDER_RANGE[key][2].format(slider_value(self.settings, key)) if key in SLIDER_RANGE else f'{round(v * 100)}%'
        L.text(self.tx(('sv', key), shown, 10, MUTED, anchor_x='right', anchor_y='center'),
               x0 - 20, cy, p)
        self.sliders[key] = (x0, x1)
        self.hit((x0 - 12, cy - 16, x1 + 12, cy + 16), 'slider:' + key)

    def _button(self, L, key, label, danger, x1, cy, p):
        col = RED if danger else BLUE
        t = self.head(('btn', key), label, 10.5, col, anchor_x='center', anchor_y='center')
        bw = max(t.w() + 30, 96)
        r = (x1 - bw, cy - 15, x1, cy + 15)
        L.glass(*self.jel('btn:' + key, r, grow=0.05, squash=0.12), 15,
                tint=(col[0], col[1], col[2], 0.26 if self.hover == 'btn:' + key else 0.15), alpha=p, edge=9.0,
                refract=5.0, frost=0.5, shadow=0.24, spread=8.0, drop=3.0, adapt=0.1)
        L.text(t, (r[0] + r[2]) / 2, cy + 0.5, p)
        self.hit(r, 'btn:' + key)

    def _about(self, L, x0, x1, y, yb, p):
        logo_size = 48
        L.live(lambda: arcade.draw_texture_rect(self.logo, arcade.LBWH(x0, y - 52, logo_size, logo_size)))
        L.text(self.head('ab1', 'Angel Engine', 20, NAVY), x0 + 60, y - 25, p)
        from engine.version import VERSION
        L.text(self.tx('ab3', 'A calm home for your character  ·  v' + VERSION, 10.5, MUTED),
               x0 + 60, y - 45, p)
        lines = [('Voice', 'Irodori-TTS, cloned from her in-game lines'),
                 ('Ears', 'kotoba-whisper speech recognition'),
                 ('Body', 'Spine 4.2 rig'),
                 ('Keys', 'Enter send  ·  Esc close  ·  B background  ·  scroll zoom  ·  right-drag pan')]
        yy = y - 76
        for k, v in lines:
            if yy < yb + 50:
                break
            L.text(self.tx(('abk', k), k.upper(), 8.5, BLUE), x0, yy, p)
            L.text(self.fit(('abv', k), v, 11, NAVY, x1 - x0 - 62), x0 + 62, yy, p)
            yy -= 26
        u = self.updater
        if u and yy > yb + 96:
            yy -= 6
            L.line(x0, yy + 10, x1, yy + 10, a(LINE, 255 * p))
            L.text(self.tx('abu', 'UPDATES', 8.5, BLUE), x0, yy - 8, p)
            msg = u.message or ('Not checked yet.' if u.state == 'idle' else '')
            if u.state == 'downloading':
                msg = 'Downloading the update... %d / %d files' % u.progress
            L.text(self.fit(('abum', u.state, msg), msg, 10.5, RED if u.state == 'error' else NAVY, x1 - x0 - 220), x0 + 62, yy - 8, p)
            label = {'available': 'Update now', 'downloading': 'Working...', 'checking': 'Checking...', 'ready': 'Restart to finish',
                     'manual': 'Open release page'}.get(u.state, 'Check for updates')
            self._button(L, 'update', label, False, x1, yy - 8, p)
            if u.state == 'available' and u.latest and u.latest.get('notes'):
                L.text(self.fit(('abun', u.latest['version']), u.latest['notes'].strip().splitlines()[0][:120], 9.5, MUTED, x1 - x0 - 62), x0 + 62, yy - 30, p)
        L.text(self.tx('abd', 'Characters and their original works belong to their respective owners.',
                       9, MUTED, width=x1 - x0), x0, yb + 34, p)

    # ---- input --------------------------------------------------------------------------------------------------

    def on_mouse_motion(self, x, y):
        x, y = x / self.scale, y / self.scale
        name, cur = self.target(x, y)
        self.hover = name
        if cur != self.cursor:
            self.cursor = cur
            w = self.win
            kind = {'hand': w.CURSOR_HAND, 'text': w.CURSOR_TEXT}.get(cur)
            w.set_mouse_cursor(w.get_system_mouse_cursor(kind) if kind else None)
        return name is not None

    def on_mouse_press(self, x, y, button):
        """True if the UI took the click (then it never reaches her)."""
        x, y = x / self.scale, y / self.scale
        self.pt = (x, y)
        name, _ = self.target(x, y)
        if button != arcade.MOUSE_BUTTON_LEFT:
            return name is not None
        if name == 'card' and self.on_her(x, y):
            return False                                     # her own line is on top of where you are touching her:
        self.pressed = name                                  # the touch goes through (it used to dismiss the card and lose the click)
        if name in self.jf:
            self.jf[name][3] += 7.0               # a kick, so even a quick tap visibly squishes
        if not self.chat_enabled or name not in ('field', 'bar', 'send', 'mic'):
            self.field.focus = False
        if name not in ('search', 'search:clear'):
            self.search.focus = False
        if name != 'accent:hex':
            self.theme_hex.focus = False
        if name != 'lib:field':
            self.lib_search.focus = False
        self.dock_unfocus(name)
        if (name or '').startswith('model:field:'):
            selected = name.rsplit(':', 1)[1]
            for key, field in (('repo', self.model_repo), ('api_base', self.model_api_base),
                               ('api_name', self.model_api_name), ('api_key', self.model_secret),
                               ('hf_token', self.model_secret)):
                if key != selected:
                    field.focus = False
        else:
            self.model_repo.focus = self.model_api_base.focus = self.model_api_name.focus = False
            self.model_secret.focus = False
        if name is None:
            if self.drawer_open or self.modal_open:
                self.drawer_open = self.modal_open = False
                return True
            return False
        self.click(name, x)
        return True

    def on_her(self, x, y):
        """Is (x, y) on one of her touch areas (head, chest, or one of the user's own)? Touch always wins over the card."""
        model = getattr(self.win, 'model', None)
        if model is None:
            return False
        try:
            spot = self.win.to_skeleton(x, y)
            return model.touch_region(*spot) is not None or model.region_at(*spot) is not None
        except (AttributeError, ValueError):
            return False

    def click(self, name, x):
        if self.dock_click(name):
            return
        if name == 'menu':
            self.drawer_open = not self.drawer_open
        elif name == 'gear':
            self.modal_open = not self.modal_open
        elif name == 'full':
            self.on_setting('fullscreen', not self.win.fullscreen)
        elif name in ('dim', 'close'):
            self.modal_open = False
        elif name.startswith('nav:'):
            self.section = name[4:]
        elif name == 'accent:hers':
            self.settings['accent_follow'] = True
            self.follow_accent(force=True)
            self.toast('The colours now follow her.')
        elif name.startswith('accent:preset:'):
            label = name.split(':', 2)[2]
            value = next(value for title, value in ACCENT_PRESETS if title == label)
            self.set('accent', value)
        elif name == 'accent:hex':
            self.theme_hex.focus, self.theme_hex.t0 = True, time.perf_counter()
        elif name in ('accent:wheel', 'accent:lightness'):
            self.drag = name
            self._slide(x)
        elif name.startswith('toggle:'):
            key = name[7:]
            if key == 'fullscreen':
                self.on_setting('fullscreen', not self.win.fullscreen)
            else:
                self.set(key, not self.settings[key])
        elif name.startswith('slider:'):
            self.drag = name[7:]
            self._slide(x)
        elif name.startswith('outfit:'):
            cid = name[7:]
            if cid != pack.current().id:
                self.set('character', cid)
                self.toast(dict((i, n) for i, n, _ in self.outfits()).get(cid, cid) + '.')
        elif name == 'btn:reset':
            self.on_setting('reset', True)
            self.toast('View reset.')
        elif name == 'btn:bg_image':
            pick.pick_file('image', 'Choose a background picture',
                           lambda path: path and (self.set('bg_image', path), self.toast('Background set.')))
        elif name == 'btn:bg_reset':
            self.set('bg_image', '')
            self.toast('Back to her room.')
        elif name == 'btn:music_file':
            pick.pick_file('audio', 'Choose a song',
                           lambda path: path and (self.set('music_file', path), self.toast('Music set.')))
        elif name == 'btn:music_reset':
            self.settings['menu_track'] = ''
            self.set('music_file', '')
        elif name == 'btn:menu_music':
            self._menu_music_next()
            self.toast('Her own music.')
        elif name == 'btn:update':
            u = self.updater
            if u:
                if u.state == 'available':
                    u.apply_async()
                elif u.state == 'manual' and u.latest and u.latest.get('page', '').startswith('https://'):
                    import webbrowser
                    webbrowser.open(u.latest['page'])
                elif u.state == 'ready':
                    self.toast('Close and reopen Angel Engine to use the update.')
                elif u.state not in ('checking', 'downloading'):
                    if not u.check_async():
                        pass
        elif name == 'btn:voice_install':
            self._voice_install()
        elif name == 'btn:voice_quality':
            self._voice_quality()
        elif name == 'btn:brain_quality':
            self._brain_quality()
        elif name == 'btn:eco':
            self.set('eco', eco.next_mode(self.settings))
            self.toast('Eco mode: ' + eco.describe(self.settings))
        elif name == 'btn:studio':
            self.modal_open = False
            self.win.enter_studio()                  # the editor takes over this window; its 'Back to chat' pill returns
        elif name == 'bar_off':
            self.drawer_open, self.modal_open, self.section = False, True, 'Model'
        elif name == 'btn:subtitles':
            modes = ('English', 'Japanese', 'Both', 'Off')
            current = self.settings.get('subtitles', 'English')
            mode = modes[(modes.index(current) + 1) % len(modes)]
            self.set('subtitles', mode)
            self.toast('Subtitles: ' + mode)
        elif name == 'btn:files_move':
            self._files_click()
        elif name in ('btn:uninstall_keep', 'btn:uninstall_all'):
            self._uninstall(name[4:])
        elif name == 'btn:clear':
            if time.perf_counter() < self.confirm_until:
                self.convs, self.cur, self.confirm_until = [], None, 0.0
                self._save('conversations.json', [])
                self.toast('All chats deleted.')
            else:
                self.confirm_until = time.perf_counter() + 3.0
        elif name == 'model:provider:local':
            self.win.llm.update_config(provider='local')
        elif name == 'model:provider:api':
            self.win.llm.update_config(provider='api')
        elif name.startswith('model:api-provider:'):
            from engine.llm.service import API_PRESETS
            provider = name.split(':', 2)[2]
            base, model, secret = API_PRESETS[provider]
            self.model_api_base.set(base)
            self.model_api_name.set(model)
            self.win.llm.update_config(provider='api', api_provider=provider, base_url=base,
                                       api_model=model, secret_name=secret)
        elif name.startswith('lib:'):
            self._lib_click(name[4:])
        elif name.startswith('model:field:'):
            key = name.rsplit(':', 1)[1]
            field = {'repo': self.model_repo, 'api_base': self.model_api_base,
                     'api_name': self.model_api_name, 'api_key': self.model_secret,
                     'hf_token': self.model_secret}.get(key)
            if field is not None:
                field.focus, field.all, field.t0 = True, False, time.perf_counter()
                if key in ('api_key', 'hf_token'):
                    self.model_key_draft = ''
        elif name == 'model:browse':
            if not self.win.llm.browse_async(self.model_repo.text):
                self.toast('Model service is busy.')
        elif name.startswith('model:found:'):
            repo_id = name[len('model:found:'):]
            self.model_repo.set(repo_id)
            self.model_selected_file = ''
            self.model_browse_result = None
        elif name.startswith('model:file:'):
            self.model_selected_file = name[len('model:file:'):]
        elif name.startswith('model:catalog:'):
            from engine.llm.catalog import models
            entry_id = name[len('model:catalog:'):]
            entry = next((item for item in models() if item['id'] == entry_id), None)
            if entry:
                self.model_catalog_selection = entry_id
                self.model_repo.set(entry['repo_id'])
                self.model_selected_file = next((f for f in entry['files'] if f.endswith('.gguf')), '')
                self.win.llm.update_config(provider='local', backend=entry['backend'],
                                           repo_id=entry['repo_id'], local_path='',
                                           gguf_file=self.model_selected_file)
        elif name == 'model:custom-installed':
            self.model_catalog_selection = ''
            self.model_repo.set(self.win.llm.config.get('repo_id', ''))
            self.model_selected_file = self.win.llm.config.get('gguf_file', '')
        elif name == 'model:download':
            self._model_download()
        elif name == 'model:cancel-download':
            self.win.llm.cancel_download()
        elif name == 'model:load':
            self._model_load()
        elif name == 'model:test':
            self._model_test()
        elif name in ('field', 'bar'):
            if self.chat_enabled:
                self.field.focus, self.field.all, self.field.t0 = True, False, time.perf_counter()
        elif name == 'send':
            if self.chat_enabled:
                self.send()
        elif name == 'mic':
            if self.chat_enabled:
                self.toggle_mic()
        elif name == 'card':
            self.card_until = 0.0
        elif name == 'new':
            self.new_chat()
            self.view_ = 'thread'
            self.field.focus = self.chat_enabled
        elif name == 'search':
            self.search.focus, self.search.t0 = True, time.perf_counter()
        elif name == 'search:clear':
            self.search.set('')
        elif name.startswith('conv:'):
            cid = name[5:]
            self.cur = next((c for c in self.convs if c['id'] == cid), self.cur)
            self.view_, self.thread_scroll = 'thread', 0.0
        elif name == 'back':
            self.view_ = 'list'
        elif name.startswith('cvres:'):
            self.resume_chat(name[6:])
        elif name.startswith('cvexp:'):
            self.export_chat(name[6:])
        elif name.startswith('cvdel:'):
            self.delete_chat(name[6:])

    def _slide(self, x):
        if self.drag in ('accent:wheel', 'accent:lightness'):
            hue, lightness, saturation = self._accent_hls()
            if self.drag == 'accent:wheel':
                wx, wy, R = self.sliders.get('accent:wheel', (0, 0, 1))
                px, py = self.pt
                hue = (math.atan2(py - wy, px - wx) / (2 * math.pi)) % 1.0
                saturation = min(max(math.hypot(px - wx, py - wy) / R, 0.0), 1.0)
            else:
                x0, x1 = self.sliders.get(self.drag, (0, 1))
                lightness = 0.28 + min(max((x - x0) / max(x1 - x0, 1), 0.0), 1.0) * 0.44
            rgb = tuple(round(channel * 255) for channel in colorsys.hls_to_rgb(hue, lightness, saturation))
            self._wheel_hold = ('#%02X%02X%02X' % rgb, hue, saturation)
            self.set_accent(rgb)
            return
        x0, x1 = self.sliders.get(self.drag, (0, 1))
        self.set(self.drag, round(min(max((x - x0) / max(x1 - x0, 1), 0.0), 1.0), 2))

    def _model_download(self):
        from engine.llm.catalog import models
        manager = self.win.llm
        entry = next((item for item in models() if item['id'] == self.model_catalog_selection), None)
        repo_id = entry['repo_id'] if entry else self.model_repo.text.strip()
        if not repo_id:
            self.toast('Enter a Hugging Face repo ID.')
            return
        if entry:
            patterns = list(entry['files'])
            if entry['backend'] != 'llamacpp':
                patterns += ['config.json', 'tokenizer.json', 'tokenizer_config.json',
                             'special_tokens_map.json', 'added_tokens.json', 'merges.txt', 'vocab.json']
        elif self.model_selected_file:
            patterns = [self.model_selected_file]
            if self.model_selected_file.endswith(('.safetensors', '.safetensors.index.json')):
                patterns += ['config.json', 'tokenizer.json', 'tokenizer_config.json',
                             'special_tokens_map.json', 'added_tokens.json', 'merges.txt', 'vocab.json',
                             '*.safetensors', '*.safetensors.index.json']
        else:
            self.toast('Browse the repo and choose a model file first.')
            return
        if self.model_key_draft:
            manager.update_api_key('hf_token', self.model_key_draft)
            self.model_key_draft = ''
        token = manager.secrets.get('hf_token')
        manager.update_config(provider='local', backend=entry['backend'] if entry else (
            'llamacpp' if self.model_selected_file.endswith('.gguf') else 'transformers'),
            repo_id=repo_id, local_path='')
        if self.model_selected_file.endswith('.gguf'):
            manager.update_config(gguf_file=self.model_selected_file)
        if not manager.start_download(repo_id, token, patterns):
            self.toast('A download is already running.')
        else:
            self._fetch_translator()

    _translator_fetching = False

    def _fetch_translator(self):
        """Downloading a brain also fetches the subtitle translator (the small model that writes the English under her Japanese) when it is
        missing: without it a fresh install would talk but never show subtitles. Once, in the background; a failure is a toast, never a crash."""
        from engine.llm import translator
        if translator.installed() or AssistantUI._translator_fetching:
            return
        AssistantUI._translator_fetching = True

        def work():
            try:
                translator.ensure()
                self.toast('Subtitle translator ready.')
                translator.warm()
            except Exception as exc:
                self.toast('Could not fetch the subtitle translator (%s). Subtitles stay off until it downloads.' % str(exc)[:60])
            finally:
                AssistantUI._translator_fetching = False
        threading.Thread(target=work, name='translator-download', daemon=True).start()

    def _model_load(self):
        from engine.llm.catalog import fit as model_fits, models
        manager = self.win.llm
        entry = next((item for item in models() if item['id'] == self.model_catalog_selection), None)
        if entry:
            if not model_fits(entry, manager.hardware['model_budget_gb']):
                self.toast('This model exceeds the safe RAM budget.')
                return
            if entry.get('supported_by_upstream') is False:
                self.toast('This Bonsai quant needs the PrismML runtime; generic backends cannot load it.')
                return
            backend_keys = {'mlx': ('mlx',), 'lowbit': ('lowbit',),
                            'llamacpp': ('llamacpp_python', 'llamacpp_server'),
                            'transformers': ('transformers',)}
            if not any(manager.hardware['backends'].get(key) for key in backend_keys[entry['backend']]):
                reason = ('Add llama-server to Game/runtime/llama.cpp/' if entry['backend'] == 'llamacpp'
                          else f"Install the {entry['backend']} runtime in this Python environment.")
                self.toast(reason)
                return
            if not _model_installed(entry):
                self.toast('Download this model before loading it.')
                return
            manager.update_config(provider='local', backend=entry['backend'], repo_id=entry['repo_id'],
                                  local_path='', gguf_file=next((f for f in entry['files'] if f.endswith('.gguf')), ''))
        elif (manager.config.get('provider') == 'local' and manager.config.get('local_path')
              and os.path.isdir(manager.config['local_path'])):
            manager.load_async()
            self.toast('Loading model in the background.')
            return
        else:
            repo_id = self.model_repo.text.strip()
            if not repo_id or not self.model_selected_file:
                self.toast('Browse a repo and choose a model file first.')
                return
            manager.update_config(provider='local',
                                  backend='llamacpp' if self.model_selected_file.endswith('.gguf') else 'transformers',
                                  repo_id=repo_id, local_path='')
            if self.model_selected_file.endswith('.gguf'):
                manager.update_config(gguf_file=self.model_selected_file)
        manager.load_async()
        self.toast('Loading model in the background.')

    def _model_test(self):
        manager = self.win.llm
        if self.model_key_draft:
            secret_name = manager.config.get('secret_name') or manager.config.get('api_provider', 'openai')
            manager.update_api_key(secret_name, self.model_key_draft)
            self.model_key_draft = ''
        manager.update_config(provider='api', base_url=self.model_api_base.text.strip(),
                              api_model=self.model_api_name.text.strip())
        if not manager.test_async():
            self.toast('Model service is busy.')

    def on_mouse_drag(self, x, y):
        x, y = x / self.scale, y / self.scale
        if self.drag:
            self.pt = (x, y)
            self._slide(x)
            return True
        return False

    def on_mouse_release(self, x, y):
        x, y = x / self.scale, y / self.scale
        was = self.drag is not None
        self.drag = None
        self.pressed = None
        return was

    def on_mouse_scroll(self, x, y, sy):
        x, y = x / self.scale, y / self.scale
        name, _ = self.target(x, y)
        if name is None:
            return False
        dock = self.open_dock() if self.dock_open else None
        if dock is not None and self.dock_s > 0.5 and inside(x, y, getattr(dock, 'area', (0, 0, 0, 0))):
            dock.scroll(sy)
        elif self.drawer_p > 0.5 and inside(x, y, self.r_scroll):
            key = self.scroll_key
            most = max(self.content_h[key] - (self.r_scroll[3] - self.r_scroll[1]), 0.0)
            self._scroll_by('list_scroll' if key == 'list' else 'thread_scroll', (-sy if key == 'list' else sy) * 28, most)
        elif self.modal_p > 0.5 and self.section == 'Library' and inside(x, y, self.lib_rect):
            most = max(self.content_h.get('lib', 0.0) - (self.lib_rect[3] - self.lib_rect[1]), 0.0)
            self._scroll_by('lib_scroll', -sy * 28, most)
        elif self.modal_p > 0.5 and self.section == 'Model' and inside(x, y, self.model_list_rect):
            most = max(self.content_h.get('model', 0.0) -
                       (self.model_list_rect[3] - self.model_list_rect[1]), 0.0)
            self._scroll_by('model_scroll', -sy * 28, most)
        return True

    def _scroll_by(self, attr, delta, most):
        """A wheel or trackpad step moves the list's target; update() eases the list there (no jumps)."""
        base = self.scroll_goal[attr][0] if attr in self.scroll_goal else getattr(self, attr)
        goal = max(0.0, min(base + delta, most))
        self.scroll_goal[attr] = (goal, getattr(self, attr))

    def _ease_scrolls(self, dt):
        """~110 ms to arrive, never overshoots; a scroll set by something else (a new message, a new list) cancels the glide."""
        f = 1.0 - math.exp(-min(dt, 0.1) * 20.0)
        for attr in list(self.scroll_goal):
            goal, last = self.scroll_goal[attr]
            cur = getattr(self, attr)
            if cur != last:
                del self.scroll_goal[attr]                       # set from elsewhere
                continue
            cur = goal if abs(goal - cur) < 0.25 else cur + (goal - cur) * f
            setattr(self, attr, cur)
            if cur == goal:
                del self.scroll_goal[attr]
            else:
                self.scroll_goal[attr] = (goal, cur)

    def focused(self):
        if self.modal_open and self.section == 'Appearance' and self.theme_hex.focus:
            return self.theme_hex
        if self.modal_open and self.section == 'Library' and self.lib_search.focus:
            return self.lib_search
        if self.modal_open and self.section == 'Model':
            for field in (self.model_repo, self.model_api_base, self.model_api_name, self.model_secret):
                if field.focus:
                    return field
        dock = self.dock_field()
        if dock is not None and not self.modal_open:
            return dock
        return (self.field if self.chat_enabled and self.field.focus else
                self.search if self.search.focus else None)

    def on_key_press(self, key, modifiers):
        """True if the UI used the key (the window's shortcuts must not fire while typing or in settings)."""
        K = arcade.key
        if self.modal_open:
            f = self.focused()
            if f in (self.model_repo, self.model_api_base, self.model_api_name, self.lib_search):
                if key in (K.ENTER, K.RETURN, K.NUM_ENTER):
                    f.focus = False
                    return True
                if key == K.A and modifiers & K.MOD_ACCEL:
                    f.all = True
                    return True
            if self.theme_hex.focus and key in (K.ENTER, K.RETURN, K.NUM_ENTER):
                color = parse_hex_color(self.theme_hex.text)
                if color is not None:
                    self.set('accent', '#%02X%02X%02X' % color)
                self.theme_hex.focus = False
                return True
            if self.theme_hex.focus and key == K.A and modifiers & K.MOD_ACCEL:
                self.theme_hex.all = True
                return True
            if key == K.ESCAPE:
                self.modal_open = False
                self.theme_hex.focus = False
            return True
        f = self.focused()
        if f is not None:
            if key in (K.ENTER, K.RETURN, K.NUM_ENTER):
                if f is self.field:
                    self.send()
                elif f is self.dock_field():
                    self.open_dock().enter()
            elif key == K.ESCAPE:
                f.focus = False
            elif key == K.A and modifiers & K.MOD_ACCEL:
                f.all = True
            return True
        if key == K.ESCAPE and self.drawer_open:
            self.drawer_open = False
            return True
        if key == K.ESCAPE and self.dock_open:
            self.dock_open = None
            return True
        if key in (K.ENTER, K.RETURN, K.NUM_ENTER):
            if self.chat_enabled:
                self.field.focus, self.field.t0 = True, time.perf_counter()
            return True
        return False

    def on_text(self, text):
        f = self.focused()
        if f is self.model_secret:
            self.model_key_draft += text.replace('\r', '').replace('\n', '')
            self.model_secret.t0 = time.perf_counter()
            return True
        if f is None or self.modal_open and f not in (
                self.theme_hex, self.model_repo, self.model_api_base, self.model_api_name, self.lib_search):
            if not (self.modal_open and self.theme_hex.focus and self.section == 'Appearance'):
                return False
            f = self.theme_hex
        f.insert(text)
        if f is self.search:
            self.list_scroll = 0.0
        elif f is self.theme_hex:
            color = parse_hex_color(f.text)
            if color is not None:
                self.set('accent', '#%02X%02X%02X' % color)
        return True

    def on_text_motion(self, motion):
        f = self.focused()
        if f is self.model_secret:
            K = pyglet.window.key
            if motion in (K.MOTION_BACKSPACE, K.MOTION_DELETE):
                self.model_key_draft = self.model_key_draft[:-1]
            elif motion == K.MOTION_PASTE:
                self.model_key_draft += self.win.get_clipboard_text() or ''
            return True
        if f is None or self.modal_open and f not in (
                self.theme_hex, self.model_repo, self.model_api_base, self.model_api_name, self.lib_search):
            return False
        f.motion(motion)
        return True

    def send(self):
        if not self.chat_enabled:
            return
        text = self.field.text.strip()
        if not text or self.mic.recording:
            return
        self.field.set('')
        self.on_send(text)

    def toggle_mic(self):
        if not self.chat_enabled:
            return
        if not self.mic.available:
            self.toast('No microphone found.')
            return
        if self.mic.recording:
            audio = self.mic.stop()
            if audio is not None and len(audio) > 0.4 * Mic.SR:
                self.transcribing = True
                self.on_mic(audio)
            else:
                self.toast('That was too short. Hold on a little longer.')
        elif not self.transcribing:
            if not self.mic.start():
                self.toast('The microphone could not be opened.')

    def got_transcript(self, text):
        """The recognizer's text (main thread): it goes into the box to edit or send."""
        if not self.chat_enabled:
            return
        self.transcribing = False
        if text:
            cur = self.field.text.strip()
            self.field.set((cur + ' ' + text).strip() if cur else text)
            self.field.focus = True
        else:
            self.toast("Couldn't catch that. Try again?")

    def close(self):
        if self.mic.recording:
            self.mic.stop()
        self.save_chats()
