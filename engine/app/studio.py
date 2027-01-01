"""The Studio: the editor (inside the app window via Settings > Open Studio, or alone with python run.py --studio) for editing what the character
does, while she keeps playing in it.

    Visual      drag the head-pat area, the chest's click circles and your own touch areas over her; click her to test
    Reactions   what she says when each area is touched (the lines.json lines, per place and tier) + your areas' lines
    Animations  play any animation of the rig, chain them into named clips that an area can play
    Tuning      every number of character.json (timing, touch, eyes, chest physics, ...) as a slider
    JSON        edit the text directly: your tweaks (data/overrides/<id>.json) or the whole character.json

Everything is saved as the user's overrides (engine/app/studio_data.py) and the main window picks it up live.
"""
import json
import math
import os
import subprocess
import sys
import time

import arcade
import numpy as np
import pyglet
from pyglet.math import Mat4, Vec3

from engine import pack, paths, safe_io
from engine.app import fonts
from engine.app.gel import Gel
from engine.app.sdf import Boxes
from engine.app import studio_data as sd
from engine.app import ui as U
from engine.behavior import controller
from engine.rig import jiggle

# Blender's dark theme: grey panels, blue = UI highlight, orange = selection, steel blue = bones
TEXT = (226, 226, 226)
INK = TEXT
MUTED = (152, 152, 152)
LINE = (22, 22, 22)                                  # panel seams
SURFACE = (48, 48, 48)                               # the properties editor
PANEL_HEAD = (63, 63, 63)
BAR = (27, 27, 27)                                   # behind the tabs
TAB_OFF = (40, 40, 40)
FIELD = (84, 84, 84)                                 # buttons / number fields
FIELD_HOT = (106, 106, 106)
FIELD_IN = (27, 27, 27)                              # text inputs
ROW = (42, 42, 42)                                   # outliner rows
ROW_HOT = (68, 68, 68)
ROW_SEL = (52, 84, 136)
BLUE = (71, 114, 179)
BLUE_HOT = (86, 134, 206)
ORANGE = (255, 160, 40)
RED = (232, 100, 90)
BONE = (118, 150, 200)
FONT_UI = fonts.stack('Avenir Next', 'Segoe UI', 'Helvetica Neue', 'Arial')
FONT_TEXT = fonts.stack('Hiragino Sans', 'Yu Gothic UI', 'Meiryo UI', 'Noto Sans CJK JP', 'Segoe UI', 'Arial')
FONT_MONO = ('Menlo', 'Consolas', 'DejaVu Sans Mono', 'Courier New')

TABS = (('Visual', 'Areas'), ('Reactions', 'Lines'), ('Animations', 'Clips'), ('Pose', 'Keyframes'), ('States', 'Behavior'),
        ('Mind', 'Persona'),
        ('Voice', 'Datasets'), ('Tuning', 'Numbers'), ('App', 'Interface'), ('JSON', 'Text'))
TAB_H = 58
PANEL_W = 470


def a(c, alpha=255):
    return (c[0], c[1], c[2], int(max(0, min(255, alpha))))


def inside(x, y, r):
    return r[0] <= x <= r[2] and r[1] <= y <= r[3]


def accent():
    return BLUE


def _in_poly(x, y, poly):
    inside_ = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi + 1e-12) + xi:
            inside_ = not inside_
        j = i
    return inside_


def clipboard_get():
    try:
        if sys.platform == 'darwin':
            return subprocess.run(['pbpaste'], capture_output=True, timeout=2).stdout.decode('utf-8', 'replace')
        import tkinter
        root = tkinter.Tk()
        root.withdraw()
        try:
            return root.clipboard_get()
        finally:
            root.destroy()
    except Exception:
        return ''


def clipboard_set(text):
    try:
        if sys.platform == 'darwin':
            subprocess.run(['pbcopy'], input=text.encode('utf-8'), timeout=2)
        else:
            import tkinter
            root = tkinter.Tk()
            root.withdraw()
            root.clipboard_clear()
            root.clipboard_append(text)
            root.update()
            root.destroy()
    except Exception:
        pass


def icon_play(cx, cy, color, r=5):
    arcade.draw_triangle_filled(cx - r * 0.6, cy + r, cx - r * 0.6, cy - r, cx + r, cy, color)


def icon_plus(cx, cy, color, r=5, w=2):
    arcade.draw_line(cx - r, cy, cx + r, cy, color, w)
    arcade.draw_line(cx, cy - r, cx, cy + r, color, w)


def icon_x(cx, cy, color, r=4, w=2):
    arcade.draw_line(cx - r, cy - r, cx + r, cy + r, color, w)
    arcade.draw_line(cx - r, cy + r, cx + r, cy - r, color, w)


def icon_check(cx, cy, color, w=2.2):
    arcade.draw_line(cx - 4.5, cy, cx - 1.5, cy - 3.5, color, w)
    arcade.draw_line(cx - 1.5, cy - 3.5, cx + 5, cy + 4, color, w)


def icon_arrow(cx, cy, color, d, r=4):
    """A small triangle pointing left (d=-1) or right (d=1)."""
    arcade.draw_triangle_filled(cx + d * r * 0.8, cy, cx - d * r * 0.5, cy + r, cx - d * r * 0.5, cy - r, color)


def tab_icon(name, cx, cy, color):
    """A 14 px glyph for each tab, drawn from shapes so it never depends on the font."""
    if name == 'Visual':                                  # a target
        arcade.draw_circle_outline(cx, cy, 6, color, 1.6, 20)
        arcade.draw_circle_filled(cx, cy, 1.8, color, 10)
        for dx, dy in ((-9, 0), (9, 0), (0, -9), (0, 9)):
            arcade.draw_line(cx + dx * 0.55, cy + dy * 0.55, cx + dx, cy + dy, color, 1.4)
    elif name == 'Reactions':                             # a speech bubble
        arcade.draw_lrbt_rectangle_outline(cx - 7, cx + 7, cy - 3, cy + 6, color, 1.6)
        arcade.draw_triangle_filled(cx - 4, cy - 3, cx - 1, cy - 3, cx - 5, cy - 8, color)
    elif name == 'Animations':                            # a play button in a ring
        arcade.draw_circle_outline(cx, cy, 7, color, 1.6, 20)
        icon_play(cx + 0.8, cy, color, 3.4)
    elif name == 'States':                                # two states and the arrow between them
        arcade.draw_circle_outline(cx - 6, cy + 3, 3.6, color, 1.6, 14)
        arcade.draw_circle_outline(cx + 6, cy - 3, 3.6, color, 1.6, 14)
        arcade.draw_line(cx - 3, cy + 1, cx + 3, cy - 1, color, 1.4)
        arcade.draw_triangle_filled(cx + 3.6, cy - 1.2, cx + 0.8, cy + 0.4, cx + 1.6, cy - 2.8, color)
    elif name == 'Pose':                                  # a bone: joint, joint
        arcade.draw_line(cx - 6, cy - 6, cx + 1, cy + 1, color, 1.8)
        arcade.draw_line(cx + 1, cy + 1, cx + 6, cy + 6, color, 1.8)
        arcade.draw_circle_filled(cx - 6, cy - 6, 2.6, color, 10)
        arcade.draw_circle_outline(cx + 6, cy + 6, 2.8, color, 1.5, 12)
    elif name == 'Mind':                                  # a thought bubble
        arcade.draw_circle_outline(cx, cy + 2, 6, color, 1.6, 20)
        arcade.draw_circle_filled(cx - 5, cy - 6, 1.8, color, 8)
        arcade.draw_circle_filled(cx - 8, cy - 8.5, 1.1, color, 8)
    elif name == 'Voice':                                 # a sound wave
        for i, hgt in enumerate((2.5, 5, 7.5, 5, 2.5)):
            arcade.draw_line(cx - 8 + i * 4, cy - hgt, cx - 8 + i * 4, cy + hgt, color, 1.8)
    elif name == 'App':                                   # a window
        arcade.draw_lrbt_rectangle_outline(cx - 7, cx + 7, cy - 6, cy + 6, color, 1.6)
        arcade.draw_line(cx - 7, cy + 2, cx + 7, cy + 2, color, 1.4)
    elif name == 'Faces':                                 # a face: two eyes and a smile
        arcade.draw_circle_outline(cx, cy, 7.5, color, 1.6, 22)
        arcade.draw_circle_filled(cx - 2.8, cy + 2, 1.3, color, 8)
        arcade.draw_circle_filled(cx + 2.8, cy + 2, 1.3, color, 8)
        arcade.draw_arc_outline(cx, cy - 1, 7, 5, color, 200, 340, 1.5)
    elif name == 'Presence':                              # an eye that follows
        arcade.draw_ellipse_outline(cx, cy, 16, 10, color, 1.6)
        arcade.draw_circle_filled(cx + 1.5, cy, 2.8, color, 10)
    elif name == 'Gaze':                                  # a look direction: dot and arrow
        arcade.draw_circle_filled(cx - 5, cy, 2.6, color, 10)
        arcade.draw_line(cx - 2, cy, cx + 6, cy, color, 1.6)
        arcade.draw_triangle_filled(cx + 8, cy, cx + 3.5, cy + 3.5, cx + 3.5, cy - 3.5, color)
    elif name == 'Tuning':                                # three sliders
        for i, (y, kx) in enumerate(((cy + 5, -3), (cy, 3), (cy - 5, -1))):
            arcade.draw_line(cx - 7, y, cx + 7, y, color, 1.3)
            arcade.draw_circle_filled(cx + kx, y, 2.4, color, 10)
    else:                                                 # JSON: braces
        for sgn in (-1, 1):
            x = cx + sgn * 6
            arcade.draw_line(x, cy + 6, x - sgn * 3, cy + 5, color, 1.6)
            arcade.draw_line(x - sgn * 3, cy + 5, x - sgn * 3, cy + 1, color, 1.6)
            arcade.draw_line(x - sgn * 3, cy + 1, x - sgn * 5, cy, color, 1.6)
            arcade.draw_line(x - sgn * 5, cy, x - sgn * 3, cy - 1, color, 1.6)
            arcade.draw_line(x - sgn * 3, cy - 1, x - sgn * 3, cy - 5, color, 1.6)
            arcade.draw_line(x - sgn * 3, cy - 5, x, cy - 6, color, 1.6)


class Buf:
    """A text buffer with a cursor: one line (a field) or many (the JSON editor)."""

    def __init__(self, text='', multiline=False):
        self.multi = multiline
        self.focus = False
        self.sel_all = False
        self.set(text)

    def set(self, text):
        self.lines = (text.split('\n') if self.multi else [text.replace('\n', ' ')]) or ['']
        self.row = self.col = 0
        self.sel_all = False
        self.top = 0

    @property
    def text(self):
        return '\n'.join(self.lines)

    def insert(self, s):
        if self.sel_all:
            self.lines, self.row, self.col, self.sel_all = [''], 0, 0, False
        s = s.replace('\r\n', '\n').replace('\r', '\n').replace('\t', '  ')
        if not self.multi:
            s = s.replace('\n', ' ')
        for ch in s:
            if ch == '\n':
                line = self.lines[self.row]
                indent = len(line) - len(line.lstrip(' '))
                self.lines[self.row:self.row + 1] = [line[:self.col], ' ' * indent + line[self.col:]]
                self.row, self.col = self.row + 1, indent
            elif ch >= ' ':
                line = self.lines[self.row]
                self.lines[self.row] = line[:self.col] + ch + line[self.col:]
                self.col += 1

    def motion(self, m):
        K = pyglet.window.key
        if self.sel_all and m in (K.MOTION_BACKSPACE, K.MOTION_DELETE):
            self.lines, self.row, self.col, self.sel_all = [''], 0, 0, False
            return
        self.sel_all = False
        line = self.lines[self.row]
        if m == K.MOTION_LEFT:
            if self.col > 0:
                self.col -= 1
            elif self.row > 0:
                self.row -= 1
                self.col = len(self.lines[self.row])
        elif m == K.MOTION_RIGHT:
            if self.col < len(line):
                self.col += 1
            elif self.row < len(self.lines) - 1:
                self.row, self.col = self.row + 1, 0
        elif m == K.MOTION_UP and self.row > 0:
            self.row -= 1
            self.col = min(self.col, len(self.lines[self.row]))
        elif m == K.MOTION_DOWN and self.row < len(self.lines) - 1:
            self.row += 1
            self.col = min(self.col, len(self.lines[self.row]))
        elif m in (K.MOTION_BEGINNING_OF_LINE, K.MOTION_BEGINNING_OF_FILE):
            self.col = 0
            if m == K.MOTION_BEGINNING_OF_FILE:
                self.row = 0
        elif m in (K.MOTION_END_OF_LINE, K.MOTION_END_OF_FILE):
            if m == K.MOTION_END_OF_FILE:
                self.row = len(self.lines) - 1
            self.col = len(self.lines[self.row])
        elif m == K.MOTION_PREVIOUS_PAGE:
            self.row = max(0, self.row - 20)
            self.col = min(self.col, len(self.lines[self.row]))
        elif m == K.MOTION_NEXT_PAGE:
            self.row = min(len(self.lines) - 1, self.row + 20)
            self.col = min(self.col, len(self.lines[self.row]))
        elif m == K.MOTION_BACKSPACE:
            if self.col > 0:
                self.lines[self.row] = line[:self.col - 1] + line[self.col:]
                self.col -= 1
            elif self.row > 0:
                prev = self.lines[self.row - 1]
                self.lines[self.row - 1:self.row + 1] = [prev + line]
                self.row, self.col = self.row - 1, len(prev)
        elif m == K.MOTION_DELETE:
            if self.col < len(line):
                self.lines[self.row] = line[:self.col] + line[self.col + 1:]
            elif self.row < len(self.lines) - 1:
                self.lines[self.row:self.row + 2] = [line + self.lines[self.row + 1]]


class _T:
    """A cached label: width in points, drawn in pixels (the window may be Retina)."""
    __slots__ = ('ui', 't')

    def __init__(self, ui, t):
        self.ui, self.t = ui, t

    @property
    def content_width(self):
        return self.t.content_width / self.ui.k

    def draw(self):
        self.ui._draw_text(self.t)


class StudioUI:
    """The Viewer's UI in --studio mode (same interface as ui.AssistantUI, none of its chat)."""

    TABS = TABS                                      # the tab strip (a Live2D character's Studio has its own set)

    def __init__(self, win):
        self.win = win
        self.k = win.get_pixel_ratio()
        self._pt_view = Mat4()
        self._pix_view = Mat4.from_scale(Vec3(1.0 / self.k, 1.0 / self.k, 1.0))
        self.cid = pack.current().id
        cfg = pack.current().cfg
        self.settings = _Settings(touch=True, speak=False, follow=True, background=True, music=0.0, voice=0.0,
                                  bubble=False, save=False, subtitles='Off', accent=cfg.get('card', {}).get('accent'),
                                  fullscreen=False)
        self.cur = None
        self.pending = None
        self.waiting = False
        self.card_text = ''
        self.card_english = ''
        self.model_repo = Buf('')
        self._t, self._tv, self._fit = {}, {}, {}
        self.hits = []
        self.hover_cb = None
        self.drag = None
        self.cursor = None
        self.tab = 'Visual'
        self.mode = 'edit'                           # Visual: 'edit' the areas / 'test' touches
        self.show_bones, self.show_labels = True, True
        self.extra_bufs = ()                         # text fields on the current tab besides the fixed ones
        self._view = None
        try:
            self.boxes = Boxes(win.ctx)
        except Exception as e:                       # no shader support: the old polygon boxes
            print('Studio boxes disabled:', repr(e))
            self.boxes = None
        try:
            self.gel = Gel(win.ctx)
        except Exception as e:
            print('Studio glass disabled:', repr(e))
            self.gel = None
        self.header_rect = None
        self.back_rect = None
        self.sel = ('head',)                         # the selected shape
        self.scroll = {}
        self.scroll_to = {}                           # where a list is scrolling to (it eases there)
        self.extent = {}
        self.panel_clip = None
        self.toast_msg, self.toast_until = '', 0.0
        self.log = []                                # what she said / which area was touched (newest last)
        self.t0 = time.perf_counter()
        # Tuning
        self.tune_section = 0
        # Animations
        self.anim_filter = Buf('')
        self.clip = []
        self.clip_name = Buf('')
        # Reactions
        self.place_i, self.tier_i = 0, 0
        self.line_buf = Buf('')
        self.edit_line = None
        # JSON
        self.json_mode = 'overrides'
        self.json = Buf('', multiline=True)
        self.json_error = ''
        self.json_dirty = False
        self.json_backup_done = False
        self.load_json()
        self.bones = self._bones()
        self.focus_buf = None
        self.forms_init()
        self.pose_init()
        self.hist_init()
        self._layout()

    # ------------------------------------------------------------------ the Viewer's interface (no chat here)

    def toast(self, msg):
        self.toast_msg, self.toast_until = str(msg), time.perf_counter() + 2.6

    def add(self, who, text):
        self.log.append((who, text, time.perf_counter()))
        del self.log[:-4]

    def set(self, key, value):
        self.settings[key] = value
        if key == 'background':
            self.win.model.show_bg = bool(value)

    def set_glass(self, on):
        pass                                         # the Studio always draws its own glass

    def got_transcript(self, text):
        pass

    def save_chats(self):
        pass

    def close(self):
        pass

    def _layout(self):
        w, h = self.win.get_size()
        self.panel = (w - PANEL_W, 0, w, h - TAB_H)
        self.scene = (0, 0, w - PANEL_W, h - TAB_H)
        self.win.inset = (PANEL_W, TAB_H)

    # ------------------------------------------------------------------ small drawing kit

    def _draw_text(self, t):
        ctx = self.win.ctx
        ctx.view_matrix = self._pix_view
        t.draw()
        ctx.view_matrix = self._pt_view

    def txt(self, key, s, x, y, size=12, color=INK, bold=False, ax='left', ay='baseline', font=None):
        s = str(s)
        k = self.k
        c = self.panel_clip
        w = self._t.get(key)
        if w is not None and c is not None and (y > c[3] + size * 2 or y < c[1] - size * 2):
            return w                                  # scrolled out of the list: nothing to build or draw
        sig = (s, x, y, color, size)
        if w is None:
            t = arcade.Text(s, x * k, y * k, color, size * k, font_name=font or (FONT_UI if bold else FONT_TEXT),
                            bold=bold, anchor_x=ax, anchor_y=ay)
            w = self._t[key] = _T(self, t)
            self._tv[key] = sig
        elif self._tv[key] != sig:
            t = w.t
            if t.text != s:
                t.text = s
            t.x, t.y = x * k, y * k
            if self._tv[key][3] != color:
                t.color = color
            self._tv[key] = sig
        w.draw()
        return w

    def fit(self, key, s, width, size=12, bold=False):
        """s cut with … to fit width (measured once per text and width)."""
        k = self.k
        ck = (s, int(width), size, bold, k)            # (the answer depends on the text and the width, not on which label asks)
        hit = self._fit.get(ck)
        if hit is not None:
            return hit
        probes = self.__dict__.setdefault('_probes', {})
        pk = (size, bold, k)
        probe = probes.get(pk)
        if probe is None:                               # one measuring label per font size, reused
            probe = probes[pk] = arcade.Text('x', 0, 0, INK, size * k, font_name=FONT_UI if bold else FONT_TEXT, bold=bold)
        probe.text = s
        out = s
        if probe.content_width / k > width:
            lo, hi = 0, len(s)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                probe.text = s[:mid] + '…'
                lo, hi = (mid, hi) if probe.content_width / k <= width else (lo, mid - 1)
            out = s[:lo] + '…'
        if len(self._fit) > 6000:
            self._fit.clear()
        self._fit[ck] = out
        return out

    def rr(self, l, b, r, t, rad, color, outline=None, width=1.0, gloss=0.0):
        """A rounded box (points): anti-aliased, translucent fills and outlines welcome."""
        c = self.panel_clip
        if c is not None and (b > c[3] + 4 or t < c[1] - 4):
            return                                    # a row scrolled out of the list
        if self.boxes is not None:
            k = self.k
            self.boxes.box(l * k, b * k, r * k, t * k, rad * k, color, outline, width * k, gloss)
            return
        pts = U.rounded(l, b, r, t, rad)
        arcade.draw_polygon_filled(pts, color)
        if outline:
            arcade.draw_polygon_outline(pts, outline, width)

    def glass(self, l, b, r, t, rad=16, tint=(24, 26, 32, 0.66), alpha=1.0, **style):
        """GelUI liquid glass over what is already on screen (the scene); flat translucent box when GL says no."""
        if self.gel is None:
            self.rr(l, b, r, t, rad, (tint[0], tint[1], tint[2], int(255 * min(1.0, tint[3] + 0.25))))
            return
        try:
            ctx = self.win.ctx
            ctx.scissor = None
            self.gel.ensure()
            k = self.k
            self.gel.draw((l * k, b * k, r * k, t * k), rad * k, tint, alpha,
                          edge=style.get('edge', 7.0) * k, refract=style.get('refract', 6.0) * k,
                          disp=style.get('disp', 0.2), shadow=style.get('shadow', 0.30), frost=style.get('frost', 0.9),
                          sat=style.get('sat', 0.3), spec=style.get('spec', 0.22), adapt=style.get('adapt', 0.0),
                          bright=style.get('bright', 0.0),
                          rim=style.get('rim', 0.4), fresnel=style.get('fresnel', 0.25), inner=style.get('inner', 0.0),
                          spread=style.get('spread', 26.0) * k, drop=style.get('drop', -10.0) * k)
        except Exception as e:
            print('Studio glass off:', repr(e))
            self.gel = None

    def hit(self, rect, cb, cursor='hand'):
        c = self.panel_clip                          # inside a scrolling list only the visible part can be clicked
        if c is not None:
            rect = (max(rect[0], c[0]), max(rect[1], c[1]), min(rect[2], c[2]), min(rect[3], c[3]))
            if rect[0] >= rect[2] or rect[1] >= rect[3]:
                return
        self.hits.append((rect, cb, cursor))

    def button(self, rect, label, cb, primary=False, danger=False, key=None):
        hot = inside(self.mx, self.my, rect) and self.panel_visible(rect)
        l, b, r, t = rect
        cy = (b + t) / 2
        box = (l, cy - min(t - b, 30) / 2, r, cy + min(t - b, 30) / 2)
        if primary:
            fill = BLUE_HOT if hot else BLUE
        elif danger:
            fill = (122, 64, 60) if hot else (96, 52, 50)
        else:
            fill = FIELD_HOT if hot else FIELD
        self.rr(*box, 5, fill)
        self.txt(('btn', key or label, l, b), label, (l + r) / 2, cy, 11.5, (255, 255, 255) if primary else (236, 236, 236),
                 False, 'center', 'center')
        self.hit(rect, lambda x, y: cb())

    def stepper(self, rect, label, value, prev_cb, next_cb, key):
        l, b, r, t = rect
        cy = (b + t) / 2
        self.txt(('stl', key), label, l, cy, 11.5, MUTED, False, 'left', 'center')
        box = (l + (r - l) * 0.40, cy - 12, r, cy + 12)
        self.rr(*box, 5, FIELD)
        for x0, x1, d, cb in ((box[0], box[0] + 26, -1, prev_cb), (box[2] - 26, box[2], 1, next_cb)):
            zone = (x0, box[1], x1, box[3])
            if inside(self.mx, self.my, zone) and self.panel_visible(zone):
                self.rr(*zone, 5, FIELD_HOT)
            icon_arrow((x0 + x1) / 2, cy, TEXT, d)
            self.hit(zone, lambda x, y, cb=cb: cb())
        self.txt(('stv', key), self.fit(('stv', key), value, box[2] - box[0] - 64, 11.5), (box[0] + box[2]) / 2, cy, 11.5,
                 TEXT, False, 'center', 'center')

    def field(self, rect, buf, placeholder, key, mono=False):
        l, b, r, t = rect
        cy = (b + t) / 2
        box = (l, cy - 12, r, cy + 12)
        self.rr(*box, 5, FIELD_IN, BLUE_HOT if buf.focus else (70, 70, 70), 1.6 if buf.focus else 1.0)
        size = 11.5
        line = buf.lines[0]
        cap = int((r - l - 20) / 6.6)
        if not line and not buf.focus:
            self.txt(('fph', key), placeholder, l + 10, cy, size, (110, 110, 110), False, 'left', 'center')
        else:
            shown = line[-cap:] if buf.focus else self.fit(('fld', key), line, r - l - 22, size)
            self.txt(('flv', key), shown, l + 10, cy, size, TEXT, False, 'left', 'center', FONT_MONO if mono else None)
        if buf.focus and int((time.perf_counter() - self.t0) * 2) % 2 == 0:
            tail = line[:buf.col][-cap:]
            probe = self.txt(('flc', key), tail, l + 10, cy, size, a(TEXT, 0), False, 'left', 'center')
            cx = l + 10 + probe.content_width
            arcade.draw_line(cx + 1, cy - 8, cx + 1, cy + 8, TEXT, 1.4)

        def click(x, y):
            self.form_blur(keep=buf)
            self.focus_buf = buf
            for o in (self.anim_filter, self.clip_name, self.line_buf, self.json) + tuple(self.extra_bufs):
                o.focus = o is buf
        self.hit(rect, click, 'text')

    def slider(self, rect, label, note, value, lo, hi, step, key, commit, fmt='%.3g', reset_cb=None, tag=''):
        """A labelled number field (Blender style: the bar fills as the value grows); commit(value) on release."""
        l, b, r, t = rect
        cy = (b + t) / 2
        box = (l + (r - l) * 0.46, cy - 11, r - 26, cy + 11)
        dragging = self.drag and self.drag.get('key') == key
        v = self.drag['value'] if dragging else value
        hot = inside(self.mx, self.my, box) and self.panel_visible(box)
        label_w = box[0] - l - 10
        self.txt(('sl', key), self.fit(('slf', key), label, label_w, 11.5), l, cy + (7 if note else 0), 11.5, TEXT,
                 False, 'left', 'center')
        if note:
            self.txt(('sn', key), self.fit(('snf', key), note, label_w, 9), l, cy - 8, 9, MUTED, False, 'left', 'center')
        frac = 0.0 if hi == lo else min(max((v - lo) / (hi - lo), 0.0), 1.0)
        self.rr(*box, 5, FIELD_HOT if (hot or dragging) else FIELD)
        if frac > 0.0:
            fill = (box[0], box[1], max(box[0] + 10, box[0] + (box[2] - box[0]) * frac), box[3])
            self.rr(*fill, 5, BLUE_HOT if dragging else BLUE)
        self.txt(('sv', key), (fmt % v) + tag, (box[0] + box[2]) / 2, cy, 11.5, (255, 255, 255), False, 'center', 'center')

        def press(x, y):
            self.drag = {'kind': 'slider', 'key': key, 'track': box, 'lo': lo, 'hi': hi, 'step': step,
                         'value': value, 'commit': commit}
            self._slide(x)
            return True
        self.hit(box, press, 'hand')
        if reset_cb is not None:                      # an orange dot: this value is yours, click to forget it
            arcade.draw_circle_filled(r - 11, cy, 4.2, ORANGE, 14)
            self.hit((r - 22, b, r, t), lambda x, y: reset_cb(), 'hand')

    def _slide(self, x):
        d = self.drag
        track = d['track']
        f = min(max((x - track[0]) / max(track[2] - track[0], 1), 0.0), 1.0)
        v = d['lo'] + f * (d['hi'] - d['lo'])
        step = d['step']
        v = round(v / step) * step
        d['value'] = int(round(v)) if step == 1 else round(v, 6)

    def toggle(self, rect, label, note, value, key, commit):
        l, b, r, t = rect
        cy = (b + t) / 2
        x0 = l + (r - l) * 0.46
        self.txt(('tg', key), label, l, cy + (7 if note else 0), 11.5, TEXT, False, 'left', 'center')
        if note:
            self.txt(('tgn', key), self.fit(('tgnf', key), note, x0 - l - 10, 9), l, cy - 8, 9, MUTED, False, 'left',
                     'center')
        box = (x0, cy - 9, x0 + 18, cy + 9)
        self.rr(*box, 4, BLUE if value else FIELD)
        if value:
            icon_check((box[0] + box[2]) / 2, cy, (255, 255, 255))
        self.hit((x0 - 4, b, x0 + 40, t), lambda x, y: commit(not value))

    # ---- scrolling column inside the panel ---------------------------------------------------------------------

    def panel_visible(self, rect):
        c = self.panel_clip
        return c is None or (rect[3] > c[1] and rect[1] < c[3] and inside(self.mx, self.my, c))

    def begin_list(self, key, rect, inner=18):
        self.list_key = key
        self.list_rect = rect
        self.list_rects.append(rect)
        self.list_inner = inner
        self.panel_clip = rect
        self.list_y = rect[3] + round(self.scroll.get(key, 0.0) * self.k) / self.k       # whole pixels: no shimmering glyphs
        self.list_top = self.list_y
        self.win.ctx.scissor = (int(rect[0]), int(rect[1]), int(rect[2] - rect[0]), int(rect[3] - rect[1]))
        # (arcade scales a default-framebuffer scissor by the pixel ratio itself)

    def row(self, h, gap=6):
        l, r = self.list_rect[0] + self.list_inner, self.list_rect[2] - self.list_inner
        t = self.list_y
        self.list_y -= h + gap
        return (l, t - h, r, t)

    def end_list(self):
        key, rect = self.list_key, self.list_rect
        content = self.list_top - self.list_y + 12
        self.extent[key] = (content, rect[3] - rect[1])
        most = max(content - (rect[3] - rect[1]), 0.0)
        self.scroll[key] = min(max(self.scroll.get(key, 0.0), 0.0), most)
        if key in self.scroll_to:
            self.scroll_to[key] = min(max(self.scroll_to[key], 0.0), most)
        self.win.ctx.scissor = None
        self.panel_clip = None
        if most > 0:                                 # a thin scroll bar
            frac = (rect[3] - rect[1]) / content
            top = rect[3] - (self.scroll[key] / content) * (rect[3] - rect[1])
            arcade.draw_lrbt_rectangle_filled(rect[2] - 5, rect[2] - 2, top - frac * (rect[3] - rect[1]), top,
                                              a(INK, 50))

    def paragraph(self, key, text, size=10, color=MUTED):
        """Wrapped small print as list rows (a line each)."""
        width = self.list_rect[2] - self.list_rect[0] - 2 * self.list_inner
        words, lines, cur = text.split(), [], ''
        for wd in words:
            trial = (cur + ' ' + wd).strip()
            if self._width(key, trial, size) > width and cur:
                lines.append(cur)
                cur = wd
            else:
                cur = trial
        lines.append(cur)
        for i, line in enumerate(lines):
            r = self.row(size + 5, 0)
            self.txt((key, i), line, r[0], r[1] + 3, size, color)
        self.row(4, 0)

    def _width(self, key, s, size):
        k = (key, s, size)
        if k not in self._fit:
            probe = arcade.Text(s, 0, 0, INK, size * self.k, font_name=FONT_TEXT)
            self._fit[k] = probe.content_width / self.k
        return self._fit[k]

    def heading(self, text, key):
        r = self.row(26, 4)
        cy = (r[1] + r[3]) / 2
        bar = (self.list_rect[0] + 8, r[1], self.list_rect[2] - 12, r[3])
        self.rr(*bar, 5, PANEL_HEAD)
        arcade.draw_triangle_filled(bar[0] + 11, cy + 3, bar[0] + 21, cy + 3, bar[0] + 16, cy - 3, MUTED)
        self.txt(('h', key), text, bar[0] + 30, cy, 11, TEXT, True, 'left', 'center')

    # ------------------------------------------------------------------ per frame

    mx = my = -1.0

    def update(self, dt, status, state, info):
        self._layout()
        self._follow_drag_mouse = False
        self.pose_tick(dt)
        self.hist_tick(dt)
        if self.scroll_to:                            # eased scrolling: ~60 ms to arrive, never overshoots
            f = 1.0 - math.exp(-min(dt, 0.1) * 18.0)
            for key in list(self.scroll_to):
                cur, tgt = self.scroll.get(key, 0.0), self.scroll_to[key]
                if abs(tgt - cur) < 0.3:
                    self.scroll[key] = tgt
                    del self.scroll_to[key]
                else:
                    self.scroll[key] = cur + (tgt - cur) * f

    def draw(self):
        w, h = self.win.get_size()
        self.k = self.win.get_pixel_ratio()
        self._layout()
        self.hits = []
        self.list_rects = []
        ctx = self.win.ctx
        ctx.enable(ctx.BLEND)
        ctx.blend_func = ctx.BLEND_DEFAULT
        ctx.projection_matrix = Mat4.orthogonal_projection(0, w, 0, h, -100, 100)
        ctx.view_matrix = self._pt_view = Mat4()
        self._pix_view = Mat4.from_scale(Vec3(1.0 / self.k, 1.0 / self.k, 1.0))
        ctx.scissor = None
        self._view = self.win.frame_view()
        if self.gel is not None:
            self.gel.new_frame()
        self._scene_overlay()
        self._panel_bg()
        self.tab_table()[self.tab]()
        self._tab_strip(w, h)
        self._back_button(w, h)
        self._ticker()
        self._view = None

    # ---- chrome: the tab strip --------------------------------------------------------------------------------------

    def tab_table(self):
        return {'Visual': self._tab_visual, 'Reactions': self._tab_reactions, 'Animations': self._tab_animations,
                'Pose': self._tab_pose, 'States': self._tab_states, 'Mind': self._tab_mind, 'Voice': self._tab_voice,
                'Tuning': self._tab_tuning, 'App': self._tab_app, 'JSON': self._tab_json}

    def _tab_strip(self, w, h):
        """A floating glass bar of tabs: the open tab is a raised pill, hovered ones light up."""
        y0 = h - TAB_H
        self.glass(10, y0 + 6, w - 10, h - 6, 14, tint=(14, 16, 22, 0.80), shadow=0.22, spread=18, bright=-0.12)
        tw = min(176, (w - 22 - 262) / len(self.TABS))
        roomy = tw >= 150
        x = 22
        for name, sub in self.TABS:
            on = name == self.tab
            body = (x, y0 + 11, x + tw, h - 11)
            hot = inside(self.mx, self.my, body)
            if on:
                self.rr(*body, 10, (255, 255, 255, 40), (255, 255, 255, 70), 1.0, gloss=0.5)
            elif hot:
                self.rr(*body, 10, (255, 255, 255, 18))
            col = (255, 255, 255) if on else (190, 190, 190)
            ix = x + (22 if roomy else 12)
            tab_icon(name, ix, (body[1] + body[3]) / 2, a(BLUE_HOT if on else (170, 170, 170), 255))
            self.txt(('tab', name), name, ix + (20 if roomy else 14), (body[1] + body[3]) / 2 + (5 if roomy else 0),
                     12.5 if roomy else 11, col, True, 'left', 'center')
            if roomy:
                self.txt(('tabs', name), sub, ix + 20, (body[1] + body[3]) / 2 - 9, 8.8, a((200, 200, 200), 190), False, 'left',
                         'center')
            self.hit(body, lambda x_, y_, n=name: self.open_tab(n))
            x += tw + 4
        self.hist_buttons(w, y0, h)                           # undo, redo and the red Reset all

    def _back_button(self, w, h):
        """Inside the app: a glass pill at the top of the scene that returns to the chat."""
        self.back_rect = None
        if not self.win.in_app_studio:
            return
        hr = self.header_rect or (14, h - TAB_H - 44, 200, h - TAB_H - 12)
        body = (hr[2] + 10, hr[1], hr[2] + 10 + 150, hr[3])           # right of the Bones / Labels bar, same height
        self.back_rect = body
        hot = inside(self.mx, self.my, body)
        self.glass(*body, 10, tint=(14, 16, 22, 0.90 if hot else 0.78), shadow=0.2, spread=14, bright=-0.08)
        self.txt('back', '\u2039   Back to chat', (body[0] + body[2]) / 2, (body[1] + body[3]) / 2, 12.5, (255, 255, 255), True,
                 'center', 'center')
        self.hit(body, lambda x_, y_: self.win.leave_studio())

    def open_tab(self, name):
        if name == self.tab:
            return
        self.form_blur()
        self.tab = name
        for o in (self.anim_filter, self.clip_name, self.line_buf, self.json):
            o.focus = False
        self.focus_buf = None
        if name == 'JSON':
            self.load_json()
        if name == 'Reactions':
            self.line_buf.set('')
            self.edit_line = None

    def _panel_bg(self):
        l, b, r, t = self.panel
        self.glass(l + 4, b + 10, r - 10, t - 4, 16, tint=(14, 16, 22, 0.88), shadow=0.25, spread=20, bright=-0.18)

    def _ticker(self):
        """What she just said / which area was touched, and the last message, at the bottom of the scene."""
        now = time.perf_counter()
        x, y = 22, 20 if self.tab != 'Pose' else 22 + 168 + 14
        for who, text, ts in reversed(self.log):
            age = now - ts
            if age > 9:
                continue
            alpha = 255 if age < 7 else int(255 * (9 - age) / 2)
            s = self.fit(('log', ts), f'{who}: {text}', self.scene[2] - 60, 12.5)
            probe = self.txt(('logt', ts), s, x + 14, y + 12, 12.5, a(INK, alpha), True, 'left', 'center')
            self.rr(x, y, x + probe.content_width + 28, y + 24, 12, (22, 22, 22, min(alpha, 232)))
            probe.draw()
            y += 32
        if now < self.toast_until:
            probe = self.txt('toast', self.toast_msg, self.scene[2] / 2, self.scene[3] - 60, 12, (255, 255, 255), False,
                             'center', 'center')
            wd = probe.content_width + 36
            self.rr(self.scene[2] / 2 - wd / 2, self.scene[3] - 76, self.scene[2] / 2 + wd / 2, self.scene[3] - 44, 14,
                    (22, 22, 22, 238))
            probe.draw()

    # ------------------------------------------------------------------ geometry: skeleton <-> window

    def to_window(self, X, Y):
        sx, sy, ox, oy = self._view or self.win.frame_view()      # one view per frame: it re-fits the art each call
        w, h = self.win.get_size()
        return ((sx * X + ox) + 1) * w / 2, ((sy * Y + oy) + 1) * h / 2

    def bone_circle(self, bone, x, y, r):
        """A circle in a bone's frame as window (cx, cy, radius)."""
        wx, wy = bone.local_to_world(x, y)
        ex, ey = bone.local_to_world(x + r, y)
        c = self.to_window(wx, wy)
        e = self.to_window(ex, ey)
        return c[0], c[1], max(math.hypot(e[0] - c[0], e[1] - c[1]), 4.0)

    def to_local(self, bone, px, py):
        X, Y = self.win.to_skeleton(px, py)
        return bone.world_to_local(X, Y)

    # ------------------------------------------------------------------ the shapes (Visual)

    @property
    def model(self):
        return self.win.model

    def chest_circles(self):
        """The chest's click circles [x, y, r, side]: the user's, else the ones the masses and roots give."""
        ch = pack.current().cfg.get('chest')
        if not isinstance(ch, dict) or self.model.jiggle.bone is None:
            return []                                    # (no chest physics on this character: nothing to edit)
        if ch.get('HIT_CIRCLES'):
            return [list(c) for c in ch['HIT_CIRCLES']]
        out = []
        for side, (c, rc) in enumerate(zip(ch['CENTERS'], ch['ROOTS'])):
            out.append([c[0], c[1], ch['RADIUS'] * ch['HIT'], side])
            out.append([rc[0], rc[1], ch['ROOT_RADIUS'] * ch['HIT'], side])
        return out

    def regions(self):
        return pack.current().cfg.setdefault('regions', [])

    def _bones(self):
        names = [b.data.name for b in self.model.skel.bones]
        keep = ['Torso2', 'Head_Rot', 'Head']
        extra = [n for n in names if any(k in n.lower() for k in ('hand', 'arm', 'leg', 'hip', 'hair', 'halo', 'shoulder'))
                 and not n.lower().startswith(('fx', 'bg'))]
        seen, out = set(), []
        for n in keep + extra:
            if n in names and n not in seen:
                seen.add(n)
                out.append(n)
        return out

    def shapes(self):
        """Everything editable in the scene, with its window geometry."""
        out = []
        m = self.model
        poly = [self.to_window(*m.head.local_to_world(*p)) for p in m.pat_area]
        out.append({'id': ('head',), 'kind': 'head', 'label': 'Head pat area', 'poly': poly})
        torso = m.jiggle.bone
        for i, c in enumerate(self.chest_circles()):
            cx, cy, rr = self.bone_circle(torso, c[0], c[1], c[2])
            out.append({'id': ('chest', i), 'kind': 'circle', 'label': f'Chest {i + 1}', 'c': (cx, cy), 'r': rr,
                        'bone': torso, 'color': (232, 110, 150)})
        for r in self.regions():
            bone = m.skel.find_bone(r.get('bone') or 'Torso2')
            if bone is None:
                continue
            cx, cy, rr = self.bone_circle(bone, r['x'], r['y'], r['r'])
            out.append({'id': ('region', r['id']), 'kind': 'circle', 'label': r.get('name', 'Area'), 'c': (cx, cy),
                        'r': rr, 'bone': bone, 'color': (60, 170, 120)})
        return out

    def _selected_bone(self):
        m = self.model
        if self.tab == 'Pose':
            return m.skel.find_bone(self.pose_bone) if self.pose_bone else None
        if self.sel[0] == 'head':
            return m.head
        if self.sel[0] == 'chest':
            return m.jiggle.bone
        reg = self._selected_region()
        return m.skel.find_bone(reg.get('bone') or 'Torso2') if reg else None

    def _bones_overlay(self):
        """The rig as in Blender: every bone an octahedral bone (wire), the selected shape's chain filled in orange."""
        skel = self.model.skel
        chain = []
        b0 = self._selected_bone()
        while b0 is not None:
            chain.append(b0)
            b0 = b0.parent
        chain_ids = {id(b) for b in chain}
        wire, joints = [], []
        for b in skel.bones:
            ln = b.data.length
            if ln <= 0.01 and id(b) not in chain_ids:
                continue
            h = self.to_window(*b.local_to_world(0, 0))
            t = self.to_window(*b.local_to_world(max(ln, 6.0), 0))
            d = math.hypot(t[0] - h[0], t[1] - h[1])
            if d < (2.5 if id(b) in chain_ids else 7.0):
                continue
            ux, uy = (t[0] - h[0]) / d, (t[1] - h[1]) / d
            w = min(max(d * 0.12, 2.0), 11.0)
            mid = (h[0] + ux * d * 0.13, h[1] + uy * d * 0.13)
            L = (mid[0] - uy * w, mid[1] + ux * w)
            R = (mid[0] + uy * w, mid[1] - ux * w)
            if id(b) in chain_ids:
                col = ORANGE if b is chain[0] else (150, 185, 235)
                arcade.draw_triangle_filled(h[0], h[1], L[0], L[1], R[0], R[1], a(col, 120))
                arcade.draw_triangle_filled(t[0], t[1], L[0], L[1], R[0], R[1], a(col, 80))
                arcade.draw_polygon_outline([h, L, t, R], a(col, 255), 1.8 if b is chain[0] else 1.4)
                arcade.draw_line(h[0], h[1], t[0], t[1], a(col, 140), 1.0)
                arcade.draw_circle_filled(h[0], h[1], 3.4, a((24, 24, 24), 235), 12)
                arcade.draw_circle_outline(h[0], h[1], 3.4, col, 1.5, 12)
            else:
                wire += [h, L, L, t, t, R, R, h]
                joints.append(h)
        if wire:
            arcade.draw_lines(wire, a((125, 165, 220), 120), 1.0)
        if joints:
            arcade.draw_points(joints, a((200, 220, 255), 210), 3.4)

    def _scene_overlay(self):
        self.header_rect = None
        if self.tab == 'Pose':
            self.pose_overlay()
            return
        if self.tab != 'Visual':
            return
        edit = self.mode == 'edit'
        pulse = 0.5 + 0.5 * math.sin((time.perf_counter() - self.t0) * 3)
        if self.show_bones and edit:
            self._bones_overlay()
        kinds = {'head': (110, 170, 255), 'chest': (238, 124, 166), 'region': (112, 204, 144)}
        for s in self.shapes():
            on = s['id'] == self.sel and edit
            kind = s['id'][0]
            col = ORANGE if on else kinds[kind]
            fill = (46 if on else 24) if edit else 12
            if s['kind'] == 'head':
                arcade.draw_polygon_filled(s['poly'], a(col, fill))
                arcade.draw_polygon_outline(s['poly'], a(col, 255 if on else (170 if edit else 90)), 2.6 if on else 1.6)
                if on:                                           # edit-mode vertices
                    for vx, vy in s['poly']:
                        arcade.draw_lrbt_rectangle_filled(vx - 3.5, vx + 3.5, vy - 3.5, vy + 3.5, (255, 255, 255))
                        arcade.draw_lrbt_rectangle_outline(vx - 3.5, vx + 3.5, vy - 3.5, vy + 3.5, (20, 20, 20), 1.0)
                top = max(s['poly'], key=lambda p: p[1])
                label_at = (top[0], top[1] + 16)
            else:
                (cx, cy), r = s['c'], s['r']
                arcade.draw_circle_filled(cx, cy, r, a(col, fill), 56)
                arcade.draw_circle_outline(cx, cy, r, a(col, 255 if on else (190 if edit else 100)), 2.8 if on else 1.7, 56)
                label_at = (cx, cy + r + 16)
                if edit:
                    bone = s['bone']                             # the relationship line to the bone it hangs from
                    bx, by = self.to_window(*bone.local_to_world(0, 0))
                    dist = math.hypot(bx - cx, by - cy)
                    if dist > 12:
                        n = int(dist / 14)
                        pts = []
                        for i in range(n):
                            k0, k1 = i / n, (i + 0.55) / n
                            pts += [(cx + (bx - cx) * k0, cy + (by - cy) * k0), (cx + (bx - cx) * k1, cy + (by - cy) * k1)]
                        arcade.draw_lines(pts, a((170, 170, 170), 110), 1.2)
                    arcade.draw_circle_filled(cx, cy, 5.5 if on else 4, a((24, 24, 24), 235), 14)
                    arcade.draw_circle_outline(cx, cy, 5.5 if on else 4, col, 2.0, 14)
                if on:
                    hx, hy = cx + r, cy                          # the radius handle
                    arcade.draw_circle_filled(hx, hy, 8 + 1.5 * pulse, (255, 255, 255), 20)
                    arcade.draw_circle_outline(hx, hy, 8 + 1.5 * pulse, (24, 24, 24), 2.0, 20)
            if edit and self.show_labels:
                probe = self.txt(('ov', s['id']), s['label'], label_at[0], label_at[1], 10.5, a(col, 255), True, 'center', 'center')
                wd = probe.content_width + 16
                self.rr(label_at[0] - wd / 2, label_at[1] - 10, label_at[0] + wd / 2, label_at[1] + 10, 6,
                        (22, 22, 22, 205))
                probe.draw()
        if not edit:
            hov = self._place_at(self.mx, self.my)
            if hov:
                probe = self.txt('hovp', hov, self.mx + 18, self.my + 18, 11, (255, 255, 255), True, 'left', 'center')
                self.rr(self.mx + 10, self.my + 8, self.mx + 28 + probe.content_width, self.my + 28, 6, (22, 22, 22, 225))
                probe.draw()
        self._viewport_header()

    def _viewport_header(self):
        """Blender's viewport header: overlay toggles in a floating bar at the top left of the scene."""
        x0, y1 = 14, self.scene[3] - 12
        items = (('Bones', 'show_bones'), ('Labels', 'show_labels'))
        wd = 18
        for label, attr in items:
            wd += 26 + self._width('hdr', label, 11) + 18
        bar = (x0, y1 - 32, x0 + wd, y1)
        self.glass(*bar, 10, tint=(14, 16, 22, 0.78), shadow=0.2, spread=12, drop=-6, bright=-0.1)
        x = x0 + 14
        for label, attr in items:
            on = getattr(self, attr)
            box = (x, y1 - 24, x + 16, y1 - 8)
            self.rr(*box, 4, BLUE if on else FIELD)
            if on:
                icon_check((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, (255, 255, 255), 2.0)
            probe = self.txt(('hdr', attr), label, x + 24, y1 - 16, 11, TEXT, False, 'left', 'center')
            self.hit((x - 4, y1 - 30, x + 28 + probe.content_width, y1 - 2), lambda xx, yy, at=attr: setattr(self, at, not getattr(self, at)))
            x += 26 + probe.content_width + 18
        self.header_rect = bar

    def _place_at(self, x, y):
        if not inside(x, y, self.scene):
            return None
        X, Y = self.win.to_skeleton(x, y)
        reg = self.model.region_at(X, Y)
        if reg is not None:
            return reg.get('name', 'Area')
        place = self.model.touch_region(X, Y)
        return {'head': 'Head', 'chest': 'Chest'}.get(place)

    # ------------------------------------------------------------------ Visual tab

    def _tab_visual(self):
        l, b, r, t = self.panel
        cfg = pack.current().cfg
        # mode switch
        sw = (l + 18, t - 56, r - 18, t - 16)
        self.rr(*sw, 7, FIELD_IN)
        half = (sw[2] - sw[0]) / 2
        for i, (key, label) in enumerate((('edit', 'Edit areas'), ('test', 'Test touches'))):
            box = (sw[0] + 3 + i * half, sw[1] + 3, sw[0] + half * (i + 1) - 3, sw[3] - 3)
            on = self.mode == key
            if on:
                self.rr(*box, 5, BLUE)
            self.txt(('mode', key), label, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, 12,
                     (255, 255, 255) if on else MUTED, False, 'center', 'center')
            self.hit(box, lambda x, y, k=key: setattr(self, 'mode', k))
        self.begin_list('visual', (l, b, r, t - 66))
        if self.mode == 'test':
            row = self.row(54)
            self.txt('tt1', 'Click and pat her as you normally would.', row[0], row[3] - 14, 12, INK, True)
            self.txt('tt2', 'Her reactions use the areas and lines as set here, live.', row[0], row[3] - 32, 10.5, MUTED)
            self.heading('Areas', 'a0')
            self._visual_shapes_list(select=False)
            self.end_list()
            return
        self.heading('Areas', 'a1')
        self._visual_shapes_list(select=True)
        row = self.row(34)
        if self.chest_circles():
            half = (row[2] - row[0] - 8) / 2
            self.button((row[0], row[1], row[0] + half, row[3]), '+ New area', self.add_region, True)
            self.button((row[0] + half + 8, row[1], row[2], row[3]), '+ Chest circle', self.add_chest_circle)
        else:
            self.button(row, '+ New area', self.add_region, True)     # (no chest physics on this character)
        self.heading('Selected', 'a2')
        self._visual_props()
        row = self.row(34, 14)
        self.button(row, 'Reset every area to the default', self.reset_areas, danger=True)
        self.end_list()

    def _visual_shapes_list(self, select):
        kinds = {'head': (110, 170, 255), 'chest': (238, 124, 166), 'region': (112, 204, 144)}
        for s in self.shapes():
            row = self.row(28, 3)
            on = s['id'] == self.sel and select
            hot = inside(self.mx, self.my, row) and self.panel_visible(row)
            self.rr(*row, 5, ROW_SEL if on else (ROW_HOT if hot else ROW))
            cy = (row[1] + row[3]) / 2
            col = kinds[s['id'][0]]
            if s['kind'] == 'head':
                arcade.draw_polygon_outline([(row[0] + 9, cy - 5), (row[0] + 21, cy - 5), (row[0] + 24, cy + 5),
                                             (row[0] + 7, cy + 5)], col, 1.6)
            else:
                arcade.draw_circle_outline(row[0] + 15, cy, 6, col, 1.8, 16)
                arcade.draw_circle_filled(row[0] + 15, cy, 1.8, col, 8)
            self.txt(('shape', s['id']), s['label'], row[0] + 36, cy, 11.5, TEXT, False, 'left', 'center')
            if select:
                self.hit(row, lambda x, y, i=s['id']: setattr(self, 'sel', i))

    def _selected_region(self):
        if self.sel[0] != 'region':
            return None
        return next((r for r in self.regions() if r['id'] == self.sel[1]), None)

    def _visual_props(self):
        cfg = pack.current().cfg
        kind = self.sel[0]
        if kind == 'head':
            m = cfg['model']
            for key, label, note, lo, hi in (('PAT_MARGIN', 'Reach past the hair', 'How far the area grows beyond her hair.', 0.0, 120.0),
                                             ('PAT_ABOVE_EYES', 'Start above the eyes', 'The face itself is not a pat.', 0.0, 160.0)):
                self.slider(self.row(44, 4), label, note, float(m[key]), lo, hi, 1.0, 'head' + key,
                            lambda v, k=key: self.commit(('model', k), float(v)), '%.0f',
                            (lambda k=key: self.reset(('model', k))) if sd.is_overridden(self.cid, ('model', key)) else None)
            return
        if kind == 'chest':
            circles = self.chest_circles()
            i = self.sel[1]
            if i >= len(circles):
                self.sel = ('head',)
                return
            c = circles[i]
            self.slider(self.row(44, 4), 'Radius', 'The size of this click circle.', float(c[2]), 10.0, 400.0, 1.0,
                        'cr%d' % i, lambda v: self.set_chest_circle(i, r=float(v)), '%.0f')
            self.stepper(self.row(34, 6), 'Side', 'Screen left' if c[3] == 1 else 'Screen right',
                         lambda: self.set_chest_circle(i, side=1 - int(c[3])),
                         lambda: self.set_chest_circle(i, side=1 - int(c[3])), 'side')
            self.paragraph('chn', 'The side decides which one bounces first. Dragging a circle moves only where you can '
                                  'click; the jiggle physics stay as they are.', 9.5)
            if len(circles) > 1:
                self.button(self.row(30, 6), 'Delete this circle', lambda: self.delete_chest_circle(i), danger=True)
            return
        reg = self._selected_region()
        if reg is None:
            self.sel = ('head',)
            return
        rid = reg['id']
        buf = self._region_name_buf(reg)
        self.field(self.row(34, 6), buf, 'Name', 'rname' + rid)
        self.slider(self.row(44, 4), 'Radius', 'The size of the area.', float(reg['r']), 8.0, 400.0, 1.0, 'rr' + rid,
                    lambda v: self.set_region(reg, r=float(v)), '%.0f')
        bones = self.bones if reg.get('bone') in self.bones else [reg.get('bone', 'Torso2')] + self.bones
        bi = bones.index(reg.get('bone') or 'Torso2') if (reg.get('bone') or 'Torso2') in bones else 0
        self.stepper(self.row(34, 6), 'Sticks to', bones[bi], lambda: self.change_bone(reg, bones[(bi - 1) % len(bones)]),
                     lambda: self.change_bone(reg, bones[(bi + 1) % len(bones)]), 'bone' + rid)
        self.heading('Reaction when touched', 'rx' + rid)
        emos = [''] + sorted(controller.EMOTIONS)
        ei = emos.index(reg.get('emotion', '')) if reg.get('emotion', '') in emos else 0
        self.stepper(self.row(34, 6), 'Face', emos[ei] or 'none', lambda: self.set_region(reg, emotion=emos[(ei - 1) % len(emos)]),
                     lambda: self.set_region(reg, emotion=emos[(ei + 1) % len(emos)]), 'emo' + rid)
        self.slider(self.row(44, 4), 'Intensity', 'How strongly the face shows it.', float(reg.get('intensity', 0.7)), 0.0, 1.0,
                    0.05, 'ri' + rid, lambda v: self.set_region(reg, intensity=float(v)), '%.2f')
        clips = [''] + sorted((pack.current().cfg.get('clips') or {}).keys())
        ci = clips.index(reg.get('clip', '')) if reg.get('clip', '') in clips else 0
        self.stepper(self.row(34, 6), 'Plays clip', clips[ci] or 'none', lambda: self.set_region(reg, clip=clips[(ci - 1) % len(clips)]),
                     lambda: self.set_region(reg, clip=clips[(ci + 1) % len(clips)]), 'clip' + rid)
        row = self.row(34, 6)
        half = (row[2] - row[0] - 8) / 2
        n = len(reg.get('lines') or [])
        self.button((row[0], row[1], row[0] + half, row[3]), f'Lines: {n}  ·  edit', lambda: self.jump_lines(rid))
        self.button((row[0] + half + 8, row[1], row[2], row[3]), 'Try it', lambda: self.win.region_react(reg), True)
        self.button(self.row(30, 6), 'Delete this area', lambda: self.delete_region(reg), danger=True)

    def _region_name_buf(self, reg):
        bufs = self.__dict__.setdefault('_region_bufs', {})
        buf = bufs.get(reg['id'])
        if buf is None:
            buf = bufs[reg['id']] = Buf(reg.get('name', 'Area'))
        self.extra_bufs = tuple(bufs.values())
        if buf.focus and buf.lines[0] != reg.get('name'):
            reg['name'] = buf.lines[0] or 'Area'
            self._pending_save = True
        return buf

    # ---- editing the areas ------------------------------------------------------------------------------------------

    def commit(self, path, value):
        """Save one tuned value and make it live."""
        sd.set_override(self.cid, pack.current().cfg, path, value)
        self.win.reload_config()

    def reset(self, path):
        sd.reset_override(self.cid, path)
        self.win.reload_config()

    def _save_chest(self, circles):
        sd.set_override(self.cid, pack.current().cfg, ('chest', 'HIT_CIRCLES'), [list(c) for c in circles])
        self.win.reload_config()

    def set_chest_circle(self, i, r=None, side=None, x=None, y=None):
        circles = self.chest_circles()
        if r is not None:
            circles[i][2] = r
        if side is not None:
            circles[i][3] = side
        if x is not None:
            circles[i][0], circles[i][1] = x, y
        self._save_chest(circles)

    def add_chest_circle(self):
        circles = self.chest_circles()
        base = circles[-1]
        circles.append([base[0] + 40, base[1] + 40, 80.0, base[3]])
        self._save_chest(circles)
        self.sel = ('chest', len(circles) - 1)

    def delete_chest_circle(self, i):
        circles = self.chest_circles()
        del circles[i]
        self._save_chest(circles)
        self.sel = ('head',)

    def save_regions(self):
        sd.save_list_override(self.cid, 'regions', [dict(r) for r in self.regions()])
        self.win.overrides_seen = self.win._override_stamp()

    def set_region(self, reg, **kw):
        reg.update(kw)
        self.save_regions()

    def change_bone(self, reg, bone_name):
        old = self.model.skel.find_bone(reg.get('bone') or 'Torso2')
        new = self.model.skel.find_bone(bone_name)
        wx, wy = old.local_to_world(reg['x'], reg['y'])
        reg['x'], reg['y'] = new.world_to_local(wx, wy)   # it stays where it is on screen
        reg['bone'] = bone_name
        self.save_regions()

    def add_region(self):
        regs = self.regions()
        n = 1
        while any(r['id'] == f'area{n}' for r in regs):
            n += 1
        bone = self.model.skel.find_bone('Torso2')
        X, Y = self.win.to_skeleton((self.scene[0] + self.scene[2]) / 2, (self.scene[1] + self.scene[3]) / 2)
        x, y = bone.world_to_local(X, Y)
        regs.append({'id': f'area{n}', 'name': f'Area {n}', 'bone': 'Torso2', 'x': round(x, 1), 'y': round(y, 1),
                     'r': 70.0, 'emotion': 'embarrassed', 'intensity': 0.7, 'clip': '', 'lines': []})
        self.save_regions()
        self.sel = ('region', f'area{n}')
        self.mode = 'edit'

    def delete_region(self, reg):
        self.regions().remove(reg)
        self.save_regions()
        self.sel = ('head',)

    def reset_areas(self):
        for path in (('regions',), ('chest', 'HIT_CIRCLES'), ('model', 'PAT_MARGIN'), ('model', 'PAT_ABOVE_EYES')):
            sd.reset_override(self.cid, path)
        self.win.reload_config()
        self.sel = ('head',)
        self.toast('Areas are back to the default.')

    def jump_lines(self, rid):
        self.open_tab('Reactions')
        places = self.places()
        if rid in places:
            self.place_i = places.index(rid)
            self.tier_i = 0

    # ---- dragging shapes in the scene ----------------------------------------------------------------------------

    def _scene_press(self, x, y):
        if self.tab == 'Pose':
            return self.pose_scene_press(x, y)
        if self.tab != 'Visual' or self.mode != 'edit':
            return False
        shapes = [s for s in self.shapes() if s['kind'] == 'circle']
        # the selected circle's radius handle first, then circles (smallest on top), then the head's outline
        for s in shapes:
            if s['id'] == self.sel and math.hypot(x - (s['c'][0] + s['r']), y - s['c'][1]) < 14:
                self.drag = {'kind': 'resize', 'shape': s['id']}
                return True
        hit = [s for s in shapes if math.hypot(x - s['c'][0], y - s['c'][1]) <= s['r']]
        if hit:
            s = min(hit, key=lambda q: q['r'])
            self.sel = s['id']
            lx, ly = self.to_local(s['bone'], x, y)
            circle = self._circle_values(s['id'])
            self.drag = {'kind': 'move', 'shape': s['id'], 'dx': circle[0] - lx, 'dy': circle[1] - ly}
            return True
        head = next(s for s in self.shapes() if s['kind'] == 'head')
        if _in_poly(x, y, head['poly']):
            self.sel = head['id']
            return True
        return False

    def _circle_values(self, sid):
        if sid[0] == 'chest':
            c = self.chest_circles()[sid[1]]
            return c[0], c[1], c[2]
        r = next(r for r in self.regions() if r['id'] == sid[1])
        return r['x'], r['y'], r['r']

    def _set_circle(self, sid, x=None, y=None, r=None, save=False):
        if sid[0] == 'chest':
            circles = self.chest_circles()
            c = circles[sid[1]]
            if x is not None:
                c[0], c[1] = x, y
            if r is not None:
                c[2] = r
            pack.current().cfg['chest']['HIT_CIRCLES'] = [list(q) for q in circles]
            jiggle.ChestJiggle.HIT_CIRCLES = tuple(tuple(q) for q in circles)
            if save:
                self._save_chest(circles)
            return
        reg = next(q for q in self.regions() if q['id'] == sid[1])
        if x is not None:
            reg['x'], reg['y'] = round(x, 1), round(y, 1)
        if r is not None:
            reg['r'] = round(r, 1)
        if save:
            self.save_regions()

    # ------------------------------------------------------------------ Reactions tab

    def places(self):
        lines = pack.current().lines
        return sorted(lines['LINES']) + [r['id'] for r in self.regions()]

    def _place_label(self, place):
        for r in self.regions():
            if r['id'] == place:
                return r.get('name', place)
        return place.capitalize()

    def _tab_reactions(self):
        l, b, r, t = self.panel
        places = self.places()
        self.place_i %= len(places)
        place = places[self.place_i]
        region = next((q for q in self.regions() if q['id'] == place), None)
        lines = pack.current().lines
        top = t - 16
        self.stepper((l + 18, top - 34, r - 18, top), 'Place', self._place_label(place),
                     lambda: self._pick(-1), lambda: self._pick(1), 'place')
        top -= 44
        if region is None:
            tiers = sorted(lines['LINES'][place]) + ['spam']
            self.tier_i %= len(tiers)
            tier = tiers[self.tier_i]
            label = 'Spamming' if tier == 'spam' else f'Tier {tier}'
            self.stepper((l + 18, top - 34, r - 18, top), 'When', label,
                         lambda: self._pick_tier(-1, len(tiers)), lambda: self._pick_tier(1, len(tiers)), 'tier')
            top -= 44
            current = list(lines['SPAM'].get(place, [])) if tier == 'spam' else list(lines['LINES'][place][int(tier)])
        else:
            tier = None
            current = list(region.get('lines') or [])
        note = ('A tier is how often she was touched there: the more, the more her tone changes.'
                if region is None else 'One of these is picked at random when this area is touched.')
        self.txt('rnote', self.fit('rnote', note, r - l - 36, 10), l + 18, top - 12, 10, MUTED)
        top -= 22
        edit_h = 138
        self.begin_list('lines', (l, b + edit_h + 8, r, top))
        for i, text in enumerate(current):
            row = self.row(30, 4)
            on = self.edit_line == i
            hot = inside(self.mx, self.my, row) and self.panel_visible(row)
            self.rr(*row, 8, ROW_SEL if on else (ROW_HOT if hot else ROW), (30, 30, 30))
            self.txt(('ln', i, place, tier), self.fit(('lnf', place, tier, i), text, row[2] - row[0] - 56, 11.5),
                     row[0] + 12, (row[1] + row[3]) / 2, 11.5, INK, False, 'left', 'center')
            x_box = (row[2] - 34, row[1] + 3, row[2] - 4, row[3] - 3)
            icon_x((x_box[0] + x_box[2]) / 2, (x_box[1] + x_box[3]) / 2, a(RED, 230), 3.6, 1.8)
            self.hit(x_box, lambda x, y, i=i: self.delete_line(place, tier, region, i))
            self.hit(row, lambda x, y, i=i, text=text: self.pick_line(i, text))
        if not current:
            row = self.row(30)
            self.txt('lnnone', 'No lines yet: add one below.', row[0], row[1] + 8, 11.5, MUTED)
        self.end_list()
        # editor
        eb = b + 14
        self.rr(l + 12, eb - 4, r - 12, eb + edit_h - 4, 12, (36, 36, 36), (30, 30, 30))
        self.extra_bufs = ()
        self.field((l + 24, eb + 76, r - 24, eb + 112), self.line_buf,
                   'A line, e.g. [embarrassed 0.7] Don\'t stare, sensei…', 'linebuf')
        half = (r - l - 48 - 8) / 2
        self.button((l + 24, eb + 30, l + 24 + half, eb + 66), 'Save changes' if self.edit_line is not None else 'Add line',
                    lambda: self.save_line(place, tier, region), True)
        self.button((l + 32 + half, eb + 30, r - 24, eb + 66), 'Try it',
                    lambda: self.try_line(self.line_buf.lines[0] or (current[self.edit_line] if self.edit_line is not None else '')))
        self.txt('lhelp', '[emotion 0..1] at the start of a line sets her face and voice tone.', l + 24, eb + 12, 9.5, MUTED)

    def _pick(self, d):
        self.place_i += d
        self.tier_i = 0
        self.edit_line = None
        self.line_buf.set('')

    def _pick_tier(self, d, n):
        self.tier_i = (self.tier_i + d) % n
        self.edit_line = None
        self.line_buf.set('')

    def pick_line(self, i, text):
        self.edit_line = i
        self.line_buf.set(text)
        self.line_buf.col = len(text)
        self.focus_buf = self.line_buf
        for o in (self.anim_filter, self.clip_name, self.json):
            o.focus = False
        self.line_buf.focus = True

    def _store_lines(self, place, tier, region, new):
        if region is not None:
            region['lines'] = new
            self.save_regions()
            return
        mine = pack.user_overrides(self.cid + '.lines')
        if tier == 'spam':
            mine.setdefault('SPAM', {})[place] = new
        else:
            mine.setdefault('LINES', {}).setdefault(place, {})[str(tier)] = new
        sd.save_lines(self.cid, mine)
        self.win.reload_config()

    def _current_lines(self, place, tier, region):
        lines = pack.current().lines
        if region is not None:
            return list(region.get('lines') or [])
        return list(lines['SPAM'].get(place, [])) if tier == 'spam' else list(lines['LINES'][place][int(tier)])

    def save_line(self, place, tier, region):
        text = self.line_buf.lines[0].strip()
        if not text:
            return
        cur = self._current_lines(place, tier, region)
        if self.edit_line is not None and self.edit_line < len(cur):
            cur[self.edit_line] = text
        else:
            cur.append(text)
        self._store_lines(place, tier, region, cur)
        self.edit_line = None
        self.line_buf.set('')
        self.toast('Saved.')

    def delete_line(self, place, tier, region, i):
        cur = self._current_lines(place, tier, region)
        if len(cur) <= 1 and region is None:
            self.toast('Keep at least one line here (she would have nothing to say).')
            return
        del cur[i]
        self._store_lines(place, tier, region, cur)
        self.edit_line = None
        self.line_buf.set('')

    def try_line(self, text):
        if text:
            self.win.touch_line(text)

    # ------------------------------------------------------------------ Animations tab

    def _tab_animations(self):
        l, b, r, t = self.panel
        anims = self.model.skel.data.animations
        names = sorted(anims)
        top = t - 16
        self.extra_bufs = ()
        self.field((l + 18, top - 34, r - 18, top), self.anim_filter, 'Search animations…', 'afilter')
        flt = self.anim_filter.lines[0].lower().strip()
        shown = [n for n in names if flt in n.lower()]
        top -= 42
        build_h = 214
        self.begin_list('anims', (l, b + build_h + 8, r, top))
        self.txt('acount', f'{len(shown)} animations  ·  play to preview, plus to add to the clip', l + 18,
                 self.list_y - 14, 10, MUTED)
        self.list_y -= 24
        for n in shown:
            row = self.row(30, 3)
            if row[1] > self.list_rect[3] or row[3] < self.list_rect[1]:
                continue
            hot = inside(self.mx, self.my, row) and self.panel_visible(row)
            self.rr(*row, 8, ROW_HOT if hot else ROW, LINE)
            self.txt(('an', n), self.fit(('anf', n), n, row[2] - row[0] - 130, 11.5), row[0] + 12,
                     (row[1] + row[3]) / 2, 11.5, INK, False, 'left', 'center')
            self.txt(('and', n), f'{anims[n].duration:.2f}s', row[2] - 100, (row[1] + row[3]) / 2, 9.5, MUTED, False, 'right',
                     'center')
            for x0, glyph, cb in ((row[2] - 90, 'play', lambda n=n: self.win.ctrl.play_clip([n])),
                                  (row[2] - 52, 'plus', lambda n=n: self.clip.append(n))):
                box = (x0, row[1] + 3, x0 + 34, row[3] - 3)
                bot = inside(self.mx, self.my, box) and self.panel_visible(box)
                self.rr(*box, 5, FIELD_HOT if bot else FIELD)
                c = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
                (icon_play if glyph == 'play' else icon_plus)(c[0] + (1 if glyph == 'play' else 0), c[1], (236, 236, 236))
                self.hit(box, lambda x, y, cb=cb: cb())
        self.end_list()
        # clip builder
        eb = b + 10
        self.rr(l + 12, eb, r - 12, eb + build_h, 12, (36, 36, 36), (30, 30, 30))
        self.txt('cb1', 'CLIP BUILDER', l + 26, eb + build_h - 20, 9.5, MUTED, True)
        x, y = l + 26, eb + build_h - 56
        if not self.clip:
            self.txt('cb2', 'Add animations with +; they play in order.', l + 26, y + 10, 10.5, MUTED)
        for i, n in enumerate(self.clip):
            label = self.fit(('cbn', i, n), n, 150, 10.5, True)
            probe = self.txt(('cbc', i), label, x + 10, y + 12, 10.5, INK, True, 'left', 'center')
            wd = probe.content_width + 44
            if x + wd > r - 26:
                x, y = l + 26, y - 34
                probe = self.txt(('cbc', i), label, x + 10, y + 12, 10.5, INK, True, 'left', 'center')
            self.rr(x, y, x + wd, y + 26, 6, FIELD)
            probe.draw()
            icon_x(x + wd - 14, y + 13, a(RED, 240), 3.4, 1.8)
            self.hit((x + wd - 26, y, x + wd, y + 26), lambda xx, yy, i=i: self.clip.pop(i))
            x += wd + 6
        self.extra_bufs = (self.clip_name,)
        self.field((l + 26, eb + 52, r - 26, eb + 86), self.clip_name, 'Clip name (to save it)', 'clipname')
        third = (r - l - 52 - 16) / 3
        self.button((l + 26, eb + 12, l + 26 + third, eb + 46), 'Play', lambda: self._play_clip(self.clip), True)
        self.button((l + 34 + third, eb + 12, l + 34 + 2 * third, eb + 46), 'Save clip', self.save_clip)
        self.button((l + 42 + 2 * third, eb + 12, r - 26, eb + 46), 'Clear', lambda: self.clip.clear())
        # saved clips are listed in the scroll list's header area: a compact strip above the builder
        clips = pack.current().cfg.get('clips') or {}
        if clips:
            y = eb + build_h + 12
            self.txt('scl', 'Saved:', l + 18, y + 6, 10, MUTED, True)
            x = l + 62
            for name in sorted(clips):
                label = self.fit(('scn', name), name, 110, 10.5, True)
                probe = self.txt(('scc', name), label, x + 10, y + 7, 10.5, TEXT, False, 'left', 'center')
                wd = probe.content_width + 46
                self.rr(x, y - 6, x + wd, y + 20, 6, FIELD)
                probe.draw()
                self.hit((x, y - 6, x + wd - 24, y + 20), lambda xx, yy, n=name: self._load_clip(n))
                icon_x(x + wd - 14, y + 7, a(RED, 240), 3.4, 1.8)
                self.hit((x + wd - 26, y - 6, x + wd, y + 20), lambda xx, yy, n=name: self.delete_clip(n))
                x += wd + 6
                if x > r - 80:
                    break

    def _play_clip(self, names):
        if not names or self.win.ctrl.play_clip(names) == 0:
            self.toast('Nothing to play yet.')

    def _load_clip(self, name):
        self.clip = list(pack.current().cfg['clips'][name])
        self.clip_name.set(name)
        self._play_clip(self.clip)

    def save_clip(self):
        name = self.clip_name.lines[0].strip()
        if not name or not self.clip:
            self.toast('Give the clip a name and add at least one animation.')
            return
        clips = dict(pack.current().cfg.get('clips') or {})
        clips[name] = list(self.clip)
        pack.current().cfg['clips'] = clips
        sd.save_list_override(self.cid, 'clips', clips)
        self.win.overrides_seen = self.win._override_stamp()
        self.toast(f'Saved clip "{name}". Assign it to an area in Visual.')

    def delete_clip(self, name):
        clips = dict(pack.current().cfg.get('clips') or {})
        clips.pop(name, None)
        pack.current().cfg['clips'] = clips
        sd.save_list_override(self.cid, 'clips', clips)
        self.win.overrides_seen = self.win._override_stamp()

    # ------------------------------------------------------------------ Tuning tab

    def _tab_tuning(self):
        l, b, r, t = self.panel
        cfg = pack.current().cfg
        sections = [s for s in sd.SECTIONS if isinstance(cfg.get(s[0]), dict)]
        self.tune_section %= len(sections)
        key, title = sections[self.tune_section]
        top = t - 16
        self.stepper((l + 18, top - 34, r - 18, top), 'Section', title,
                     lambda: setattr(self, 'tune_section', self.tune_section - 1),
                     lambda: setattr(self, 'tune_section', self.tune_section + 1), 'tune')
        top -= 44
        plist = sd.params(cfg, key)
        self.begin_list('tune:' + key, (l, b + 56, r, top))
        group = None
        for p in plist:
            if p.group != group:
                group = p.group
                mates = [q for q in plist if q.group == group]
                if len(mates) > 1 and not all(q.label.startswith(group) for q in mates):
                    self.heading(group, ('g', key, group))
            row = self.row(46 if p.note else 34, 3)
            if row[1] > self.list_rect[3] or row[3] < self.list_rect[1]:
                continue
            over = sd.is_overridden(self.cid, p.path)
            tag = '  ↻' if p.restart else ''
            if p.kind == 'bool':
                self.toggle(row, p.label, p.note, bool(p.value), ('tg', p.path),
                            lambda v, p=p: self.commit(p.path, v))
                continue
            self.slider(row, p.label + (' (restart)' if p.restart else ''), p.note, p.value, p.lo, p.hi, p.step,
                        ('tn', p.path), lambda v, p=p: self.commit(p.path, v),
                        '%d' if p.kind == 'int' else '%.4g', (lambda p=p: self.reset(p.path)) if over else None)
        self.end_list()
        row = (l + 18, b + 12, r - 18, b + 46)
        self.button(row, f'Reset “{title}” to the default', lambda: self.reset((key,)), danger=True)

    # ------------------------------------------------------------------ JSON tab

    def load_json(self):
        if self.json_mode == 'overrides':
            data = pack.user_overrides(self.cid)
            self.json.set(json.dumps(data, ensure_ascii=False, indent=1) if data else '{\n \n}')
        else:
            with open(os.path.join(paths.CHARACTERS, self.cid, 'character.json'), encoding='utf-8') as f:
                self.json.set(f.read().rstrip('\n'))
        self.json_error = ''
        self.json_dirty = False

    def apply_json(self):
        text = self.json.text
        try:
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError('the top level must be an object { ... }')
        except ValueError as e:
            self.json_error = str(e)
            row = getattr(e, 'lineno', None)
            if row:
                self.json.row, self.json.col = min(row - 1, len(self.json.lines) - 1), 0
            self.toast('Not valid JSON: ' + self.json_error)
            return
        try:
            if self.json_mode == 'overrides':
                pack.save_overrides(self.cid, data)
            else:
                path = os.path.join(paths.CHARACTERS, self.cid, 'character.json')
                if not self.json_backup_done:
                    with open(path, 'rb') as f:
                        raw = f.read()
                    safe_io.write_bytes(path + '.bak', raw)
                    self.json_backup_done = True
                safe_io.write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + '\n')
            self.win.reload_config()
        except Exception as e:
            self.json_error = f'{type(e).__name__}: {e}'
            self.toast('Could not apply: ' + self.json_error)
            return
        self.json_error = ''
        self.json_dirty = False
        self.toast('Applied. Live in both windows.' if self.json_mode == 'overrides' else
                   'character.json saved (a .bak copy was kept) and applied.')

    def _tab_json(self):
        l, b, r, t = self.panel
        top = t - 14
        half = (r - l - 36 - 8) / 2
        for i, (key, label) in enumerate((('overrides', 'My tweaks'), ('full', 'character.json'))):
            box = (l + 18 + i * (half + 8), top - 34, l + 18 + i * (half + 8) + half, top)
            on = self.json_mode == key
            self.rr(*box, 6, BLUE if on else FIELD)
            self.txt(('jm', key), label, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, 12, (255, 255, 255) if on else TEXT,
                     False, 'center', 'center')
            self.hit(box, lambda x, y, k=key: self._json_mode(k))
        top -= 46
        note = ('Only what you changed. Same shape as character.json; deleting a key resets it.'
                if self.json_mode == 'overrides' else
                'The shipped file. A .bak copy is kept the first time you save. Restart for rig or voice changes.')
        self.txt('jnote', self.fit('jnote', note, r - l - 36, 10), l + 18, top - 8, 10, MUTED)
        top -= 22
        ed = (l + 12, b + 96, r - 12, top)
        self.rr(*ed, 6, FIELD_IN, BLUE_HOT if self.json.focus else (60, 60, 60), 1.6 if self.json.focus else 1.0)
        gutter = 40
        rows = int((ed[3] - ed[1] - 12) / 17.5)
        jb = self.json
        jb.top = min(max(jb.top, jb.row - rows + 1), max(jb.row, 0)) if jb.row < jb.top or jb.row >= jb.top + rows else jb.top
        jb.top = max(0, min(jb.top, max(len(jb.lines) - rows, 0)))
        self.win.ctx.scissor = (int(ed[0]), int(ed[1]), int(ed[2] - ed[0]), int(ed[3] - ed[1]))
        for k in range(rows):
            i = jb.top + k
            if i >= len(jb.lines):
                break
            y = ed[3] - 14 - k * 17.5
            if i == jb.row:
                arcade.draw_lrbt_rectangle_filled(ed[0] + gutter, ed[2] - 2, y - 8, y + 8.5, a(accent(), 18))
            self.txt(('jn', k), str(i + 1), ed[0] + gutter - 8, y, 10, a(MUTED, 150), False, 'right', 'center', FONT_MONO)
            line = jb.lines[i]
            self.txt(('jl', k), line[:int((ed[2] - ed[0] - gutter - 12) / 7.4)], ed[0] + gutter + 6, y, 12.2,
                     RED if (self.json_error and i == jb.row) else INK, False, 'left', 'center', FONT_MONO)
        if jb.focus and int((time.perf_counter() - self.t0) * 2) % 2 == 0 and jb.top <= jb.row < jb.top + rows:
            y = ed[3] - 14 - (jb.row - jb.top) * 17.5
            cx = ed[0] + gutter + 6 + jb.col * 7.32
            arcade.draw_line(cx, y - 8, cx, y + 8, accent(), 1.6)
        self.win.ctx.scissor = None

        def click(x, y):
            self.json.focus = True
            self.focus_buf = self.json
            for o in (self.anim_filter, self.clip_name, self.line_buf):
                o.focus = False
            k = int((ed[3] - 6 - y) / 17.5)
            self.json.row = min(max(self.json.top + k, 0), len(self.json.lines) - 1)
            self.json.col = min(max(int(round((x - ed[0] - gutter - 6) / 7.32)), 0), len(self.json.lines[self.json.row]))
            self.json.sel_all = False
        self.hit(ed, click, 'text')
        msg = self.json_error or ('Unsaved changes' if self.json_dirty else 'In sync')
        self.txt('jst', self.fit('jst', msg, r - l - 36, 10.5), l + 18, b + 78, 10.5, RED if self.json_error else MUTED, True)
        half = (r - l - 36 - 8) / 2
        self.button((l + 18, b + 24, l + 18 + half, b + 62), 'Apply  ⌘S', self.apply_json, True)
        self.button((l + 26 + half, b + 24, r - 18, b + 62), 'Revert', self.load_json)

    def _json_mode(self, key):
        self.json_mode = key
        self.load_json()

    # ------------------------------------------------------------------ input

    def on_mouse_motion(self, x, y):
        self.mx, self.my = x, y
        cur = None
        for rect, cb, cursor in reversed(self.hits):
            if inside(x, y, rect):
                cur = cursor
                break
        if cur != self.cursor:
            self.cursor = cur
            try:
                self.win.set_mouse_cursor(self.win.get_system_mouse_cursor(
                    {'hand': 'hand', 'text': 'text'}.get(cur, 'default')))
            except Exception:
                pass

    def on_mouse_press(self, x, y, button):
        self.mx, self.my = x, y
        if button != arcade.MOUSE_BUTTON_LEFT:
            return False
        w, h = self.win.get_size()
        # clicks on the strip or the panel never reach her; a click outside a text field leaves it
        in_ui = (y >= h - TAB_H or x >= self.panel[0] or (self.header_rect is not None and inside(x, y, self.header_rect))
                 or (self.back_rect is not None and inside(x, y, self.back_rect))
                 or (self.tab == 'Pose' and any(inside(x, y, rc) for rc in self.pose_ui_rects)))
        if in_ui:
            clicked_buf = False
            for rect, cb, cursor in reversed(self.hits):
                if inside(x, y, rect):
                    r = cb(x, y)
                    clicked_buf = cursor == 'text'
                    if r:
                        pass
                    break
            if not clicked_buf:
                self.form_blur()
                for o in (self.anim_filter, self.clip_name, self.line_buf, self.json) + tuple(self.extra_bufs):
                    o.focus = False
                self.focus_buf = None
            return True
        self.form_blur()
        for o in (self.anim_filter, self.clip_name, self.line_buf, self.json) + tuple(self.extra_bufs):
            o.focus = False
        self.focus_buf = None
        return self._scene_press(x, y)

    def on_mouse_drag(self, x, y):
        self.mx, self.my = x, y
        d = self.drag
        if not d:
            return False
        if d['kind'] == 'slider':
            self._slide(x)
            return True
        if d['kind'] == 'pbone':
            self.pose_drag_bone(d, x, y)
            return True
        if d['kind'] in ('pscrub', 'pkey'):
            self.pose_drag_other(d, x, y)
            return True
        sid = d['shape']
        s = next((q for q in self.shapes() if q['id'] == sid), None)
        if s is None:
            return True
        if d['kind'] == 'move':
            lx, ly = self.to_local(s['bone'], x, y)
            self._set_circle(sid, x=lx + d['dx'], y=ly + d['dy'])
        else:
            lx, ly = self.to_local(s['bone'], x, y)
            cx, cy, _ = self._circle_values(sid)
            self._set_circle(sid, r=max(8.0, math.hypot(lx - cx, ly - cy)))
        return True

    def on_mouse_release(self, x, y):
        d, self.drag = self.drag, None
        if not d:
            return False
        if d['kind'] == 'slider':
            d['commit'](d['value'])
        elif d['kind'] in ('pbone', 'pscrub', 'pkey'):
            pass
        else:
            self._set_circle(d['shape'], save=True)
            if d['shape'][0] == 'chest':
                self.win.overrides_seen = self.win._override_stamp()
        return True

    def on_mouse_scroll(self, x, y, sy):
        if x >= self.panel[0] and y < self.panel[3]:
            cur = self._active_list()
            if cur:
                content, view = self.extent.get(cur, (1e9, 0.0))
                most = max(content - view, 0.0) if view else 1e9
                tgt = self.scroll_to.get(cur, self.scroll.get(cur, 0.0)) - sy * 30      # (a trackpad sends small steps)
                self.scroll_to[cur] = min(max(tgt, 0.0), most)
            if self.tab == 'JSON' and self.json.focus or (self.tab == 'JSON' and x >= self.panel[0]):
                self.json.top = max(0, min(self.json.top - int(sy * 3), max(len(self.json.lines) - 10, 0)))
            return True
        return False

    def _active_list(self):
        return {'Visual': 'visual', 'Reactions': 'lines', 'Animations': 'anims', 'Pose': 'pose', 'Mind': 'mind',
                'Voice': 'voice', 'App': 'app', 'States': 'states'}.get(self.tab) or (
            'tune:' + [s for s in sd.SECTIONS if isinstance(pack.current().cfg.get(s[0]), dict)][
                self.tune_section % len([s for s in sd.SECTIONS if isinstance(pack.current().cfg.get(s[0]), dict)])][0]
            if self.tab == 'Tuning' else None)

    def on_text(self, text):
        buf = self.focus_buf
        if buf is None or not buf.focus:
            return
        if text in ('\r', '\n'):
            if buf.multi:
                buf.insert('\n')
                self.json_dirty = True
            else:
                self._enter(buf)
            return
        buf.insert(text)
        if buf is self.json:
            self.json_dirty = True

    def _enter(self, buf):
        if self.form_enter(buf):
            return
        if buf is self.line_buf:
            places = self.places()
            place = places[self.place_i % len(places)]
            region = next((q for q in self.regions() if q['id'] == place), None)
            tier = None
            if region is None:
                tiers = sorted(pack.current().lines['LINES'][place]) + ['spam']
                tier = tiers[self.tier_i % len(tiers)]
            self.save_line(place, tier, region)
        elif buf is self.clip_name:
            self.save_clip()
        else:
            buf.focus = False
            self.focus_buf = None

    def on_text_motion(self, motion):
        buf = self.focus_buf
        if buf is None or not buf.focus:
            return
        if isinstance(buf, self.FBuf) and motion in (pyglet.window.key.MOTION_UP, pyglet.window.key.MOTION_DOWN):
            step = buf.cpl if motion == pyglet.window.key.MOTION_DOWN else -buf.cpl      # a wrapped paragraph: one line
            buf.col = min(max(buf.col + step, 0), len(buf.lines[0]))
            return
        buf.motion(motion)
        if buf is self.json:
            self.json_dirty = True

    def on_key_press(self, key, modifiers):
        K = arcade.key
        cmd = bool(modifiers & (K.MOD_COMMAND | K.MOD_CTRL))
        buf = self.focus_buf
        if cmd and key == K.S and self.tab == 'JSON':
            self.apply_json()
            return True
        if self.tab == 'Pose' and self.pose_key_press(key, cmd, bool(modifiers & K.MOD_SHIFT)):
            return True
        if cmd and key in (K.Z, K.Y) and not (buf is not None and buf.focus):      # undo / redo of everything saved
            if key == K.Y or modifiers & K.MOD_SHIFT:
                self.hist_redo()
            else:
                self.hist_undo()
            return True
        if buf is not None and buf.focus:
            if key == K.ESCAPE:
                buf.focus = False
                self.focus_buf = None
                return True
            if cmd and key == K.V:
                buf.insert(clipboard_get())
                if buf is self.json:
                    self.json_dirty = True
                return True
            if cmd and key == K.A:
                buf.sel_all = True
                return True
            if cmd and key in (K.C, K.X):
                clipboard_set(buf.text if buf.sel_all or not buf.multi else buf.lines[buf.row])
                if key == K.X and buf.sel_all:
                    buf.motion(pyglet.window.key.MOTION_BACKSPACE)
                return True
            if key == K.TAB and buf.multi:
                buf.insert('  ')
                self.json_dirty = True
                return True
            return True                              # typing: no window shortcuts
        return False


class _Settings(dict):
    """The Viewer asks for settings by name (touch, speak, ...): anything not set is off."""

    def __init__(self, **kw):
        super().__init__(kw)

    def __missing__(self, key):
        return False


def launch(character=None):
    """Open the Studio window as its own process (Settings > Open Studio). One at a time."""
    global _proc
    if _proc is not None and _proc.poll() is None:
        return _proc
    cmd = [sys.executable, os.path.join(paths.GAME, 'run.py'), '--studio', '--no-voice', '--no-llm-autoload',
           '--character', character or pack.current().id]
    _proc = subprocess.Popen(cmd, cwd=paths.GAME)
    return _proc


_proc = None


from engine.app import (studio_pose as _studio_pose, studio_forms as _studio_forms,  # noqa: E402
                        studio_states as _studio_states, studio_history as _studio_history)
_studio_pose.install(StudioUI, sys.modules[__name__])
_studio_forms.install(StudioUI, sys.modules[__name__])
_studio_states.install(StudioUI, sys.modules[__name__])
_studio_history.install(StudioUI, sys.modules[__name__])
