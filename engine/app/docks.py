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
    kind = 'messenger'

    def __init__(self, ui, cfg, index):
        super().__init__(ui, cfg, index)
        U = _U()
        st = cfg.get('style') if isinstance(cfg.get('style'), dict) else {}
        self.c_header = hex_color(st.get('header'), U.BLUE)
        self.c_header_text = hex_color(st.get('header_text'), (255, 255, 255))
        self.c_back = hex_color(st.get('background'), (244, 246, 249))
        self.c_her = hex_color(st.get('her_bubble'), (76, 91, 112))
        self.c_her_text = hex_color(st.get('her_text'), (255, 255, 255))
        self.c_me = hex_color(st.get('my_bubble'), U.BLUE)
        self.c_me_text = hex_color(st.get('my_text'), (255, 255, 255))
        self.c_unread = hex_color(st.get('accent'), self.c_header)
        empty = cfg.get('empty')
        self.empty = empty.strip()[:120] if isinstance(empty, str) and empty.strip() else 'Send her a message.'
        self.input = U.TextField(ui, 12, cfg.get('placeholder') if isinstance(cfg.get('placeholder'), str) else 'Message')
        self.fields = (('dock:field', self.input),)
        self.scroll_y = 0.0
        self.content_h = 0.0
        self.area = (0, 0, 0, 0)
        self._wrap = {}
        self._avatar = None

    # -- pieces
    def avatar(self, px):
        from engine import pack
        cur = pack.current()
        key = (cur.id, px)
        if self._avatar is None or self._avatar[0] != key:
            path = cur.cfg.get('thumbnail')
            self._avatar = (key, avatar_texture(path, px) if path else None)
        return self._avatar[1]

    def _bubble_text(self, key, text, color, width):
        """A wrapped Txt (cached by key + text + width): kinsoku wrap as in the chats drawer."""
        U = _U()
        ui = self.ui
        size = 12.0
        ck = (key, text, int(width), round(ui.k, 2))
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
        """The thread as rows, oldest first: ('her'|'me', [Txt...], english Txt or None, name?, height)."""
        U = _U()
        ui = self.ui
        conv = ui.cur
        msgs = conv['messages'] if conv else []
        mode = ui.settings.get('subtitles', 'English')
        maxw = max(60.0, width * 0.72)
        rows = []
        prev = None
        for m in msgs[-60:]:
            mine = m['who'] == 'you'
            if mine:
                texts = [m['text']]
                english = ''
            else:
                texts = her_lines(m)
                english = m.get('english', '')
                if mode == 'English' and english:
                    texts, english = [english], ''
                elif mode != 'Both':
                    english = ''
            bubbles = [self._bubble_text(('b', id(m), i), t, self.c_me_text if mine else self.c_her_text, maxw - 20)
                       for i, t in enumerate(texts) if t]
            en = self._bubble_text(('en', id(m)), english, U.MUTED, maxw - 6) if english else None
            first = not mine and prev != 'her'
            h = sum(b.h() + 16 + 5 for b in bubbles) + (en.h() + 6 if en else 0) + (16 if first else 0)
            rows.append(('me' if mine else 'her', bubbles, en, first, h))
            prev = 'me' if mine else 'her'
        return rows

    # -- frame
    def draw(self, L, Lst, rect, p):
        U = _U()
        ui = self.ui
        from engine import pack
        l, b, r, t = rect
        al = 255 * p
        y = self.header(L, rect, p, self.c_header, self.c_header_text)
        # contact row
        ch = 58
        L.fill([(l, y - ch), (r, y - ch), (r, y), (l, y)], U.a((255, 255, 255), al))
        av = self.avatar(max(1, round(40 * ui.k)))
        if av is not None:
            L.live(lambda av=av, x=l + 16, yy=y - ch + 9: arcade.draw_texture_rect(av, arcade.LBWH(x, yy, 40, 40), alpha=int(al)))
        cfg = pack.current().cfg
        card = cfg.get('card') if isinstance(cfg.get('card'), dict) else {}
        name = card.get('display_name') or cfg.get('name') or 'Her'
        L.text(ui.head(('dock-name', name), name, 13, U.NAVY), l + 66, y - 26, p)
        sub = card.get('subtitle') or ''
        if sub:
            L.text(ui.fit(('dock-sub', sub), sub, 9, U.MUTED, r - l - 90), l + 66, y - 44, p)
        L.line(l, y - ch, r, y - ch, U.a(U.LINE, al))
        # input row
        ih = 52
        L.fill(U.rounded(l, b, r, b + ih, 18), U.a((255, 255, 255), al))
        L.fill([(l, b + ih - 18), (r, b + ih - 18), (r, b + ih), (l, b + ih)], U.a((255, 255, 255), al))
        L.line(l, b + ih, r, b + ih, U.a(U.LINE, al))
        fb = (l + 14, b + 10, r - 56, b + ih - 10)
        L.fill(U.rounded(*fb, 16), U.a(self.c_back, al))
        if self.input.focus:
            L.outline(U.rounded(*fb, 16), U.a(self.c_header, al), 1.3)
        self.input.draw(L, fb[0] + 12, fb[1], fb[2] - 10, fb[3], p)
        ui.hit(fb, 'dock:field', 'text')
        sc = (r - 32, b + ih / 2)
        can = bool(self.input.text.strip())
        L.fill(U.circle(*sc, 15, 28), U.a(self.c_header if can else U.LINE, al))
        L.fill([(sc[0] - 5.5, sc[1] - 6), (sc[0] + 7, sc[1]), (sc[0] - 5.5, sc[1] + 6), (sc[0] - 3, sc[1])],
               U.a((255, 255, 255), al))
        ui.hit((sc[0] - 18, sc[1] - 18, sc[0] + 18, sc[1] + 18), 'dock:send')
        # thread
        area = (l, b + ih + 1, r, y - ch - 1)
        self.area = area
        L.fill([(area[0], area[1]), (area[2], area[1]), (area[2], area[3]), (area[0], area[3])], U.a(self.c_back, al))
        Lst.begin(clip=area)
        ui.hit(area, 'dock:area', None)
        width = area[2] - area[0] - 76
        rows = self._rows(width)
        typing = bool(ui.waiting and ui.cur and ui.cur['messages'] and ui.cur['messages'][-1].get('via') == 'text')
        total = sum(row[4] + 10 for row in rows) + (54 if typing else 0) + 16
        self.content_h = total
        view = area[3] - area[1]
        self.scroll_y = max(0.0, min(self.scroll_y, max(total - view, 0.0)))
        if not rows and not typing:
            Lst.text(ui.tx(('dock-empty', self.empty), self.empty, 11, U.MUTED, anchor_x='center'),
                     (area[0] + area[2]) / 2, (area[1] + area[3]) / 2, p)
            return
        yy = area[1] + 12 - self.scroll_y              # bottom-up: the newest message sits just above the input row
        if typing:
            self._dots(Lst, area[0] + 62, yy, p)
            yy += 54
        avx = area[0] + 14
        for who, bubbles, en, first, h in reversed(rows):
            top = yy + h
            if top < area[1] - 40 or yy > area[3] + 40:
                yy = top + 10
                continue
            cy = top
            if who == 'her':
                if first:
                    L_name = ui.tx(('dock-nm', name), name, 9.5, U.NAVY)
                    Lst.text(L_name, area[0] + 62, cy - 12, p)
                    if av is not None and cy - 4 <= area[3] and cy - 42 >= area[1]:
                        Lst.live(lambda av=av, x=avx, yy=cy - 42: arcade.draw_texture_rect(av, arcade.LBWH(x, yy, 38, 38),
                                                                                       alpha=int(al)))
                    cy -= 16
                x0 = area[0] + 62
                for k, txt in enumerate(bubbles):
                    bw, bh = txt.w() + 20, txt.h() + 16
                    Lst.fill(U.rounded(x0, cy - bh, x0 + bw, cy, 10), U.a(self.c_her, al))
                    if k == 0 and first:
                        Lst.fill([(x0 + 1, cy - 8), (x0 - 6, cy - 11), (x0 + 1, cy - 15)], U.a(self.c_her, al))
                    Lst.text(txt, x0 + 10, cy - 8, p)
                    cy -= bh + 5
                if en is not None:
                    Lst.text(en, x0 + 3, cy - 1, p)
            else:
                x1 = area[2] - 16
                for txt in bubbles:
                    bw, bh = txt.w() + 20, txt.h() + 16
                    Lst.fill(U.rounded(x1 - bw, cy - bh, x1, cy, 10), U.a(self.c_me, al))
                    Lst.text(txt, x1 - bw + 10, cy - 8, p)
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
        self._avatar = None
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
