"""Docks: small apps that belong to a character, in a glass panel that slides in from the right.

A character lists hers in character.json "docks" (an outfit inherits them through "extends"):

    "docks": [{"type": "messenger", "title": "MomoTalk", "icon": "chat", "hint": "...", "style": {"header": "#F78FA7", ...}}]

The engine ships the dock TYPES (this file); a character's package only fills them in with JSON: titles, colours, lines.
So a package from the character repo (CPM, JSON only) never brings code to anyone's computer, and a new kind of dock is
added here, reviewed like the rest of the engine.

Types:
  ledger     a small expense book (Yuuka: Seminar's treasurer): you write down what you spent, it adds up the month against a
             budget, and she comments on each entry with one of her package's own lines, in her own voice. Kept in
             data/docks/<id>.json (the dock's "id", so her outfits share one book).
  messenger  a phone messenger with her (Blue Archive's MomoTalk for Yuuka): the same conversation as the chat, but what is
             typed here is a text message: she texts back in short bubbles and does not say it out loud (main.send channel 'text').
"""
import json
import math
import os
import random
import re
import time

import arcade
import pyglet

ICONS = ('chat', 'note', 'ledger', 'star')
BOLD = ('Rounded Mplus 1c Bold',)                    # the bold font file registers as its own family (weight='bold' alone gets Regular)
MAX_DOCKS = 4


def _U():
    from engine.app import ui
    return ui


def hex_color(value, default):
    color = _U().parse_hex_color(value) if isinstance(value, str) else None
    return color or default


def avatar_texture(path, px):
    """A round picture of her face from her thumbnail (the upper middle of it), px pixels across, or None."""
    from PIL import Image, ImageDraw
    try:
        img = Image.open(path).convert('RGBA')
    except (OSError, ValueError):
        return None
    side = min(img.width, img.height)
    x0 = (img.width - side) // 2
    img = img.crop((x0, 0, x0 + side, side)).resize((px, px), Image.LANCZOS)
    ss = 4
    mask = Image.new('L', (px * ss, px * ss), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, px * ss - 1, px * ss - 1), fill=255)
    img.putalpha(mask.resize((px, px), Image.LANCZOS))
    return arcade.Texture(img, hash='avatar:%s:%d' % (path, px))


def her_lines(message):
    """Her message as chat bubbles: one per line she wrote ([emotion level] 日本語 ⟨⟩ English -> 日本語)."""
    raw = message.get('raw') or ''
    out = []
    for line in raw.splitlines():
        body = _U().TAG.sub('', line, count=1) if hasattr(_U(), 'TAG') else line
        body = body.split('⟨⟩')[0].strip()
        if body:
            out.append(body)
    return out or [message.get('text', '')]


class Dock:
    """One dock: drawn into the panel's rectangle each frame. A type reads only its own JSON (cfg)."""
    kind = ''

    def __init__(self, ui, cfg, index):
        self.ui, self.cfg, self.index = ui, cfg, index
        self.id = '%s:%d' % (self.kind, index)
        title = cfg.get('title')
        self.title = title.strip()[:24] if isinstance(title, str) and title.strip() else self.kind.title()
        self.icon = cfg.get('icon') if cfg.get('icon') in ICONS else 'chat'

    fields = ()                                      # (hit name, TextField) pairs

    def draw(self, L, Lst, rect, p):
        pass

    def click(self, name):
        for hit, f in self.fields:
            if name == hit:
                self.unfocus(hit)
                f.focus, f.t0 = True, time.perf_counter()
                return True
        return False

    def field(self):
        return next((f for _h, f in self.fields if f.focus), None)

    def unfocus(self, keep=None):
        for hit, f in self.fields:
            if hit != keep:
                f.focus = False

    def focus_first(self):
        if self.fields and self.field() is None:
            f = self.fields[0][1]
            f.focus, f.t0 = True, time.perf_counter()

    def enter(self):
        pass

    def scroll(self, sy):
        pass

    def header(self, L, rect, p, color, ink):
        """The dock's title band with its close button; returns the y under it."""
        U = _U()
        ui = self.ui
        l, b, r, t = rect
        al = 255 * p
        hh = 46
        L.fill(U.rounded(l, t - hh, r, t, 18), U.a(color, al))
        L.fill([(l, t - hh), (r, t - hh), (r, t - hh + 18), (l, t - hh + 18)], U.a(color, al))
        L.text(ui.head(('dock-title', self.id), self.title, 15, ink), l + 18, t - hh / 2 - 6, p)
        cx = (r - 30, t - hh / 2)
        hot = ui.hover == 'dock:close'
        L.fill(U.circle(*cx, 13, 24), U.a((255, 255, 255), 70 if hot else 36))
        for sx in (-1, 1):
            L.line(cx[0] - 4.5, cx[1] - 4.5 * sx, cx[0] + 4.5, cx[1] + 4.5 * sx, U.a(ink, al), 1.8)
        ui.hit((cx[0] - 15, cx[1] - 15, cx[0] + 15, cx[1] + 15), 'dock:close')
        return t - hh


class Messenger(Dock):
    """Laid out like Blue Archive's MomoTalk (the game's own tutorial screen): a pink title bar with the logo, her row from the
    student list (round picture, name in bold, her last line, a red unread badge), a white chat pane where each run of her
    messages starts with her picture and name and slate bubbles with a small tail, Sensei's blue bubbles on the right, and the
    game's "Reply" box at the bottom, here with a field to type in. Colours: style keys (defaults = the game's)."""
    kind = 'messenger'
    R = 12                                           # the window's corner radius

    def __init__(self, ui, cfg, index):
        super().__init__(ui, cfg, index)
        U = _U()
        st = cfg.get('style') if isinstance(cfg.get('style'), dict) else {}
        c = lambda k, d: hex_color(st.get(k), d)
        self.c_header = c('header', (252, 150, 171))
        self.c_header_text = c('header_text', (255, 255, 255))
        self.c_back = c('background', (255, 255, 255))
        self.c_list = c('list', (243, 247, 248))
        self.c_row = c('list_active', (225, 231, 236))
        self.c_name = c('name', (42, 50, 62))
        self.c_grey = c('muted', (135, 146, 158))
        self.c_her = c('her_bubble', (76, 91, 111))
        self.c_her_text = c('her_text', (255, 255, 255))
        self.c_me = c('my_bubble', (74, 138, 198))
        self.c_me_text = c('my_text', (255, 255, 255))
        self.c_badge = c('badge', (255, 66, 22))
        self.c_reply = c('reply', (226, 237, 241))
        self.c_reply_line = c('reply_border', (205, 211, 220))
        self.c_stripe = c('reply_stripe', (52, 147, 249))
        self.c_field_line = c('field_border', (220, 229, 236))
        self.c_focus = c('focus', (255, 179, 66))
        empty = cfg.get('empty')
        self.empty = empty.strip()[:120] if isinstance(empty, str) and empty.strip() else 'Send her a message.'
        reply = cfg.get('reply_title')
        self.reply_title = reply.strip()[:20] if isinstance(reply, str) and reply.strip() else 'Reply'
        self.input = U.TextField(ui, 12, cfg.get('placeholder') if isinstance(cfg.get('placeholder'), str) else 'Message')
        self.fields = (('dock:field', self.input),)
        self.scroll_y = 0.0
        self.content_h = 0.0
        self.area = (0, 0, 0, 0)
        self._wrap = {}
        self._avatar = {}
        self.seen = None                             # messages already seen in the open dock (the unread badge counts the rest)
        self.last_draw = 0.0
        self.opened = 0.0

    # -- pieces
    def bold(self, key, text, size, color, **kw):
        """The game's heavy type (logo, names, badge): the body font in bold, not the app's rounded display face."""
        U = _U()
        return self.ui.tx(key, text, size, color, BOLD + tuple(U.BODY), 'bold', **kw)

    def avatar(self, px):
        from engine import pack
        cur = pack.current()
        key = (cur.id, px)
        path = cur.cfg.get('thumbnail')
        if key not in self._avatar or (self._avatar[key] is None and path and os.path.exists(path)):   # (rendered since)
            self._avatar = {k: v for k, v in self._avatar.items() if k[0] == cur.id}
            self._avatar[key] = avatar_texture(path, px) if path and os.path.exists(path) else None
        return self._avatar[key]

    def _bubble_text(self, key, text, color, width, size=12.0):
        """A wrapped Txt (cached by key + text + width): kinsoku wrap as in the chats drawer."""
        U = _U()
        ui = self.ui
        ck = (key, text, int(width), round(ui.k, 2), size)
        hit = self._wrap.get(ck)
        if hit is None:
            font = pyglet.font.load(U.BODY, size * ui.k * U.ui_params.get('font_scale'), weight='normal')
            cache = {}

            def advance(token):
                if token not in cache:
                    glyphs, _ = font.get_glyphs(token)
                    cache[token] = sum(g.advance for g in glyphs)
                return cache[token]
            wrapped = U.kinsoku_wrap(text, advance, width * ui.k)
            txt = ui.tx(('dock', ck), wrapped, size, color, width=width, anchor_y='top')
            txt.set(wrapped)
            hit = self._wrap[ck] = txt
            if len(self._wrap) > 300:
                self._wrap.clear()
        return hit

    def _rows(self, width):
        """The thread as rows, oldest first: ('her'|'me', [Txt...], english Txt or None, first of a run?, height)."""
        ui = self.ui
        conv = ui.cur
        msgs = conv['messages'] if conv else []
        mode = ui.settings.get('subtitles', 'English')
        maxw = max(60.0, width * 0.8)
        rows = []
        prev = None
        for m in msgs[-60:]:
            mine = m['who'] == 'you'
            if mine:
                texts, english = [m['text']], ''
            else:
                texts = her_lines(m)
                english = m.get('english', '')
                if mode == 'English' and english:
                    texts, english = [english], ''
                elif mode != 'Both':
                    english = ''
            bubbles = [self._bubble_text(('b', id(m), i), t, self.c_me_text if mine else self.c_her_text, maxw - 22)
                       for i, t in enumerate(texts) if t]
            en = self._bubble_text(('en', id(m)), english, self.c_grey, maxw - 6, 10.5) if english else None
            who = 'me' if mine else 'her'
            first = prev != who
            h = sum(b.h() + 14 + 5 for b in bubbles) + (en.h() + 6 if en else 0) + (20 if first and not mine else 0)
            rows.append((who, bubbles, en, first, h))
            prev = who
        return rows

    def _last_line(self, msgs):
        for m in reversed(msgs):
            if m['who'] != 'you':
                lines = her_lines(m)
                return lines[-1] if lines else ''
        return ''

    # -- frame
    def draw(self, L, Lst, rect, p):
        U = _U()
        ui = self.ui
        from engine import pack
        l, b, r, t = rect
        al = 255 * p
        R = self.R
        now = time.perf_counter()
        if now - self.last_draw > 0.5:
            self.opened = now
        self.last_draw = now
        conv = ui.cur
        msgs = conv['messages'] if conv else []
        if self.seen is None or self.seen > len(msgs):
            self.seen = len(msgs)
        unread = sum(1 for m in msgs[self.seen:] if m['who'] != 'you')
        if now - self.opened > 1.6:
            self.seen = len(msgs)
        cfg = pack.current().cfg
        card = cfg.get('card') if isinstance(cfg.get('card'), dict) else {}
        name = card.get('display_name') or cfg.get('name') or 'Her'

        # title bar: the logo (a person in a speech bubble, the name in heavy type) and a thin close cross
        hh = 50
        gel = ui.gel is not None                     # GelUI on (glass setting on, not Eco mode): MomoTalk's pieces are glass
        if gel:
            L.glass(l + 7, t - hh + 1, r - 7, t - 5, 18, tint=self.c_header + (1.0,), alpha=p, edge=10.0, refract=8.0,
                    frost=0.3, shadow=0.26, spread=10.0, drop=4.0, adapt=0.0, rim=1.1, spec=0.8, inner=0.10)
            L.fill(U.rounded(l + 9, t - hh + 3, r - 9, t - 7, 16), U.a(self.c_header, al * 0.55))   # (MomoTalk pink, not frost)
        else:
            L.fill(U.rounded(l, t - hh, r, t, R), U.a(self.c_header, al))
            L.fill([(l, t - hh), (r, t - hh), (r, t - hh + R), (l, t - hh + R)], U.a(self.c_header, al))
        ink = U.a(self.c_header_text, al)
        ix, iy = l + 28, t - hh / 2
        L.fill(U.circle(ix, iy + 1, 11.5, 28), ink)
        L.fill([(ix - 7, iy - 8), (ix - 11, iy - 14), (ix - 2, iy - 10)], ink)
        L.fill(U.circle(ix, iy + 4.5, 3.6, 18), U.a(self.c_header, al))
        L.fill(U.rounded(ix - 6.5, iy - 5, ix + 6.5, iy + 0.5, 3), U.a(self.c_header, al))
        L.text(self.bold(('dock-title', self.id), self.title, 17, self.c_header_text), ix + 18, iy - 7, p)
        cx = (r - 28, iy)
        hot = ui.hover == 'dock:close'
        w = 7.5 if hot else 6.5
        for sx in (-1, 1):
            L.line(cx[0] - w, cx[1] - w * sx, cx[0] + w, cx[1] + w * sx, ink, 2.2)
        ui.hit((cx[0] - 18, cx[1] - 18, cx[0] + 18, cx[1] + 18), 'dock:close')
        y = t - hh

        # her row in the student list
        lh = 70
        row = (l + 10, y - lh + 8, r - 10, y - 8)
        if gel:
            L.glass(*row, 14, tint=(255, 255, 255, 0.55), alpha=p, edge=9.0, refract=7.0, frost=0.8, shadow=0.2,
                    spread=8.0, drop=3.0, adapt=0.4)
        else:
            L.fill([(l, y - lh), (r, y - lh), (r, y), (l, y)], U.a(self.c_list, al))
            L.fill(U.rounded(*row, 6), U.a(self.c_row, al))
        av = self.avatar(max(1, round(44 * ui.k)))
        if av is not None:
            L.live(lambda av=av, x=row[0] + 8, yy=row[1] + 5: arcade.draw_texture_rect(av, arcade.LBWH(x, yy, 44, 44), alpha=int(al)))
        tx0 = row[0] + 62
        room = row[2] - tx0 - (36 if unread else 10)
        L.text(self.bold(('dock-name', name), name, 13, self.c_name), tx0, row[3] - 22, p)
        last = self._last_line(msgs) or (card.get('subtitle') or '')
        if last:
            L.text(ui.fit(('dock-last', last), last, 10.5, self.c_grey, room), tx0, row[1] + 9, p)
        if unread:
            bx = (row[2] - 30, (row[1] + row[3]) / 2 - 12, row[2] - 8, (row[1] + row[3]) / 2 + 12)
            L.fill(U.rounded(*bx, 4), U.a(self.c_badge, al))
            n = str(min(unread, 99))
            L.text(self.bold(('dock-badge', n), n, 11, (255, 255, 255), anchor_x='center'), (bx[0] + bx[2]) / 2, bx[1] + 6, p)
        if not gel:
            L.fill([(l, y - lh - 2), (r, y - lh - 2), (r, y - lh), (l, y - lh)], U.a(self.c_row, al))
        y -= lh + 2

        # the chat pane (white, the window's lower corners round; with glass, a light veil over the panel's frost)
        if gel:
            L.fill(U.rounded(l + 4, b + 2, r - 4, y - 2, R), U.a(self.c_back, al * 0.42))
        else:
            L.fill(U.rounded(l, b, r, y, R), U.a(self.c_back, al))
            L.fill([(l, y - R), (r, y - R), (r, y), (l, y)], U.a(self.c_back, al))

        # the Reply box: the game's reply card, with a field in place of the choices
        rb = (l + 12, b + 12, r - 12, b + 104)
        if gel:
            L.glass(*rb, 16, tint=self.c_reply + (0.9,), alpha=p, edge=9.0, refract=7.0, frost=0.85, shadow=0.22,
                    spread=10.0, drop=4.0, adapt=0.4)
            L.fill(U.rounded(rb[0] + 2, rb[1] + 2, rb[2] - 2, rb[3] - 2, 14), U.a(self.c_reply, al * 0.35))
        else:
            L.fill(U.rounded(*rb, 10), U.a(self.c_reply, al))
            L.outline(U.rounded(*rb, 10), U.a(self.c_reply_line, al), 1.0)
        L.fill([(rb[0] + 14, rb[3] - 30), (rb[0] + 17, rb[3] - 30), (rb[0] + 17, rb[3] - 12), (rb[0] + 14, rb[3] - 12)],
               U.a(self.c_stripe, al))
        L.text(self.bold(('dock-reply', self.reply_title), self.reply_title, 12.5, self.c_name), rb[0] + 24, rb[3] - 26, p)
        L.line(rb[0] + 14, rb[3] - 36, rb[2] - 14, rb[3] - 36, U.a(self.c_grey, al * 0.6), 1.0)
        fb = (rb[0] + 14, rb[1] + 10, rb[2] - 14, rb[1] + 48)
        if gel:
            L.glass(*fb, 14, tint=(255, 255, 255, 0.80), alpha=p, edge=7.0, refract=5.0, frost=0.9, shadow=0.18,
                    spread=6.0, drop=2.0, adapt=0.3)
            if self.input.focus:
                L.outline(U.rounded(*fb, 14), U.a(self.c_focus, al), 1.6)
        else:
            L.fill(U.rounded(fb[0], fb[1] - 2, fb[2], fb[3] - 2, 9), U.a((0, 0, 0), al * 0.10))
            L.fill(U.rounded(*fb, 9), U.a((255, 255, 255), al))
            L.outline(U.rounded(*fb, 9), U.a(self.c_focus if self.input.focus else self.c_field_line, al), 1.6)
        can = bool(self.input.text.strip())
        sc = (fb[2] - 20, (fb[1] + fb[3]) / 2)
        self.input.draw(L, fb[0] + 14, fb[1], sc[0] - 18, fb[3], p)
        ui.hit((fb[0], fb[1], sc[0] - 16, fb[3]), 'dock:field', 'text')
        if gel:
            L.glass(*ui.jel('dock:send', (sc[0] - 14, sc[1] - 14, sc[0] + 14, sc[1] + 14), grow=0.08, squash=0.16), 14,
                    tint=(self.c_me + (0.88,)) if can else (255, 255, 255, 0.30), alpha=p, edge=7.0, refract=6.0, frost=0.4,
                    shadow=0.30, spread=7.0, drop=3.0, adapt=0.0, rim=1.3, spec=0.9, inner=0.14)
        else:
            L.fill(U.circle(*sc, 13, 26), U.a(self.c_me if can else self.c_reply_line, al))
        L.fill([(sc[0] - 4.5, sc[1] - 5.5), (sc[0] + 6, sc[1]), (sc[0] - 4.5, sc[1] + 5.5), (sc[0] - 2.2, sc[1])],
               U.a((255, 255, 255) if (can or not gel) else self.c_grey, al))
        ui.hit((sc[0] - 16, sc[1] - 16, sc[0] + 16, sc[1] + 16), 'dock:send')

        # the thread
        area = (l, rb[3] + 4, r, y)
        self.area = area
        Lst.begin(clip=area)
        ui.hit(area, 'dock:area', None)
        width = area[2] - area[0] - 86
        rows = self._rows(width)
        typing = bool(ui.waiting and msgs and msgs[-1].get('via') == 'text')
        total = sum(row[4] + 10 for row in rows) + (56 if typing else 0) + 18
        self.content_h = total
        view = area[3] - area[1]
        self.scroll_y = max(0.0, min(self.scroll_y, max(total - view, 0.0)))
        if not rows and not typing:                  # the game's grey notice box
            tip = self._bubble_text(('empty',), self.empty, self.c_name, area[2] - area[0] - 76, 11)
            mx, my = (area[0] + area[2]) / 2, (area[1] + area[3]) / 2
            wbox, hbox = tip.w() + 36, tip.h() + 22
            Lst.fill(U.rounded(mx - wbox / 2, my - hbox / 2, mx + wbox / 2, my + hbox / 2, 10), U.a(self.c_row, al))
            Lst.text(tip, mx - tip.w() / 2, my + hbox / 2 - 11, p)
            return
        yy = area[1] + 10 - self.scroll_y            # bottom-up: the newest message sits just above the Reply box
        x0 = area[0] + 70
        if typing:
            self._dots(Lst, x0, yy, p)
            yy += 56
        avt = self.avatar(max(1, round(46 * ui.k)))
        for who, bubbles, en, first, h in reversed(rows):
            top = yy + h
            if top < area[1] - 60 or yy > area[3] + 60:
                yy = top + 10
                continue
            cy = top
            if who == 'her':
                if first:
                    Lst.text(self.bold(('dock-nm', name), name, 11.5, self.c_name), x0 + 2, cy - 15, p)
                    if avt is not None:
                        Lst.live(lambda av=avt, x=area[0] + 14, yy=cy - 48: arcade.draw_texture_rect(av, arcade.LBWH(x, yy, 46, 46),
                                                                                                    alpha=int(al)))
                    cy -= 20
                for k, txt in enumerate(bubbles):
                    bw, bh = txt.w() + 22, txt.h() + 14
                    Lst.fill(U.rounded(x0, cy - bh, x0 + bw, cy, 8), U.a(self.c_her, al))
                    if k == 0 and first:
                        Lst.fill([(x0 + 1, cy - 8), (x0 - 7, cy - 12), (x0 + 1, cy - 16)], U.a(self.c_her, al))
                    Lst.text(txt, x0 + 11, cy - 5, p)
                    cy -= bh + 5
                if en is not None:
                    Lst.text(en, x0 + 3, cy - 1, p)
            else:
                x1 = area[2] - 20
                for k, txt in enumerate(bubbles):
                    bw, bh = txt.w() + 22, txt.h() + 14
                    Lst.fill(U.rounded(x1 - bw, cy - bh, x1, cy, 8), U.a(self.c_me, al))
                    if k == 0 and first:
                        Lst.fill([(x1 - 1, cy - 8), (x1 + 7, cy - 12), (x1 - 1, cy - 16)], U.a(self.c_me, al))
                    Lst.text(txt, x1 - bw + 11, cy - 5, p)
                    cy -= bh + 5
            yy = top + 10

    def _dots(self, L, x, y, p):
        U = _U()
        c = self.c_her
        L.fill(U.rounded(x, y, x + 58, y + 32, 10), U.a(c, 255 * p))

        def dots():
            tt = time.perf_counter()
            for i in range(3):
                al = 0.35 + 0.65 * max(0.0, math.sin(tt * 6 - i * 0.7))
                arcade.draw_circle_filled(x + 16 + i * 13, y + 16, 3.2, U.a(self.c_her_text, 255 * al * p), num_segments=14)
        L.live(dots)

    def click(self, name):
        if name == 'dock:send':
            self.enter()
            return True
        return super().click(name)

    def enter(self):
        ui = self.ui
        text = self.input.text.strip()
        if not text or not ui.chat_enabled:
            return
        self.input.set('')
        self.scroll_y = 0.0
        ui.on_send(text, 'text')

    def scroll(self, sy):
        self.scroll_y = max(0.0, min(self.scroll_y + sy * 28, max(self.content_h - (self.area[3] - self.area[1]), 0.0)))


class Ledger(Dock):
    kind = 'ledger'
    ROW = 42

    def __init__(self, ui, cfg, index):
        super().__init__(ui, cfg, index)
        U = _U()
        from engine import pack, paths
        st = cfg.get('style') if isinstance(cfg.get('style'), dict) else {}
        self.c_header = hex_color(st.get('header'), U.BLUE)
        self.c_header_text = hex_color(st.get('header_text'), (255, 255, 255))
        self.c_back = hex_color(st.get('background'), (244, 246, 249))
        cur = cfg.get('currency')
        self.currency = cur.strip()[:3] if isinstance(cur, str) and cur.strip() else ''
        try:
            self.budget = max(0, int(cfg.get('budget') or 0))
        except (TypeError, ValueError):
            self.budget = 0
        lines = cfg.get('lines') if isinstance(cfg.get('lines'), dict) else {}
        self.lines = {k: [x for x in v if isinstance(x, str) and x.strip()][:20] for k, v in lines.items() if isinstance(v, list)}
        store = re.sub(r'[^a-z0-9_-]', '', str(cfg.get('id') or pack.current().id).lower())[:40] or 'ledger'
        self.path = os.path.join(paths.DATA, 'docks', store + '.json')
        self.entries = self._load()
        self.amount = U.TextField(ui, 12, 'Amount')
        self.note = U.TextField(ui, 12, 'What for?')
        self.fields = (('dock:amount', self.amount), ('dock:note', self.note))
        hello = cfg.get('hello')
        self.said = U.strip_tags(hello) if isinstance(hello, str) else ''
        self.scroll_y = 0.0
        self.content_h = 0.0
        self.area = (0, 0, 0, 0)
        self._avatar = {}
        self._wrap = {}

    # -- the book
    def _load(self):
        try:
            with open(self.path, encoding='utf-8') as f:
                data = json.load(f)
            return [e for e in data.get('entries', []) if isinstance(e, dict) and isinstance(e.get('amount'), int)][-2000:]
        except (OSError, ValueError, AttributeError):
            return []

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path + '.tmp', 'w', encoding='utf-8') as f:
                json.dump({'entries': self.entries}, f, ensure_ascii=False, indent=1)
            os.replace(self.path + '.tmp', self.path)
        except OSError:
            self.ui.toast('The ledger could not be saved.')

    def month(self):
        now = time.localtime()
        return [e for e in self.entries if time.localtime(e.get('t', 0))[:2] == now[:2]]

    def money(self, n):
        return '%s%s' % (self.currency, '{:,}'.format(n))

    def add(self):
        U = _U()
        digits = re.sub(r'[^0-9]', '', self.amount.text.translate(str.maketrans('０１２３４５６７８９', '0123456789')))
        if not digits or int(digits) <= 0:
            self.amount.focus, self.amount.t0 = True, time.perf_counter()
            self.note.focus = False
            self.ui.toast('Type how much you spent.')
            return
        amount = min(int(digits), 10 ** 12)
        note = ' '.join(self.note.text.split())[:60] or '—'
        self.entries.append({'t': int(time.time()), 'amount': amount, 'note': note})
        self._save()
        self.amount.set('')
        self.note.set('')
        self.note.focus = False
        self.amount.focus, self.amount.t0 = True, time.perf_counter()
        self.scroll_y = 0.0
        self.comment()

    def comment(self):
        """One of her lines about the month so far (her package's "lines": fine, careful, near, over), said in her voice."""
        U = _U()
        total = sum(e['amount'] for e in self.month())
        ratio = total / self.budget if self.budget else 0.0
        key = 'over' if ratio > 1 else 'near' if ratio >= 0.85 else 'careful' if ratio >= 0.5 else 'fine'
        options = self.lines.get(key) or self.lines.get('fine') or []
        if not options:
            return
        line = random.choice(options)
        self.said = U.strip_tags(line)
        speak = getattr(self.ui.win, 'dock_line', None)
        if speak is not None:
            try:
                speak(line)
            except Exception:
                pass

    # -- frame
    def avatar(self, px):
        return Messenger.avatar(self, px)

    def draw(self, L, Lst, rect, p):
        U = _U()
        ui = self.ui
        l, b, r, t = rect
        al = 255 * p
        y = self.header(L, rect, p, self.c_header, self.c_header_text)
        L.fill([(l, b + 18), (r, b + 18), (r, y), (l, y)], U.a(self.c_back, al))
        L.fill(U.rounded(l, b, r, b + 40, 18), U.a(self.c_back, al))
        # this month
        month = self.month()
        total = sum(e['amount'] for e in month)
        box = (l + 14, y - 96, r - 14, y - 12)
        L.fill(U.rounded(*box, 14), U.a((255, 255, 255), al))
        L.text(ui.tx(('lg-m', self.id), time.strftime('%B').upper(), 8.5, U.MUTED), box[0] + 14, box[3] - 20, p)
        L.text(ui.head(('lg-total', total), self.money(total), 20, U.NAVY), box[0] + 14, box[3] - 50, p)
        if self.budget:
            ratio = total / self.budget
            col = U.RED if ratio > 1 else (194, 138, 61) if ratio >= 0.85 else self.c_header
            L.text(ui.tx(('lg-of', self.budget), 'of ' + self.money(self.budget), 10, U.MUTED, anchor_x='right'),
                   box[2] - 14, box[3] - 48, p)
            bx0, bx1, by = box[0] + 14, box[2] - 14, box[1] + 16
            L.fill(U.rounded(bx0, by - 3, bx1, by + 3, 3), U.a(U.LINE, al))
            fill = bx0 + (bx1 - bx0) * min(1.0, ratio)
            if fill > bx0 + 6:
                L.fill(U.rounded(bx0, by - 3, fill, by + 3, 3), U.a(col, al))
        y = box[1] - 12
        # a new entry
        fa = (l + 14, y - 34, l + 14 + 104, y)
        fn = (fa[2] + 8, y - 34, r - 14 - 62, y)
        add = (fn[2] + 8, y - 34, r - 14, y)
        for rr, f, hit in ((fa, self.amount, 'dock:amount'), (fn, self.note, 'dock:note')):
            L.fill(U.rounded(*rr, 12), U.a((255, 255, 255), al))
            L.outline(U.rounded(*rr, 12), U.a(self.c_header if f.focus else U.LINE, al), 1.3 if f.focus else 1.0)
            f.draw(L, rr[0] + 10, rr[1], rr[2] - 8, rr[3], p)
            ui.hit(rr, hit, 'text')
        hot = ui.hover == 'dock:add'
        L.fill(U.rounded(*add, 12), U.a(self.c_header, al * (1.0 if hot else 0.9)))
        L.text(ui.tx(('lg-add',), 'Add', 11, (255, 255, 255), anchor_x='center', anchor_y='center'),
               (add[0] + add[2]) / 2, (add[1] + add[3]) / 2 + 1, p)
        ui.hit(add, 'dock:add')
        y = fa[1] - 10
        # her comment (bottom)
        cb = b + 14
        if self.said:
            txt = Messenger._bubble_text(self, ('lg-said',), self.said, (255, 255, 255), (r - l) - 100)
            bh = txt.h() + 16
            av = self.avatar(max(1, round(36 * ui.k)))
            if av is not None:
                L.live(lambda av=av, x=l + 14, yy=cb + bh - 36: arcade.draw_texture_rect(av, arcade.LBWH(x, yy, 36, 36), alpha=int(al)))
            x0 = l + 58
            L.fill(U.rounded(x0, cb, x0 + txt.w() + 20, cb + bh, 10), U.a((76, 91, 112), al))
            L.text(txt, x0 + 10, cb + bh - 8, p)
            cb += bh + 12
        # the month's entries, newest first
        area = (l + 6, cb, r - 6, y)
        self.area = area
        Lst.begin(clip=area)
        ui.hit(area, 'dock:area', None)
        rows = list(reversed(month))
        self.content_h = len(rows) * self.ROW
        self.scroll_y = max(0.0, min(self.scroll_y, max(self.content_h - (area[3] - area[1]), 0.0)))
        if not rows:
            Lst.text(ui.tx(('lg-empty',), 'Nothing written down this month.', 10.5, U.MUTED, anchor_x='center'),
                     (area[0] + area[2]) / 2, (area[1] + area[3]) / 2, p)
        yy = area[3] + self.scroll_y
        for e in rows:
            row = (area[0] + 8, yy - self.ROW + 4, area[2] - 8, yy)
            yy -= self.ROW
            if row[3] < area[1] or row[1] > area[3]:
                continue
            key = 'dock:del:%d' % e['t']
            hot = ui.hover == key
            Lst.fill(U.rounded(*row, 10), U.a((255, 255, 255), al))
            Lst.text(ui.fit(('lg-n', e['t'], e['note']), e['note'], 11, U.NAVY, row[2] - row[0] - 120), row[0] + 12, row[3] - 17, p)
            Lst.text(ui.tx(('lg-d', e['t']), time.strftime('%b %d', time.localtime(e['t'])), 8.5, U.MUTED), row[0] + 12, row[1] + 6, p)
            if hot:
                Lst.text(ui.tx(('lg-x',), 'Remove', 10, U.RED, anchor_x='right'), row[2] - 12, (row[1] + row[3]) / 2 - 4, p)
            else:
                Lst.text(ui.tx(('lg-a', e['t'], e['amount']), self.money(e['amount']), 11.5, U.NAVY, anchor_x='right'),
                         row[2] - 12, (row[1] + row[3]) / 2 - 4, p)
            ui.hit(row, key)

    def click(self, name):
        if name == 'dock:add':
            self.add()
            return True
        if name.startswith('dock:del:'):
            t = int(name.rsplit(':', 1)[1])
            self.entries = [e for e in self.entries if e.get('t') != t]
            self._save()
            return True
        return super().click(name)

    def enter(self):
        if self.amount.focus and not self.note.text.strip():
            self.amount.focus = False
            self.note.focus, self.note.t0 = True, time.perf_counter()
            return
        self.add()

    def scroll(self, sy):
        self.scroll_y = max(0.0, min(self.scroll_y - sy * 28, max(self.content_h - (self.area[3] - self.area[1]), 0.0)))


TYPES = {'messenger': Messenger, 'ledger': Ledger}


class DockMixin:
    """The dock buttons (a column under the gear) and the panel (slides in from the right, like the chats drawer from the left)."""

    def _docks_init(self):
        self.dock_open = None
        self.dock_s, self.dock_v = 0.0, 0.0
        self._docks = (None, [])

    def docks(self):
        from engine import pack
        cur = pack.current()
        if self._docks[0] != cur.id:
            made = []
            for i, cfg in enumerate((cur.cfg.get('docks') or [])[:MAX_DOCKS]):
                kind = cfg.get('type') if isinstance(cfg, dict) else None
                if kind in TYPES:
                    made.append(TYPES[kind](self, cfg, i))
            self._docks = (cur.id, made)
            if self.dock_open is not None and all(d.id != self.dock_open for d in made):
                self.dock_open = None
        return self._docks[1]

    def open_dock(self):
        return next((d for d in self.docks() if d.id == self.dock_open), None)

    def dock_width(self):
        return self.dw_for(self.w)

    def _dock_springs(self, dt):
        self.dock_s, self.dock_v = self._spring(self.dock_s, self.dock_v, 1.0 if self.dock_open else 0.0, dt, 190.0, 15.5)

    def _dock_buttons(self):
        """One round glass button per dock, under the gear; hidden while Settings is open."""
        U = _U()
        if self.modal_p > 0.5:
            return
        L = self.layers['top']
        B = self.BTN
        for i, d in enumerate(self.docks()):
            r = (self.w - 16 - B, self.top - B - 14 - (i + 1) * (B + 10) + 10, self.w - 16, self.top - B - 14 - i * (B + 10))
            key = 'dockbtn:' + d.id
            on, hot = self.dock_open == d.id, self.hover == key
            accent = getattr(d, 'c_header', U.BLUE)
            tint = (accent[0], accent[1], accent[2], 0.30) if on else (40, 52, 88, 0.16 if hot else 0.08)
            L.glass(*self.jel(key, r, grow=0.07, squash=0.14), 15, tint=tint, edge=10.0, refract=9.0, frost=0.06,
                    shadow=0.30, spread=10.0, drop=4.0, adapt=0.0, sat=0.2, spec=0.35)
            self._dock_icon(L, d.icon, (r[0] + r[2]) / 2, (r[1] + r[3]) / 2, U.WHITE if on else (accent if hot else U.NAVY))
            self.hit(r, key)

    def _dock_icon(self, L, icon, cx, cy, ink):
        U = _U()
        if icon == 'chat':                            # a speech bubble with a tail
            L.outline(U.rounded(cx - 9, cy - 5, cx + 9, cy + 7, 5), ink, 1.9)
            L.line(cx - 4, cy - 5, cx - 7, cy - 10, ink, 1.9)
            L.line(cx - 7, cy - 10, cx + 1, cy - 5, ink, 1.9)
        elif icon == 'note':
            L.outline(U.rounded(cx - 7, cy - 9, cx + 7, cy + 9, 2.5), ink, 1.9)
            for dy in (3, -1, -5):
                L.line(cx - 3.5, cy + dy, cx + 3.5, cy + dy, ink, 1.5)
        elif icon == 'ledger':
            L.outline(U.rounded(cx - 9, cy - 8, cx + 9, cy + 8, 3), ink, 1.9)
            L.line(cx - 9, cy + 3, cx + 9, cy + 3, ink, 1.5)
            L.line(cx - 2, cy - 8, cx - 2, cy + 8, ink, 1.5)
        else:
            pts = [(cx + 9 * math.cos(math.pi / 2 + k * math.pi / 5) * (1 if k % 2 == 0 else 0.45),
                    cy + 9 * math.sin(math.pi / 2 + k * math.pi / 5) * (1 if k % 2 == 0 else 0.45)) for k in range(10)]
            L.outline(pts, ink, 1.8)

    def _dock_panel(self):
        d = self.open_dock() if self.dock_open else None
        if d is None and self.dock_s < 0.01:
            return
        if d is None:
            d = getattr(self, '_dock_last', None)
            if d is None:
                return
        self._dock_last = d
        L, Lst = self.layers['dock'], self.layers['dock-list']
        dw = self.dock_width()
        sp = self.dock_s
        edge = self.w - 16 - self.BTN - 10                   # open: beside the column of dock buttons, which stay in view
        r = edge + (dw + self.BTN + 40) * (1 - min(sp, 1.0))
        l = r - dw - max(sp - 1.0, 0.0) * dw * 0.5
        p = max(0.0, min(1.0, sp * 1.4))
        top = self.top - self.BTN - 12                        # under the top row of buttons (fullscreen, gear)
        L.glass(l, 12, r, top, 22, alpha=min(1.0, p * 1.6))
        self.hit((l, 0, r, self.h), 'dock:panel', None)
        d.draw(self.layers['dock2'], Lst, (l + 3, 15, r - 3, top - 3), p)

    def dock_click(self, name):
        """True if a dock's control took the click."""
        if name.startswith('dockbtn:'):
            did = name[8:]
            self.dock_open = None if self.dock_open == did else did
            if self.dock_open:
                self.modal_open = False
                d = self.open_dock()
                if d is not None:
                    d.focus_first()
            return True
        if name == 'dock:close':
            self.dock_open = None
            return True
        if name.startswith('dock:'):
            d = self.open_dock()
            return bool(d and d.click(name))
        return False

    def dock_field(self):
        d = self.open_dock() if self.dock_open else None
        return d.field() if d is not None else None

    def dock_unfocus(self, name):
        d = self.open_dock() if self.dock_open else None
        if d is not None and not any(name == hit for hit, _f in d.fields):
            d.unfocus()
