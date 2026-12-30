"""First-run window: shown by run.py when the character about to start is missing files its json says to download.

It lists everything this computer still misses (her files, her voice, her brain, the subtitles), from where, how big it is and
whose it is, asks once, downloads it all with one progress bar, and lets the app start. She can also start without the AI models. It is the window version of `asset_downloader.py`: the same `assets.fetch` (hash-checked, resumable, never
overwrites a valid file), so a double-clicked app works without a terminal. Nothing is fetched before the user presses the
button. Stdlib + arcade only (already required)."""
import os
import threading
import time

import arcade
import pyglet

from engine import paths
from engine.app import brand, fonts
from engine.pkgmgr import assets, fmt_size, models

INK = (28, 30, 38)
MUTED = (104, 110, 126)
LINE = (222, 224, 232)
CARD = (255, 255, 255)
BACK = (244, 245, 249)
ACCENT = (73, 132, 232)
ACCENT_DARK = (52, 108, 204)
DANGER = (196, 74, 74)
W, H = 1000, 680


def _wrap(text, chars):
    """Greedy word wrap that also breaks long unspaced runs (URLs, Japanese)."""
    out, line = [], ''
    for word in str(text).replace('\n', ' \n ').split(' '):
        if word == '\n':
            out.append(line)
            line = ''
            continue
        while len(word) > chars:
            if line:
                out.append(line)
                line = ''
            out.append(word[:chars])
            word = word[chars:]
        if len(line) + len(word) + (1 if line else 0) > chars:
            out.append(line)
            line = word
        else:
            line = (line + ' ' + word) if line else word
    if line:
        out.append(line)
    return out


class FirstRun(arcade.Window):
    """state: ask -> downloading -> done | error. `closed_ok` is True only when every file is in place."""

    def __init__(self, needs, auto=False, visible=True):
        super().__init__(W, H, 'Angel Engine: first run', resizable=False, vsync=True, visible=visible)
        self.needs = needs                                   # [(cid or 'model:<part>', display name, status dict)]
        self.with_models = True
        self.state = 'ask'
        self.closed_ok = False
        self.report = []                                     # failures: (character, path, why)
        self.prog = {'done': 0, 'total': 1, 'files_done': 0, 'files_total': 0, 'item': ''}
        self.finished = set()                                # the ids that are complete
        self.speed = []                                      # [(time, bytes done)] of the last seconds
        self.disk = ''
        self.startable = None                                # after an error: can she start without the rest?
        self.cancel = threading.Event()
        self.thread = None
        self.finished_at = None
        self.hover = None
        self.font = fonts.stack('Helvetica Neue', 'Arial')
        self.background_color = BACK
        self.hosts = []
        for _c, _n, st in needs:
            for h in st['hosts']:
                if h not in self.hosts:
                    self.hosts.append(h)
        self.buttons = {}
        try:
            self.set_icon(pyglet.image.load(os.path.join(brand.BRAND_DIR, 'icon_64.png')))
        except Exception:
            pass
        try:
            im = brand.logo_image('dark', tint=ACCENT)
            k = 128 / max(im.size)
            self.logo = arcade.Texture(im.resize((max(1, round(im.width * k)), max(1, round(im.height * k)))))
            self.logo_wh = self.logo.size
        except Exception:
            self.logo = None
        self._texts = {}
        if auto:
            self.start()

    # ------------------------------------------------------------------------------------------------ work
    def items(self):
        """What the chosen button downloads: everything, or her files only."""
        return [n for n in self.needs if n[0] not in self.finished and (self.with_models or not n[0].startswith('model:'))]

    def has(self, kind):
        return any(c.startswith('model:') == (kind == 'models') for c, _n, _s in self.needs)

    def start(self, with_models=True):
        if self.state in ('downloading', 'done'):
            return
        self.with_models = with_models
        todo = self.items()
        self.disk = models.disk_problem(sum(st['bytes'] for _c, _n, st in todo))
        if self.disk:
            return
        if not todo:                                         # only the models are missing and she starts without them
            self.state, self.finished_at = 'done', time.time()
            return
        self.state = 'downloading'
        self.cancel.clear()
        self.report, self.speed, self.startable = [], [], None
        self.prog = {'done': 0, 'total': max(1, sum(st['bytes'] for _c, _n, st in todo)), 'files_done': 0,
                     'files_total': sum(st['missing'] for _c, _n, st in todo), 'item': todo[0][1]}
        self.thread = threading.Thread(target=self._work, args=(todo,), daemon=True)
        self.thread.start()

    def _work(self, todo):
        base_bytes = base_files = 0
        try:
            for cid, name, st in todo:
                self.prog.update(item=name, big=cid.startswith('model:'))
                self.speed = []

                def progress(info, b=base_bytes, f=base_files):
                    self.prog.update(done=b + info['done'], files_done=f + info['files_done'])
                if cid.startswith('model:'):
                    rep = models.fetch(cid[6:], cancel=self.cancel, progress=progress)
                else:
                    rep = assets.fetch(os.path.join(paths.CHARACTERS, cid), workers=8, cancel=self.cancel, progress=progress)
                for path, why in rep['failed']:
                    self.report.append((cid, path, why))
                for path in rep['nolink']:
                    self.report.append((cid, path, 'no download link in its json'))
                if rep['cancelled']:
                    self._recount()
                    self.state = 'ask'
                    return
                if not rep['failed'] and not rep['nolink']:
                    self.finished.add(cid)
                base_bytes += st['bytes']
                base_files += st['missing']
        except Exception as ex:                              # never leave the window waiting on a dead thread
            self.report.append(('', '', '%s: %s' % (type(ex).__name__, ex)))
        complete = not self.report and all(assets.missing(c) == 0 for c, _n, _s in todo if not c.startswith('model:'))
        self._recount()
        self.state = 'done' if complete else 'error'
        self.finished_at = time.time()

    def _recount(self):
        """After a stop or an error: what is left of each part (a part file that arrived halfway counts)."""
        left = {'model:' + part: st for part, _n, st in models.needs()} if self.has('models') else {}
        for cid, _name, st in self.needs:
            if cid in left:
                st.update(left[cid])

    def can_start(self):
        """Her own files are all here: the app can open, whatever happened to the models."""
        return all(assets.missing(c) == 0 for c, _n, _s in self.needs if not c.startswith('model:'))

    # ------------------------------------------------------------------------------------------------ drawing
    def _text(self, key, text, x, y, size, color, width=None, bold=False, align='left', anchor_x='left', anchor_y='baseline'):
        t = self._texts.get(key)
        if t is None:
            t = arcade.Text(text, x, y, color, size, width=width, align=align, bold=bold, font_name=self.font,
                            multiline=bool(width), anchor_x=anchor_x, anchor_y=anchor_y)
            self._texts[key] = t
        if t.text != text:
            t.text = text
        t.x, t.y = x, y
        t.draw()

    def _button(self, name, label, cx, cy, w, h, primary=True, enabled=True):
        hot = enabled and self.hover == name
        fill = (ACCENT_DARK if hot else ACCENT) if primary else ((236, 238, 244) if hot else CARD)
        if not enabled:
            fill = (200, 205, 216)
        arcade.draw_rect_filled(arcade.XYWH(cx, cy, w, h), fill)
        if not primary:
            arcade.draw_rect_outline(arcade.XYWH(cx, cy, w, h), LINE, 2)
        self._text('b_' + name, label, cx, cy, 15, (255, 255, 255) if primary else INK, bold=True, anchor_x='center', anchor_y='center')
        self.buttons[name] = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2) if enabled else None

    def on_draw(self):
        self.clear()
        self.buttons = {}
        card = arcade.XYWH(W / 2, H / 2, W - 120, H - 100)
        arcade.draw_rect_filled(card, CARD)
        arcade.draw_rect_outline(card, LINE, 2)
        left = 90
        if self.logo is not None:
            lw, lh = self.logo_wh
            k = 80 / max(lw, lh)
            arcade.draw_texture_rect(self.logo, arcade.XYWH(left + 40, H - 120, lw * k, lh * k))
        self._text('title', 'Angel Engine', left + 100, H - 112, 30, INK, bold=True)
        self._text('sub', 'One last step before she appears', left + 100, H - 140, 15, MUTED)
        y = H - 200
        width = W - 2 * left
        if self.state == 'ask':
            both, size = self.has('models') and self.has('files'), fmt_size(sum(st['bytes'] for c, _n, st in self.needs if c not in self.finished))
            self._text('what', 'This computer still needs:', left, y, 17, INK, bold=True)
            y = self._rows(left, y - 34, width) - 6
            self._text('from', 'Downloaded from %s. Every file is checked, a stopped download goes on where it was, and nothing that is already here is '
                               'replaced.' % self._hosts(), left, y, 13, MUTED, width=width - 10)
            rights = ' '.join(st['license'] for c, _n, st in self.needs if not c.startswith('model:') and st.get('license'))
            made = [st['license'] for c, _n, st in self.needs if c.startswith('model:')]
            fine = ' '.join(dict.fromkeys([rights] if rights else [])) + ((' ' if rights else '') + 'AI models: ' + ', '.join(made) + '.' if made else '')
            self._text('rights', fine, left, y - 46, 11, MUTED, width=width - 10)
            if self.disk:
                self._text('disk', self.disk, left, 172, 14, DANGER, bold=True)
            if self.has('models'):
                self._button('go', 'Download everything (%s)' % size, 725, 112, 320, 50)
                self._button('less', 'Start without voice and brain' if not both else 'Only her, no voice or brain', 395, 112, 300, 50, primary=False)
                self._button('quit', 'Quit', 170, 112, 110, 50, primary=False)
            else:
                self._button('go', 'Download and start', W / 2 + 120, 112, 280, 50)
                self._button('quit', 'Quit', W / 2 - 150, 112, 160, 50, primary=False)
        elif self.state == 'downloading':
            p = self.prog
            frac = min(1, p['done'] / p['total']) if p['total'] else 0
            self._text('dl', 'Downloading: %s' % p['item'], left, y, 19, INK, bold=True)
            arcade.draw_rect_filled(arcade.LRBT(left, W - left, y - 62, y - 40), (232, 235, 243))
            if frac > 0:
                arcade.draw_rect_filled(arcade.LRBT(left, left + width * frac, y - 62, y - 40), ACCENT)
            self._text('num', '%d%%   %s of %s%s' % (100 * frac, fmt_size(p['done']), fmt_size(p['total']), self._pace()), left, y - 95, 14, MUTED)
            self._rows(left, y - 145, width, active=p['item'])
            self._text('hint', 'You can do something else meanwhile. If you close this window, it goes on from here next time.', left, 172, 13, MUTED)
            self._button('cancel', 'Pause', W / 2, 112, 160, 50, primary=False)
        elif self.state == 'done':
            self._text('ok', 'All set', left, y, 24, INK, bold=True)
            self._text('ok2', 'Starting Angel Engine...', left, y - 40, 15, MUTED)
        else:
            self._text('err', 'Some files did not download', left, y, 22, DANGER, bold=True)
            lines = ['%s: %s' % (p or c, why) for c, p, why in self.report[:6]]
            self._text('errl', '\n'.join(_wrap(' | '.join(lines), 90)[:7]) or 'Unknown error.', left, y - 36, 13, MUTED, width=width - 20)
            self._text('errh', 'Check the connection and try again: what arrived is kept and not downloaded twice.', left, y - 200, 14, INK, width=width - 20)
            self._button('go', 'Try again', W / 2 + 200, 112, 220, 50)
            if self.startable:
                self._button('less', 'Start without the rest', W / 2 - 60, 112, 240, 50, primary=False)
            self._button('quit', 'Quit', W / 2 - 280, 112, 140, 50, primary=False)

    def _hosts(self):
        """The sites in plain words (a CDN's address says nothing to most people)."""
        known = {'huggingface.co': 'Hugging Face', 'cdn.jsdelivr.net': 'jsDelivr', 'static.wikia.nocookie.net': 'the Blue Archive wiki'}
        names = list(dict.fromkeys(known.get(h, h) for h in self.hosts))
        return ', '.join(names[:-1]) + ' and ' + names[-1] if len(names) > 1 else (names or ['the sources named in the character'])[0]

    def _rows(self, x, y, width, active=None):
        """One line per item: its name on the left; its size, or that it is done, on the right. Returns the y below the last one."""
        for cid, name, st in self.needs:
            done, skipped = cid in self.finished, active is not None and not self.with_models and cid.startswith('model:')
            self._text('row_' + cid, name, x + 14, y, 15, MUTED if done or skipped else INK, bold=active == name)
            self._text('size_' + cid, 'Done' if done else 'Later' if skipped else fmt_size(st['bytes']), x + width, y, 15,
                       ACCENT if done else MUTED, anchor_x='right')
            arcade.draw_line(x, y - 10, x + width, y - 10, LINE, 1)
            y -= 32
        return y

    def _pace(self):
        """'   12 MB/s, about 9 min left' from the last ten seconds. Not during her many small files: their pace says nothing."""
        if not self.prog.get('big'):
            return ''
        now, done = time.time(), self.prog['done']
        if not self.speed or now - self.speed[-1][0] >= 0.5:
            self.speed = [q for q in self.speed if now - q[0] < 10] + [(now, done)]
        (t0, d0), (t1, d1) = self.speed[0], self.speed[-1]
        if t1 - t0 < 2 or d1 <= d0:
            return ''
        rate = (d1 - d0) / (t1 - t0)
        left = max(0, self.prog['total'] - done) / rate
        return '   %s/s, about %s left' % (fmt_size(rate), '%d min' % round(left / 60) if left >= 90 else '1 min' if left > 45 else '%d s' % left)

    # ------------------------------------------------------------------------------------------------ events
    def on_update(self, dt):
        if self.state == 'error' and self.startable is None:
            self.startable = self.can_start()                # (hashes files: once, not every frame)
        if self.state == 'done' and self.finished_at and time.time() - self.finished_at > 0.7:
            self.closed_ok = True
            arcade.exit()

    def _hit(self, x, y):
        for name, b in self.buttons.items():
            if b and b[0] <= x <= b[2] and b[1] <= y <= b[3]:
                return name
        return None

    def on_mouse_motion(self, x, y, dx, dy):
        self.hover = self._hit(x, y)

    def on_mouse_press(self, x, y, button, mods):
        name = self._hit(x, y)
        if name == 'go':
            self.start(True if self.state == 'ask' else self.with_models) if self.state in ('ask', 'error') else None
        elif name == 'less':
            if self.state == 'error':
                self.state, self.finished_at = 'done', time.time()
            else:
                self.start(False)
        elif name == 'quit':
            self.cancel.set()
            arcade.exit()
        elif name == 'cancel':
            self.cancel.set()

    def on_key_press(self, key, mods):
        K = pyglet.window.key
        if key in (K.RETURN, K.ENTER) and self.state in ('ask', 'error'):
            self.start()
        elif key == K.ESCAPE:
            self.cancel.set()
            if self.state != 'downloading':
                arcade.exit()

    def on_close(self):
        self.cancel.set()
        arcade.exit()


def needs_for(cid):
    """[(character id, display name, status)] for the characters the launch needs that still miss downloadable files (a character's
    outfit also needs its parent's voice and music). Manual-only characters are not listed: the Library handles those."""
    import json
    out, folder = [], os.path.join(paths.CHARACTERS, cid)
    ids = []
    try:
        with open(os.path.join(folder, 'character.json'), encoding='utf-8') as f:
            parent = json.load(f).get('extends')
        if parent:
            ids.append(parent)
    except (OSError, ValueError):
        pass
    ids.append(cid)
    for c in ids:
        try:
            st = assets.status(os.path.join(paths.CHARACTERS, c))
        except Exception:
            continue
        if not st or not st['missing']:
            continue
        try:
            with open(os.path.join(paths.CHARACTERS, c, 'character.json'), encoding='utf-8') as f:
                cfg = json.load(f)
            name = '%s (%s)' % (cfg.get('full_name') or cfg.get('name') or c, cfg.get('variant') or c)
        except (OSError, ValueError):
            name = c
        out.append((c, name, st))
    return out


def model_needs():
    """The AI models this computer still misses, in the same form; empty when the user turned the question off or a tool runs without them."""
    if os.environ.get('ANGEL_NO_MODELS') == '1':
        return []
    try:
        return [('model:' + part, label, st) for part, label, st in models.needs()]
    except Exception as ex:                                  # an unreadable list must not keep her from starting
        print('(could not check the AI models: %s: %s)' % (type(ex).__name__, ex))
        return []


def run(needs, auto=False):
    """Open the window, return True when the app can start (her files are in place), False when the user quit or it failed."""
    win = FirstRun(needs, auto=auto)
    try:
        arcade.run()
    finally:
        ok = win.closed_ok
        win.cancel.set()
        try:
            win.close()
        except Exception:
            pass
        # arcade's close() leaves its frame timer running: this window's on_update would go on and call arcade.exit() in the app's own loop
        pyglet.clock.unschedule(win._dispatch_frame)
    return ok
