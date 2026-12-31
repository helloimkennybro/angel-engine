"""Visual card grids for Settings: the character Library (preview picture, status badge, install / use / remove, progress) and
the model list (cover, size, RAM-fit bar, status). Mixed into AssistantUI (engine/app/ui.py); everything is drawn on the
clipped 'model-list' layer so the grid scrolls inside its panel. Colours and shape helpers are read from engine.app.ui at
call time, so a new accent colour reaches the cards immediately."""
import colorsys
import hashlib
import re
import time
from collections import OrderedDict

import arcade
import numpy as np
from PIL import Image, ImageDraw

GAP = 14
LIB_FILTERS = (('all', 'All'), ('installed', 'Installed'), ('available', 'Available'))


def mixc(c1, c2, t):
    """Blend two colours (3 or 4 components) -> RGB."""
    return tuple(int(round(c1[i] + (c2[i] - c1[i]) * t)) for i in range(3))


def _U():
    from engine.app import ui
    return ui


def gen_cover(seed, w, h, rad):
    """A soft generated cover picture (diagonal gradient, light blobs, a little grain) with rounded corners: for
    characters and models that have no picture of their own. Same seed, same picture."""
    k = int(hashlib.md5(seed.encode()).hexdigest(), 16)
    hue = (k % 360) / 360.0
    hue2 = (hue + 0.07 + ((k >> 9) % 24) / 240.0) % 1.0
    c1 = np.array(colorsys.hls_to_rgb(hue, 0.64, 0.72)) * 255
    c2 = np.array(colorsys.hls_to_rgb(hue2, 0.44, 0.78)) * 255
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    t = np.clip(xx / w * 0.55 + (1 - yy / h) * 0.75, 0, 1)[..., None]
    img = c1 * (1 - t) + c2 * t
    rng = np.random.default_rng(k & 0xffffffff)
    for i in range(3):
        cx, cy = rng.uniform(0.1, 0.9) * w, rng.uniform(0.1, 0.9) * h
        r = rng.uniform(0.35, 0.7) * w
        g = np.exp(-(((xx - cx) ** 2 + (yy - cy) ** 2) / (r * r)))[..., None]
        img = img + (255 - img) * g * 0.20
    img = img + rng.normal(0, 2.0, (h, w, 1))
    rgba = np.concatenate([np.clip(img, 0, 255), np.full((h, w, 1), 255)], axis=2).astype(np.uint8)
    im = Image.fromarray(rgba, 'RGBA')
    ss = 3
    m = Image.new('L', (w * ss, h * ss), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), rad * ss, fill=255)
    im.putalpha(m.resize((w, h), Image.LANCZOS))
    return arcade.Texture(im, hash='cover:%s:%dx%d' % (seed, w, h))


def glyph(name):
    """Two letters for a model's cover: Qwen3 -> Q3, Bonsai -> B."""
    word = re.split(r'[\s·]+', name.strip())[0] or '?'
    digits = re.search(r'\d+', word)
    return (word[0].upper() + (digits.group(0)[:1] if digits else ''))


class GalleryMixin:
    def _gallery_init(self):
        self._covers = OrderedDict()
        self.lib_scroll = 0.0
        self.lib_rect = (0, 0, 0, 0)
        self.lib_filter = 'all'
        self.lib_category = ''                       # '' = every category
        self.lib_confirm = ('', 0.0)
        self.lib_cache = (None, [])
        self.lib_seen = {}
        self.lib_ready = False
        self._pkgs = None
        self.lib_search = None
        self.lib_manual = None                       # id of a character whose files come out of a shop's archive: the panel that asks for it
        self.lib_manual_msg = ''
        self.lib_manual_seen = set()

    @property
    def pkgs(self):
        if self._pkgs is None:
            from engine.pkgmgr import PackageManager
            self._pkgs = PackageManager()
        return self._pkgs

    # ------------------------------------------------------------------------------------------------ shared pieces

    def _cover_tex(self, seed, w, h, rad, path=None):
        """The picture for a card: the file at path (cover-cropped, rounded) if it reads, else the generated cover."""
        U = _U()
        k = max(1, round(self.k))
        key = (path or seed, w, h, k)
        tex = self._covers.get(key)
        if tex is None:
            tex = U.card_texture(path, w * k, h * k, 0, rad * k) if path else None
            if tex is None:
                tex = gen_cover(seed, w * k, h * k, rad * k)
            self._covers[key] = tex
            while len(self._covers) > 60:
                self._covers.popitem(last=False)
        else:
            self._covers.move_to_end(key)
        return tex

    def _draw_tex(self, L, tex, rect, p):
        l, b, r, t = rect
        L.live(lambda tex=tex, l=l, b=b, r=r, t=t: arcade.draw_texture_rect(tex, arcade.LBWH(l, b, r - l, t - b), alpha=int(255 * p)))

    def _pill(self, L, rect, label, name, kind, p, size=9):
        """A small rounded button. kind: primary (filled), soft (tinted), outline, danger, quiet (text only), inert (not clickable)."""
        U = _U()
        hot = self.hover == name and kind != 'inert'
        if kind == 'primary':
            fill, ink, edge = (mixc(U.BLUE, (255, 255, 255, 255), 0.12 if hot else 0.0), U.ACCENT_TEXT, None)
        elif kind == 'soft':
            fill, ink, edge = (U.SKY, U.BLUE, None)
        elif kind == 'danger':
            fill, ink, edge = (mixc(U.WHITE, U.RED, 0.16 if hot else 0.08), U.RED, U.RED)
        elif kind == 'quiet':
            fill, ink, edge = (None, U.RED if name.startswith('lib:remove') and self._confirming(name) else U.MUTED, None)
        else:
            fill, ink, edge = (mixc(U.WHITE, U.SKY, 0.9 if hot else 0.0), U.BLUE, U.BLUE)
        rad = (rect[3] - rect[1]) / 2
        if fill is not None:
            L.fill(U.rounded(*rect, rad), U.a(fill, 255 * p))
        if edge is not None:
            L.outline(U.rounded(*rect, rad), U.a(edge, 255 * p), 1.1)
        t = self.fit(('pill', name, label, kind), label, size, ink, rect[2] - rect[0] - 10, weight='bold')
        L.text(t, (rect[0] + rect[2]) / 2 - t.w() / 2, (rect[1] + rect[3]) / 2 - size * 0.36, p)
        if kind != 'inert' and not name.startswith('lib:inuse:'):
            self.hit(rect, name)

    def _live_poly(self, L, pts, color, p):
        U = _U()
        col = U.a(color, (color[3] if len(color) > 3 else 255) * p)
        L.live(lambda pts=pts, col=col: arcade.draw_polygon_filled(pts, col))

    def _badge(self, L, x, y, label, p, tone='dark'):
        """A small label chip over a cover picture (drawn after it). Returns its right edge."""
        U = _U()
        t = self.tx(('badge', label, tone), label, 8, U.ACCENT_TEXT if tone == 'dark' else U.BLUE, weight='bold')
        w = t.w() + 14
        self._live_poly(L, U.rounded(x, y - 17, x + w, y, 8.5), (20, 28, 45, 150) if tone == 'dark' else (*U.WHITE[:3], 235), p)
        L.text(t, x + 7, y - 13, p)
        return x + w + 4

    def _check_dot(self, L, cx, cy, p, fill=None):
        U = _U()
        col = U.a(fill or U.BLUE, 255 * p)
        ink = U.a(U.ACCENT_TEXT, 255 * p)

        def draw():
            arcade.draw_circle_filled(cx, cy, 9, col, num_segments=22)
            arcade.draw_line(cx - 4, cy, cx - 1, cy - 3.5, ink, 1.8)
            arcade.draw_line(cx - 1, cy - 3.5, cx + 4.5, cy + 3.5, ink, 1.8)
        L.live(draw)

    def _bar(self, L, x0, y, x1, frac, p, color=None, h=5):
        U = _U()
        L.fill(U.rounded(x0, y, x1, y + h, h / 2), U.a(U.LINE, 255 * p))
        fw = max(h, (x1 - x0) * max(0.0, min(1.0, frac)))
        if frac > 0:
            L.fill(U.rounded(x0, y, x0 + fw, y + h, h / 2), U.a(color or U.BLUE, 255 * p))

    def _grid(self, layer, rect, n, cols, card_h, key, scroll_attr):
        """Lay n cards out in `cols` columns inside rect (scrolling, clipped). Returns [(index, (l, b, r, t))] for the cards in view."""
        l, b, r, t = rect
        layer.begin(clip=rect)
        cw = (r - l - GAP * (cols - 1)) / cols
        rows = (n + cols - 1) // cols
        total = rows * card_h + max(rows - 1, 0) * GAP + 6
        self.content_h[key] = total
        most = max(total - (t - b), 0.0)
        scroll = max(0.0, min(getattr(self, scroll_attr), most))
        setattr(self, scroll_attr, scroll)
        out = []
        for i in range(n):
            row, col = divmod(i, cols)
            ct = t - row * (card_h + GAP) + scroll - 3
            cb = ct - card_h
            if ct < b or cb > t:
                continue
            cl = l + col * (cw + GAP)
            out.append((i, (cl, cb, cl + cw, ct)))
        return out

    # ----------------------------------------------------------------------------------------------------- Library

    def _confirming(self, name):
        return self.lib_confirm[0] == name and time.perf_counter() < self.lib_confirm[1]

    def _lib_items(self):
        pm = self.pkgs
        sig = (pm.version, self.lib_search.text, self.lib_filter, self.lib_category, self.settings.get('character'))
        if self.lib_cache[0] != sig:
            self.lib_cache = (sig, pm.search(self.lib_search.text, self.lib_filter, self.lib_category))
        return self.lib_cache[1]

    def _library(self, L, x0, x1, top, bottom, p):
        U = _U()
        from engine import pack
        from engine.pkgmgr import fmt_size
        pm = self.pkgs
        if not self.lib_ready:
            self.lib_ready = True
            pm.refresh_catalog()
        cur = pack.current().id
        # search + filters + add
        row_h = 30
        bx1 = x1
        add = (bx1 - 78, top - row_h, bx1, top)
        self._pill(L, add, 'Add file', 'lib:add', 'outline', p)
        fx = add[0] - 8
        for fid, flabel in reversed(LIB_FILTERS):
            w = 20 + 6.2 * len(flabel)
            self._pill(L, (fx - w, top - row_h + 3, fx, top - 3), flabel, 'lib:filter:' + fid,
                       'primary' if self.lib_filter == fid else 'soft', p, 8.5)
            fx -= w + 5
        sb = (x0, top - row_h, fx - 6, top)
        L.fill(U.rounded(*sb, 10), U.a(U.WHITE, 255 * p))
        L.outline(U.rounded(*sb, 10), U.a(U.BLUE if self.lib_search.focus else U.LINE, 255 * p), 1.2 if self.lib_search.focus else 1.0)
        mx, my = sb[0] + 15, (sb[1] + sb[3]) / 2 + 1                       # a magnifier
        mc = U.a(U.MUTED, 255 * p)

        def magnifier():
            arcade.draw_circle_outline(mx, my, 5, mc, 1.6, num_segments=18)
            arcade.draw_line(mx + 3.6, my - 3.6, mx + 8, my - 8, mc, 1.8)
        L.live(magnifier)
        self.lib_search.draw(L, sb[0] + 30, sb[1] + 2, sb[2] - 8, sb[3] - 2, p)
        self.hit(sb, 'lib:field', 'text')
        top -= row_h + 10
        cats = pm.categories()
        if len(cats) > 1 or self.lib_category:       # the categories, as one row of pills (the game or series she is from)
            if self.lib_category and self.lib_category not in cats:
                self.lib_category = ''
            cx = x0
            for cat in [''] + cats:
                label = cat or 'Every category'
                w = 22 + 6.0 * len(label)
                if cx + w > x1:
                    break
                self._pill(L, (cx, top - 24, cx + w, top), label, 'lib:cat:' + cat,
                           'primary' if self.lib_category == cat else 'soft', p, 8.5)
                cx += w + 6
            top -= 34
        items = self._lib_items()
        msg = pm.catalog_message if pm.catalog_state in ('error', 'loading') else ''
        n_inst = sum(1 for e in items if e['installed'])
        status = (msg or '%d characters · %d installed' % (len(items), n_inst)) + ('' if not pm.catalog_url else '  ·  catalog on')
        L.text(self.fit('lib-status', status, 8.5, U.RED if pm.catalog_state == 'error' else U.MUTED, x1 - x0 - 90), x0, top - 11, p)
        self._pill(L, (x1 - 76, top - 18, x1, top - 2), 'Refresh', 'lib:refresh', 'quiet', p, 8.5)
        top -= 24
        layer = self.layers['model-list']
        cols = 3 if (x1 - x0) >= 470 else 2
        cw = ((x1 - x0) - GAP * (cols - 1)) / cols
        cover_h = int(max(96, min(140, cw * 0.66)))
        card_h = cover_h + 16 + 74
        clip_bottom = bottom + 8
        self.lib_rect = (x0, clip_bottom, x1, top)
        view = self._grid(layer, self.lib_rect, len(items), cols, card_h, 'lib', 'lib_scroll')
        if not items:
            layer.text(self.tx('lib-empty', 'No characters match.' if self.lib_search.text or self.lib_filter != 'all'
                               else 'No characters yet. Use "Add file" with a package zip.', 11, U.MUTED, anchor_x='center'),
                       (x0 + x1) / 2, (top + clip_bottom) / 2, p)
        for i, rect in view:
            if not self.lib_manual:                  # (the manual panel has the list to itself: pictures and text would show through it)
                self._lib_card(layer, items[i], rect, cover_h, cur, p)
        # react to finished installs
        for cid, job in list(pm.jobs.items()):
            if isinstance(cid, str) and job.get('state') == 'done' and self.lib_seen.get(cid) != 'done':
                self.lib_seen[cid] = 'done'
                self._outfits_list = None
                self.toast('Installed. Pick "Use" to switch to her.')
            elif isinstance(cid, str) and job.get('state') == 'error' and cid not in self.lib_manual_seen and self._manual_needed(cid):
                self.lib_manual_seen.add(cid)        # a download that stopped for want of the shop's archive: open the panel once
                self.lib_manual, self.lib_manual_msg = cid, ''
            if isinstance(cid, str) and job.get('state') != 'done':
                self.lib_seen.pop(cid, None)
        if self.lib_manual:
            self._lib_manual_panel(layer, x0, x1, top, clip_bottom, p)

    def _lib_card(self, L, e, rect, cover_h, cur, p):
        U = _U()
        from engine.pkgmgr import fmt_size
        pm = self.pkgs
        l, b, r, t = rect
        cid = e['id']
        job = pm.job(cid) or {}
        state = job.get('state', '')
        busy = state in ('downloading', 'installing')
        inuse = e['installed'] and cid == cur
        hot = self.hover in ('lib:use:' + cid, 'lib:install:' + cid)
        lift = 2 if (hot and not busy) else 0
        l, b, r, t = l, b + lift, r, t + lift
        L.fill(U.rounded(l, b, r, t, 14), U.a(U.WHITE, 245 * p))
        L.outline(U.rounded(l, b, r, t, 14), U.a(U.BLUE if inuse else U.LINE, 255 * p), 2.0 if inuse else 1.0)
        cr = (l + 8, t - 8 - cover_h, r - 8, t - 8)
        tex = self._cover_tex(cid + e.get('variant', ''), int(cr[2] - cr[0]), cover_h, 10, e.get('thumb'))
        self._draw_tex(L, tex, cr, p)
        if not e.get('thumb'):                                                  # no picture: the initial on the generated cover
            L.text(self.head(('libi', cid), (e['name'][:1] or '?').upper(), 34, U.ACCENT_TEXT, anchor_x='center', anchor_y='center'),
                   (cr[0] + cr[2]) / 2, (cr[1] + cr[3]) / 2 + 1, p)
        bx = self._badge(L, cr[0] + 8, cr[3] - 8, e['kind'].upper(), p)
        if e.get('bundled'):
            self._badge(L, bx, cr[3] - 8, 'Preinstalled', p)
        if e['installed']:
            self._check_dot(L, cr[2] - 17, cr[3] - 17, p, U.BLUE if inuse else (60, 170, 110, 255))
        elif busy:
            ang = (time.perf_counter() * 300) % 360
            L.live(lambda cx=cr[2] - 17, cy=cr[3] - 17, ang=ang, p=p: arcade.draw_arc_outline(
                cx, cy, 18, 18, U.a(U.ACCENT_TEXT, 255 * p), ang, ang + 270, 2.4))
        name = e['name']
        ty = cr[1] - 8
        L.text(self.fit(('libn', cid, name), name, 10.5, U.NAVY, r - l - 24, weight='bold'), l + 12, ty - 11, p)
        sub = ' · '.join(x for x in (e['variant'], fmt_size(e['size']) if e['size'] else '', e['author']) if x) or e['summary'][:40]
        need = e.get('assets') if e['installed'] else None                    # its json lists files that are not here yet
        if need and not busy:
            n = need['missing'] + need['nolink']
            sub = ('Needs %d files · %s' % (n, fmt_size(need['bytes']))) if need['missing'] else 'No link for %d files' % n
        if job.get('state') == 'error':                                       # the failure gets the whole line, in red
            L.text(self.fit(('libe', cid, job['message']), job['message'], 8.5, U.RED, r - l - 24), l + 12, ty - 27, p)
        else:
            L.text(self.fit(('libs', cid, sub), sub, 8.5, U.MUTED, r - l - 24), l + 12, ty - 27, p)
        by = b + 11
        ph = 24
        pr = (r - 12 - 78, by, r - 12, by + ph)
        if state == 'error':
            self._pill(L, pr, 'Retry', 'lib:install:' + cid, 'danger', p)
        elif busy:
            frac = (job.get('done', 0) / job['total']) if job.get('total') else 0.0
            self._bar(L, l + 12, by + 10, r - 100, frac if state == 'downloading' else 1.0, p)
            L.text(self.tx(('libp', cid, int(frac * 100), state), ('%d%%' % int(frac * 100)) if state == 'downloading' else 'Unpacking', 8.5, U.MUTED),
                   l + 12, by - 4, p)
            self._pill(L, pr, 'Cancel', 'lib:cancel:' + cid, 'outline', p)
        elif not e['installed']:
            self._pill(L, pr, 'Install' if e.get('download') else 'Unavailable', 'lib:install:' + cid,
                       'primary' if e.get('download') else 'inert', p)
        elif need:
            self._pill(L, pr, 'Download' if need['missing'] else 'No link', 'lib:assets:' + cid if need['missing'] else 'lib:none:' + cid,
                       'primary' if need['missing'] else 'inert', p)
        elif inuse:
            self._pill(L, pr, 'In use', 'lib:inuse:' + cid, 'soft', p)
        else:
            self._pill(L, pr, 'Update' if e['update'] else 'Use', ('lib:install:' if e['update'] else 'lib:use:') + cid, 'primary', p)
        if e['installed'] and not busy and state != 'error' and not e.get('bundled'):
            name_r = 'lib:remove:' + cid
            self._pill(L, (l + 8, by, l + 8 + 64, by + ph), 'Sure?' if self._confirming(name_r) else 'Remove', name_r, 'quiet', p, 8.5)
        elif e.get('bundled') and not busy:
            L.text(self.tx(('libb', cid), 'Built in', 8.5, U.MUTED), l + 12, by + 8, p)

    def _lib_click(self, act):
        U = _U()
        from engine import pack
        from engine.pkgmgr import PackageError
        pm = self.pkgs
        kind, _, arg = act.partition(':')
        if kind == 'filter':
            self.lib_filter, self.lib_scroll = arg, 0.0
        elif kind == 'cat':
            self.lib_category, self.lib_scroll = arg, 0.0
        elif kind == 'field':
            self.lib_search.focus, self.lib_search.all, self.lib_search.t0 = True, False, time.perf_counter()
        elif kind == 'refresh':
            pm.refresh_catalog()
            self.toast('Refreshing the list.')
        elif kind == 'add':
            from engine.app import pick
            pick.pick_file('zip', 'Choose a character package (.zip)', self._lib_add_done)
        elif kind == 'install':
            pm.install(arg)
        elif kind == 'cancel':
            pm.cancel(arg)
        elif kind == 'manual':
            self._manual_click(arg)
        elif kind == 'assets':
            from engine.pkgmgr import assets
            if self._manual_needed(arg):             # the files are in an archive the user must get from the shop: say how, with a file picker
                self.lib_manual, self.lib_manual_msg = arg, ''
                return
            info = assets.info(arg) or {}
            pm.fetch_assets(arg)
            self.toast(('Downloading from %s. %s' % (', '.join(info.get('hosts', [])) or 'the link in her json',
                                                      info.get('license', '')))[:170], 7.0)
        elif kind == 'use':
            from engine.pkgmgr import assets
            if assets.missing(arg):
                self.toast('She needs her files first: press Download.', 4.0)
            elif arg != pack.current().id:
                self.set('character', arg)
                self.toast('Switching.')
        elif kind == 'remove':
            name = 'lib:remove:' + arg
            if self._confirming(name):
                self.lib_confirm = ('', 0.0)
                try:
                    pm.uninstall(arg, pack.current().id)
                    self._outfits_list = None
                    self.toast('Removed. Your own edits (data/overrides) were kept.')
                except PackageError as ex:
                    self.toast('Cannot remove: %s' % ex, 5.0)
            else:
                ok, why = pm.can_remove(arg, pack.current().id)
                if ok:
                    self.lib_confirm = (name, time.perf_counter() + 3.0)
                else:
                    self.toast('Cannot remove: %s.' % why, 5.0)

    def _lib_add_done(self, path):
        from engine.pkgmgr import PackageError
        if not path:
            return
        try:
            cid = self.pkgs.install_zip(path)
            self._outfits_list = None
            self.toast('Installed "%s". Pick "Use" to switch to her.' % cid, 5.0)
        except PackageError as ex:
            done = self._manual_zip(path)                  # not a package: maybe the archive a shop gave for an installed character
            self.toast(done or 'Could not install: %s' % ex, 6.0)

    def _manual_needed(self, cid):
        """True when the character's files come out of a shop archive that is not in Downloads yet."""
        import os
        from engine import paths
        from engine.pkgmgr import PackageError, assets
        try:
            st = assets.status(os.path.join(paths.CHARACTERS, cid))
        except (PackageError, OSError):
            return False
        return bool(st and st['manual_files'] and not assets.find_archive(st['manual']))

    def _manual_click(self, act):
        import os
        import webbrowser
        from engine import paths
        from engine.app import pick
        from engine.pkgmgr import PackageError, assets
        cid = self.lib_manual
        if act == 'close' or not cid:
            self.lib_manual = None
            return
        folder = os.path.join(paths.CHARACTERS, cid)
        try:
            st = assets.status(folder)
        except PackageError as ex:
            self.lib_manual_msg = str(ex)
            return
        man = (st or {}).get('manual') or {}
        if act == 'open':
            page = str(man.get('page') or '')
            if page.startswith('https://'):
                webbrowser.open(page)
            else:
                self.lib_manual_msg = 'The character file names no web page for this download yet: search for the creator and the file name below.'
        elif act == 'pick':
            pick.pick_file('zip', 'Choose the file you downloaded (%s)' % (man.get('archive') or '.zip'), self._manual_picked)
        elif act == 'rescan':
            found = assets.find_archive(man)
            if found:
                self._manual_picked(found)
            else:
                self.lib_manual_msg = 'No file called %s in Downloads or on the Desktop yet.' % (man.get('archive') or 'the archive')

    def _manual_picked(self, path):
        import os
        from engine import paths
        from engine.pkgmgr import PackageError, assets
        cid = self.lib_manual
        if not path or not cid:
            return
        folder = os.path.join(paths.CHARACTERS, cid)
        try:
            rep = assets.import_archive(folder, path)
        except PackageError as ex:
            self.lib_manual_msg = str(ex)
            return
        if rep['failed'] or not rep['ok']:
            bad = rep['failed'][0][0] if rep['failed'] else 'nothing in it'
            self.lib_manual_msg = 'That file does not match (%s). Is it the file named above?' % bad
            return
        self.lib_manual, self.lib_manual_msg = None, ''
        self._outfits_list = None
        self.toast('Unpacked %d files for %s.' % (len(rep['ok']), cid), 5.0)
        try:
            if assets.missing(cid):
                self.pkgs.fetch_assets(cid)          # the rest (voice lines ...) comes from its own links
        except Exception:
            pass

    def _lib_manual_panel(self, L, x0, x1, top, bottom, p):
        """The screen for a download the engine cannot do alone (a shop that needs the user's own login): what to get, where, and a file picker."""
        import os
        from engine import paths
        from engine.pkgmgr import PackageError, assets
        U = _U()
        cid = self.lib_manual
        try:
            st = assets.status(os.path.join(paths.CHARACTERS, cid))
        except (PackageError, OSError):
            st = None
        if not st or not st['manual_files']:
            self.lib_manual = None
            return
        man = st.get('manual') or {}
        L.fill(U.rounded(x0 - 8, bottom - 8, x1 + 8, top, 12), U.a((20, 26, 44, 255), 150 * p))
        self.hit((x0 - 8, bottom - 8, x1 + 8, top), 'lib:manual:swallow', 'arrow')
        w = min(x1 - x0 - 20, 460)
        cx = (x0 + x1) / 2
        l, r = cx - w / 2, cx + w / 2
        hgt = 318
        hgt = min(hgt, top - bottom - 16)
        t = (top + bottom) / 2 + hgt / 2
        b = t - hgt
        L.fill(U.rounded(l, b, r, t, 18), U.a(U.WHITE, 252 * p))
        L.outline(U.rounded(l, b, r, t, 18), U.a(U.LINE, 255 * p), 1.2)
        self.hit((l, b, r, t), 'lib:manual:swallow', 'arrow')
        name = next((e['name'] for e in self._lib_items() if e['id'] == cid), cid)
        L.text(self.head(('man-t', name), 'One file to get yourself', 14, U.NAVY), l + 22, t - 34, p)
        body = ('%s needs %d file%s that %s from %s. The site asks for your own account, so Angel Engine cannot fetch it for you: '
                'open the page, download "%s", then choose it here (or leave it in Downloads and press "Look in Downloads").'
                % (name, st['manual_files'], '' if st['manual_files'] == 1 else 's', 'comes' if st['manual_files'] == 1 else 'come', man.get('name') or 'the creator\'s shop', man.get('archive') or 'the archive'))
        L.text(self.tx(('man-b', cid, body), body, 9.5, U.MUTED, width=w - 44, anchor_y='top'), l + 22, t - 50, p)
        page = str(man.get('page') or '')
        shown = page if page else '(the character file names no page yet)'
        L.text(self.fit(('man-p', shown), shown, 8.5, U.BLUE if page else U.MUTED, w - 44), l + 22, t - 156, p)
        if man.get('note'):
            L.text(self.fit(('man-n', man['note']), man['note'], 8.5, U.MUTED, w - 44), l + 22, t - 172, p)
        if self.lib_manual_msg:
            L.text(self.tx(('man-m', self.lib_manual_msg), self.lib_manual_msg, 9, U.RED, width=w - 44, anchor_y='top'), l + 22, t - 196, p)
        by = b + 20
        self._pill(L, (l + 22, by + 34, l + 22 + 150, by + 62), 'Open the page', 'lib:manual:open', 'primary', p, 9.5)
        self._pill(L, (l + 22 + 160, by + 34, r - 22, by + 62), 'Choose the downloaded file…', 'lib:manual:pick', 'outline', p, 9.5)
        self._pill(L, (l + 22, by, l + 22 + 190, by + 26), 'Look in Downloads', 'lib:manual:rescan', 'soft', p, 9)
        self._pill(L, (r - 22 - 90, by, r - 22, by + 26), 'Close', 'lib:manual:close', 'quiet', p, 9)

    def _manual_zip(self, path):
        """Add file with a shop's archive (BOOTH ...): unpack the files an installed character's json lists from it."""
        import os
        from engine import paths
        from engine.pkgmgr import PackageError, assets
        for cid in sorted(os.listdir(paths.CHARACTERS)):
            folder = os.path.join(paths.CHARACTERS, cid)
            try:
                m = assets.load(folder)
                if not m or not m.get('manual'):
                    continue
                rep = assets.import_archive(folder, path, m)
            except (PackageError, OSError):
                continue
            if rep['ok']:
                self._outfits_list = None
                return 'Unpacked %d files for %s. Pick "Use" to switch to her.' % (len(rep['ok']), cid)
        return ''

    # --------------------------------------------------------------------------------------------------- model cards

    def _model_cards(self, layer, rect, cards, p):
        """cards: [{id, family, name, meta, tag, ram_gb, budget_gb, selected, installed, hit}] as a 2-column grid."""
        U = _U()
        cols = 2 if (rect[2] - rect[0]) >= 420 else 1
        card_h = 92
        view = self._grid(layer, rect, len(cards), cols, card_h, 'model', 'model_scroll')
        for i, (l, b, r, t) in view:
            c = cards[i]
            sel = c['selected']
            hot = self.hover == c['hit']
            layer.fill(U.rounded(l, b, r, t, 14), U.a(mixc(U.WHITE, U.SKY, 0.55) if sel else U.WHITE, 245 * p))
            layer.outline(U.rounded(l, b, r, t, 14), U.a(U.BLUE if (sel or hot) else U.LINE, 255 * p), 2.0 if sel else 1.0)
            cv = (l + 8, b + 8, l + 8 + 76, t - 8)
            tex = self._cover_tex('model:' + c['family'], 76, int(cv[3] - cv[1]), 10)
            self._draw_tex(layer, tex, cv, p)
            layer.text(self.head(('mcg', c['family']), glyph(c['name']), 22, U.ACCENT_TEXT, anchor_x='center', anchor_y='center'),
                       (cv[0] + cv[2]) / 2, (cv[1] + cv[3]) / 2 + 6, p)
            if c.get('tag'):
                tg = self.tx(('mct', c['tag']), c['tag'], 7.5, U.ACCENT_TEXT, weight='bold')
                tw = tg.w() + 10
                self._live_poly(layer, U.rounded(cv[0] + 6, cv[1] + 6, cv[0] + 6 + tw, cv[1] + 18, 6), (20, 28, 45, 150), p)
                layer.text(tg, cv[0] + 11, cv[1] + 8.5, p)
            x = cv[2] + 12
            layer.text(self.fit(('mcn', c['id'], c['name']), c['name'], 10.5, U.NAVY, r - x - 30, weight='bold'), x, t - 27, p)
            layer.text(self.fit(('mcm', c['id'], c['meta']), c['meta'], 8.5, U.MUTED, r - x - 12), x, t - 43, p)
            if c['installed']:
                self._check_dot(layer, r - 19, t - 20, p)
            if c['budget_gb'] and c['ram_gb']:
                frac = c['ram_gb'] / c['budget_gb']
                warn = frac > 1.0
                self._bar(layer, x, b + 27, r - 14, min(frac, 1.0), p, (232, 160, 40, 255) if warn else None, 5)
                layer.text(self.fit(('mcr', c['id'], c['ram_gb']), 'needs %.1f GB of %.0f GB' % (c['ram_gb'], c['budget_gb']), 8, U.MUTED, r - x - 14),
                           x, b + 11, p)
            self.hit((l, b, r, t), c['hit'])
