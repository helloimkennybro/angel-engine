"""First-run window: shown by run.py when the character about to start is missing files its json says to download.

It lists everything this computer still misses (her files, her voice, her brain, the subtitles), from where, how big it is and
whose it is, asks once, downloads it all with one progress bar, and lets the app start. Each AI part (her voice, her brain, the subtitles,
the graphics-card runtime) has a box to tick, with presets (everything / her voice but no AI / only her), and her voice and brain can be
any Hugging Face model (the Change box, checked with hf_pick). The choice is remembered (data/models.json), so a part left out is not
asked for again; Settings can install it later. It is the window version of `asset_downloader.py`: the same `assets.fetch` (hash-checked, resumable, never
overwrites a valid file), so a double-clicked app works without a terminal. Nothing is fetched before the user presses the
button. Stdlib + arcade only (already required)."""
import json
import os
import subprocess
import sys
import threading
import time

import arcade
import pyglet

from engine import paths
from engine.app import brand, home_place, pick
from engine.pkgmgr import assets, fmt_size, models

from engine.app.ui import (BLUE as ACCENT, BODY, DISPLAY, LINE, MUTED, NAVY as INK, PALETTE, RED as DANGER, Layer, Txt, a,
                          rounded)

BACK = PALETTE['canvas']
W, H = 1000, 760
PRESETS = (('p_all', 'Everything', {'voice', 'brain', 'subtitles', 'gpu'}), ('p_voice', 'Her voice, no AI', {'voice', 'gpu'}),
           ('p_her', 'Only her', set()))
CHANGEABLE = ('voice', 'brain')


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


class _Skin:
    """What the app's drawing parts (ui.Txt, ui.Layer) need from the app's UI object, for this window: the retina ratio, the glass
    renderer, the canvas size, the text cache and the same jelly springs."""

    def __init__(self, win):
        self.win, self.scale, self.w, self.h = win, 1.0, W, H
        self.k = win.get_pixel_ratio()
        self._pixels, self._tx, self._fits = None, {}, {}
        self.jf, self.an = {}, {}
        try:
            from engine.app.gel import Gel
            self.gel = Gel(win.ctx)
        except Exception as ex:                              # (flat panels: Layer draws a plain fill instead)
            print('GelUI unavailable in the setup window, using flat panels:', repr(ex))
            self.gel = None

    def frame(self):
        k = self.win.get_pixel_ratio()
        if k != self.k:                                      # (moved to another screen: text is redrawn at its density)
            self.k = k
        if self.gel is not None:
            self.gel.new_frame()

    def view(self, pixels):
        if pixels == self._pixels:
            return
        self._pixels = pixels
        from pyglet.math import Mat4, Vec3
        s = 1.0 / self.k if pixels else 1.0
        self.win.ctx.view_matrix = Mat4.from_scale(Vec3(s, s, 1.0))

    def tx(self, key, text, size=12, color=INK, font=BODY, weight='normal', italic=False, **kw):
        t = self._tx.get(key)
        if t is None:
            t = self._tx[key] = Txt(self, text, size, color, font, weight, italic, **kw)
        t.color = a(color, color[3] if len(color) > 3 else 255)
        return t.set(text)

    def fit(self, key, text, size, color, width):
        """One line, cut with … to fit width (once per text and width)."""
        sig = (text, int(width), round(self.k, 3))
        got = self._fits.get(key)
        if got is None or got[0] != sig:
            t, cut = self.tx(key, text, size, color), text
            if t.w() > width:
                lo, hi = 0, len(text)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if t.set(text[:mid] + '…').w() <= width:
                        lo = mid
                    else:
                        hi = mid - 1
                cut = text[:lo] + '…'
            self._fits[key] = got = (sig, cut)
        return self.tx(key, got[1], size, color)

    @staticmethod
    def _spring(x, v, target, dt, k, c):
        n = int(dt / 0.006) + 1
        h = dt / n
        for _ in range(n):
            v += ((target - x) * k - v * c) * h
            x += v * h
        return x, v

    def tick(self, dt, hover, pressed):
        for key, st in self.jf.items():                     # hover grows a control, a press squashes it, release wobbles back
            st[0], st[1] = self._spring(st[0], st[1], 1.0 if hover == key else 0.0, dt, 240.0, 19.0)
            st[2], st[3] = self._spring(st[2], st[3], 1.0 if pressed == key else 0.0, dt, 380.0, 17.5)
        for st in self.an.values():
            st[0], st[1] = self._spring(st[0], st[1], st[2], dt, st[3], st[4])

    def jel(self, key, r, grow=0.035, squash=0.11):
        st = self.jf.setdefault(key, [0.0, 0.0, 0.0, 0.0])
        sx = 1.0 + grow * st[0] + squash * 0.75 * st[2]
        sy = 1.0 + grow * st[0] - squash * st[2]
        cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        hw, hh = (r[2] - r[0]) / 2 * sx, (r[3] - r[1]) / 2 * sy
        return (cx - hw, cy - hh, cx + hw, cy + hh)

    def press(self, key):
        return self.jf.get(key, (0, 0, 0, 0))[2]

    def anim(self, key, target, k=300.0, c=19.0):
        st = self.an.get(key)
        if st is None:
            st = self.an[key] = [target, 0.0, target, k, c]
        st[2] = target
        return st[0]


class FirstRun(arcade.Window):
    """state: ask -> downloading [-> preparing] -> done | error. `closed_ok` is True only when every file is in place.
    preparing: all her voice's clips are encoded once (engine/voice/prepare_voice.py), started as soon as her voice and her files are
    here (so it mostly runs while the brain still downloads), and the window waits for all of them: an encoder running during a
    conversation slowed her first replies. Skip starts her anyway and the voice server finishes it in the background."""

    def __init__(self, needs, auto=False, visible=True, character=None):
        super().__init__(W, H, 'Angel Engine: first run', resizable=False, vsync=False, visible=visible,
                         update_rate=1 / 45, draw_rate=1 / 45)        # (45 fps is smooth for the springs and keeps a fanless Mac cool)
        self.character = character                           # the character about to start (her voice clips are prepared for her)
        self.needs = needs                                   # [(cid or 'model:<part>', display name, status dict)]
        self.pick = {c[6:]: bool(st.get('wanted', True)) for c, _n, st in needs if c.startswith('model:')}
        self.editing = None                                  # the part whose Hugging Face model is being typed, or None
        self.field, self.edit_err, self.edit_busy = '', '', False
        self.state = 'ask'
        self.closed_ok = False
        self.report = []                                     # failures: (character, path, why)
        self.prog = {'done': 0, 'total': 1, 'files_done': 0, 'files_total': 0, 'item': ''}
        self.finished = set()                                # the ids that are complete
        self.speed = []                                      # [(time, bytes done)] of the last seconds
        self.disk = ''
        self.moving = None                                   # moving her files to another folder: {'to', 'done', 'total'}
        self.place_free = None                               # free bytes where her files go (shown under the list)
        self.startable = None                                # after an error: can she start without the rest?
        self.cancel = threading.Event()
        self.thread = None
        self.finished_at = None
        self.prep = None                                     # the voice preparation process, or None
        self.prep_prog = {'done': 0, 'total': 0}
        self.hover = None
        self.pressed = None
        self.skin = _Skin(self)
        self.layers = {n: Layer(self.skin) for n in ('card', 'ctl')}
        self.backdrop = None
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
            k = 160 / max(im.size)
            self.logo = arcade.Texture(im.resize((max(1, round(im.width * k)), max(1, round(im.height * k)))))
            self.logo_wh = self.logo.size
        except Exception:
            self.logo = None
        if auto:
            self.start()

    # ------------------------------------------------------------------------------------------------ work
    def items(self):
        """What the download button fetches: her missing files and the ticked parts that still miss files."""
        return [n for n in self.needs if n[0] not in self.finished and n[2]['missing']
                and (not n[0].startswith('model:') or self.pick.get(n[0][6:], True))]

    def chosen_bytes(self):
        return sum(st['bytes'] for _c, _n, st in self.items())

    def has(self, kind):
        return any(c.startswith('model:') == (kind == 'models') for c, _n, _s in self.needs)

    def start(self):
        if self.state in ('downloading', 'preparing', 'done') or self.edit_busy:
            return
        self.editing = None
        for part, on in self.pick.items():                  # remembered: a part left out is not asked for at the next start
            try:
                models.set_wanted(part, on)
            except Exception as ex:
                print('(could not save the model choice: %s: %s)' % (type(ex).__name__, ex))
        todo = self.items()
        self.disk = models.disk_problem(sum(st['bytes'] for _c, _n, st in todo))
        if self.disk:
            return
        if not todo:                                         # nothing ticked is missing: she starts with what is here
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
                elif cid.startswith('music:'):
                    from engine.app import menu_music
                    rep = menu_music.fetch(cancel=self.cancel, progress=progress)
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
                self._start_prep()
        except Exception as ex:                              # never leave the window waiting on a dead thread
            self.report.append(('', '', '%s: %s' % (type(ex).__name__, ex)))
        complete = not self.report and all(assets.missing(c) == 0 for c, _n, _s in todo if _her(c))
        if complete:
            self._start_prep()
            self._wait_prep()
        self._recount()
        self.state = 'done' if complete else 'error'
        self.finished_at = time.time()

    def _start_prep(self):
        """Start preparing her voice once speech.cpp, its model and her own files are all here (and only once)."""
        if self.prep is not None or self.cancel.is_set():
            return
        try:
            if models.voice_engine() != 'speechcpp' or not models.wanted('voice'):
                return
            gguf, exe = models.voice_files()
            if not (os.path.isfile(gguf) and os.path.isfile(exe)):
                return
            if any(assets.missing(c) for c, _n, _s in self.needs if _her(c)):
                return
            cid = self.character or next((c for c, _n, _s in self.needs if _her(c)), None)
            env = dict(os.environ, ANGEL_VOICE_GGUF=gguf, ANGEL_SPEECH_EXE=exe, ANGEL_VOICE_ENGINE='speechcpp')
            if cid:
                env['CHARACTER'] = cid
            kw = {'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0)} if os.name == 'nt' else {}
            self.prep = subprocess.Popen([sys.executable, os.path.join(paths.VOICE, 'prepare_voice.py')], env=env, stdin=subprocess.DEVNULL,
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8', **kw)
        except Exception as ex:                              # (the voice server prepares them later instead)
            print('(could not start preparing her voice: %s: %s)' % (type(ex).__name__, ex))
            return

        def read(proc=self.prep):
            for line in proc.stdout:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if 'total' in msg:
                    self.prep_prog = msg
        threading.Thread(target=read, name='voice-prep-read', daemon=True).start()

    def _wait_prep(self):
        """After the downloads: show 'Preparing her voice' until it is done, or Skip / Pause / closing stops it."""
        if self.prep is None:
            return
        def ready():                                 # every clip is prepared: nothing is left to encode while she talks
            q = self.prep_prog
            return q.get('total') is not None and q.get('done', 0) >= q['total']
        if self.prep.poll() is None and not ready():
            self.state = 'preparing'
        while self.prep.poll() is None and not self.cancel.is_set() and not ready():
            time.sleep(0.2)
        self._stop_prep()

    def _stop_prep(self):
        p = self.prep
        if p is not None and p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except Exception:
                p.kill()

    def _recount(self):
        """After a stop or an error: what is left of each part (a part file that arrived halfway counts)."""
        left = {'model:' + part: st for part, _n, st in models.needs(everything=True)} if self.has('models') else {}
        for cid, _name, st in self.needs:
            if cid in left:
                st.update(left[cid])

    def can_start(self):
        """Her own files are all here: the app can open, whatever happened to the models."""
        return all(assets.missing(c) == 0 for c, _n, _s in self.needs if _her(c))

    # ------------------------------------------------------------------------------------------------ drawing
    # The app's own look (engine/app/ui.py): GelUI liquid-glass card and pills over a soft backdrop, the app's fonts and
    # palette, retina text, and the same jelly springs on hover and press.
    def _t(self, key, text, size=11, color=INK, bold=False, width=None, display=False, **kw):
        return self.skin.tx(key, text, size, color, DISPLAY if display else BODY, 'bold' if bold else 'normal', width=width, **kw)

    def _pill(self, L, name, label, rect, kind='plain', enabled=True, size=10.5):
        """A glass button like the app's: kind 'primary' (accent glass, white text), 'on' (a picked preset), 'plain' (accent text)."""
        hot = enabled and self.hover == name
        if kind == 'primary':
            tint = (ACCENT[0], ACCENT[1], ACCENT[2], (0.96 if hot else 0.90) if enabled else 0.25)
            ink = PALETTE['white']
        elif kind == 'on':                                   # (the picked preset: like a switch that is on)
            tint, ink = (ACCENT[0], ACCENT[1], ACCENT[2], 0.84 if hot else 0.78), PALETTE['white']
        else:
            tint, ink = (255, 255, 255, 0.60 if hot else 0.42), ACCENT if enabled else MUTED
        r = self.skin.jel(name, rect, grow=0.04, squash=0.12) if enabled else rect
        h = rect[3] - rect[1]
        L.glass(*r, h / 2, tint=tint, alpha=1.0, edge=9.0, refract=5.0, frost=0.5, shadow=0.24, spread=8.0, drop=3.0, adapt=0.1)
        L.text(self._t(('b', name), label, size, ink, bold=kind == 'primary', anchor_x='center', anchor_y='center'),
               (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2 + 0.5)
        self.buttons[name] = rect if enabled else None

    def _toggle(self, L, name, on, x0, cy):
        """The app's switch: an accent glass track and a white glass knob that springs across."""
        r = (x0, cy - 12, x0 + 44, cy + 12)
        tint = (ACCENT[0], ACCENT[1], ACCENT[2], 0.78) if on else (255, 255, 255, 0.30)
        L.glass(*self.skin.jel(name, r, grow=0.05, squash=0.12), 12, tint=tint, edge=8.0, refract=4.0, frost=0.5, shadow=0.22,
                spread=7.0, drop=2.5, adapt=0.0)
        t = self.skin.anim('tk:' + name, 1.0 if on else 0.0, k=330.0, c=17.0)
        kx = x0 + 12 + 20 * max(-0.12, min(1.12, t))
        kw = 10.5 + 1.5 * self.skin.press(name)
        L.glass(kx - kw, cy - 10.5, kx + kw, cy + 10.5, 10.5, tint=(255, 255, 255, 0.58), edge=7.0, refract=7.0, frost=0.15,
                shadow=0.40, spread=5.0, drop=2.0, adapt=0.0, spec=0.9)
        self.buttons[name] = (x0 - 6, cy - 16, x0 + 50, cy + 16)

    def _bar(self, L, x0, x1, y, frac):
        """A glass progress track with an accent glass fill."""
        L.glass(x0, y - 8, x1, y + 8, 8, tint=(255, 255, 255, 0.40), edge=6.0, refract=3.0, frost=0.6, shadow=0.16, spread=6.0,
                drop=2.0, adapt=0.0)
        fill = self.skin.anim('bar', frac, k=60.0, c=14.0)
        if fill > 0.003:
            L.glass(x0 + 2, y - 6, x0 + 2 + max(12, (x1 - x0 - 4) * min(1, fill)), y + 6, 6, tint=(ACCENT[0], ACCENT[1], ACCENT[2], 0.82),
                    edge=5.0, refract=3.0, frost=0.3, shadow=0.0, spread=4.0, drop=0.0, adapt=0.0, spec=0.8)

    def _backdrop(self):
        """The scene behind the glass: soft accent light and her halo, made once (numpy, as the app's logo is)."""
        if self.backdrop is not None:
            return self.backdrop
        import numpy as np
        from PIL import Image
        w, h = W, H
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        top, bottom = np.array((233, 240, 252), np.float32), np.array(BACK, np.float32)
        img = bottom + (top - bottom) * (1 - yy / h)[..., None]
        for (cx, cy, sig, col, amt) in ((0.12, 0.10, 300, ACCENT, 0.34), (0.92, 0.22, 260, (154, 104, 199), 0.16),
                                        (0.80, 0.92, 330, (120, 186, 240), 0.26), (0.06, 0.88, 230, (255, 212, 178), 0.22)):
            g = np.exp(-((xx - cx * w) ** 2 + (yy - cy * h) ** 2) / (2 * sig * sig))[..., None] * amt
            img = img * (1 - g) + np.array(col, np.float32) * g
        im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), 'RGB').convert('RGBA')
        try:
            halo = brand.logo_image('dark', tint=ACCENT)
            k = 520 / max(halo.size)
            halo = halo.resize((round(halo.width * k), round(halo.height * k)))
            al = halo.getchannel('A').point(lambda v: int(v * 0.22))
            halo.putalpha(al)
            im.alpha_composite(halo, (w - halo.width + 90, 10))
        except Exception:
            pass
        self.backdrop = arcade.Texture(im, hash='firstrun-backdrop')
        return self.backdrop

    def on_draw(self):
        self.clear()
        self.buttons = {}
        sk = self.skin
        sk.frame()
        sk.view(pixels=False)
        arcade.draw_texture_rect(self._backdrop(), arcade.LBWH(0, 0, W, H))
        x0, x1, y0, y1 = 56, W - 56, 36, H - 36
        C = self.layers['card']
        C.begin()
        C.glass(x0, y0, x1, y1, 26, tint=(255, 255, 255, 0.52), edge=14.0, refract=9.0, frost=0.92, spread=30.0, drop=12.0, adapt=0.5)
        C.draw()
        L = self.layers['ctl']
        L.begin()
        left, right = x0 + 44, x1 - 44
        width = right - left
        if self.logo is not None:
            lw, lh = self.logo_wh
            k = 46 / max(lw, lh)
            L.live(lambda: arcade.draw_texture_rect(self.logo, arcade.XYWH(left + 23, y1 - 62, lw * k, lh * k)))
        L.text(self._t('title', 'Angel Engine', 21, INK, display=True, bold=True), left + 62, y1 - 60)
        L.text(self._t('sub', 'FIRST START  ·  ONE LAST STEP BEFORE SHE APPEARS', 7.5, MUTED), left + 63, y1 - 78)
        y = y1 - 124
        if self.state == 'ask':
            L.text(self._t('what', 'WHAT TO INSTALL', 8.5, ACCENT), left, y)
            pw = 132
            for i, (name, label, _parts) in enumerate(PRESETS):
                px = right - (3 - i) * (pw + 8) + 8
                self._pill(L, name, label, (px, y - 11, px + pw, y + 17), 'on' if self._preset() == name else 'plain', size=10)
            y = self._rows(L, left, y - 22, width)
            if self.editing:
                what = 'her voice (an Irodori-TTS model)' if self.editing == 'voice' else 'her brain (a chat model)'
                L.text(self._t('ed1', 'Hugging Face model for %s: type or paste owner/name or its link, then Use.' % what, 10.5, INK),
                       left, y - 16)
                fr = (left, y - 64, right - 228, y - 30)
                L.glass(*fr, 12, tint=(255, 255, 255, 0.70), edge=8.0, refract=3.0, frost=0.6, shadow=0.18, spread=6.0, drop=2.0, adapt=0.0)
                L.outline(rounded(*fr, 12), a(ACCENT, 150), 1.5)
                shown = self.field[-64:] + ('|' if int(time.time() * 2) % 2 else ' ')
                L.text(self._t('ed2', shown, 12, INK, anchor_y='center'), left + 14, y - 47)
                self._pill(L, 'use', 'Checking...' if self.edit_busy else 'Use', (right - 216, y - 64, right - 112, y - 30), 'primary',
                           enabled=not self.edit_busy)
                self._pill(L, 'back', 'Back', (right - 104, y - 64, right, y - 30))
                if self.edit_err:
                    L.text(self._t('ed3', '\n'.join(_wrap(self.edit_err, 130)[:2]), 9.5, DANGER, width=width), left, y - 84)
            else:
                t = self._t('from', 'Downloaded from %s. Every file is checked, a stopped download goes on where it was, and nothing that '
                                    'is already here is replaced. Anything left out can be installed later in Settings.' % self._hosts(),
                            9.5, MUTED, width=width, anchor_y='top')
                L.text(t, left, y - 12)
                rights = ' '.join(dict.fromkeys(st['license'] for c, _n, st in self.needs if not c.startswith('model:') and st.get('license')))
                made = [st['license'] for c, _n, st in self.needs if c.startswith('model:') and st.get('license')]
                L.text(self._t('rights', rights + ((' ' if rights else '') + 'AI models: ' + ', '.join(made) + '.' if made else ''),
                               8, a(MUTED, 200), width=width, anchor_y='top'), left, y - 20 - t.h())
            if not home_place.movable():                    # an installed copy: her files' folder, and Change
                if self.place_free is None:
                    self.place_free = home_place.free_bytes(home_place.current())
                where = 'SAVED IN  %s   ·   %s free there' % (home_place.current(), fmt_size(self.place_free))
                L.text(self.skin.fit('place', where, 9.5, MUTED, width - 130), left, y0 + 86)
                self._pill(L, 'place', 'Change', (right - 110, y0 + 78, right, y0 + 104), size=10)
            if self.disk:
                L.text(self._t('disk', self.disk, 10.5, DANGER, bold=True, width=width), left, y0 + 112)
            size = self.chosen_bytes()
            self._pill(L, 'go', ('Download %s and start' % fmt_size(size)) if size else 'Start', (right - 300, y0 + 26, right, y0 + 70),
                       'primary', enabled=not self.edit_busy, size=12)
            self._pill(L, 'quit', 'Quit', (left, y0 + 26, left + 120, y0 + 70), size=11.5)
        elif self.state in ('downloading', 'preparing'):
            if self.state == 'downloading':
                p = self.prog
                frac = min(1, p['done'] / p['total']) if p['total'] else 0
                head, item = 'Downloading', p['item']
                num = '%d%%   ·   %s of %s%s' % (100 * frac, fmt_size(p['done']), fmt_size(p['total']), self._pace())
                hint = 'You can do something else meanwhile. If you close this window, it goes on from here next time.'
                button = ('cancel', 'Pause')
            else:
                q = self.prep_prog
                frac = min(1, q.get('done', 0) / q['total']) if q.get('total') else 0
                head, item = 'Preparing her voice', 'once, so she answers at full speed'
                num = '%d of %d voice clips' % (q.get('done', 0), q.get('total', 0))
                hint = ('Every clip of her voice becomes a voice file now, once, so nothing is left to prepare while you talk. '
                        'Skip starts her now; the rest is then prepared while she is quiet.')
                button = ('skip', 'Skip')
            L.text(self._t('dl', head, 17, INK, display=True, bold=True), left, y)
            L.text(self.skin.fit('dli', item, 11, MUTED, width - 200), left + self._t('dl', head, 17, INK, display=True, bold=True).w() + 14, y)
            self._bar(L, left, right, y - 34, frac)
            L.text(self._t('num', num, 10.5, MUTED), left, y - 64)
            if self.state == 'downloading':
                self._rows(L, left, y - 92, width, active=self.prog['item'])
            L.text(self._t('hint', hint, 9.5, MUTED, width=width - 160), left, y0 + 52)
            self._pill(L, button[0], button[1], (right - 140, y0 + 26, right, y0 + 70), size=11.5)
        elif self.state == 'moving':
            m = self.moving
            frac = min(1, m['done'] / m['total']) if m['total'] else 0
            L.text(self._t('mv', 'Moving her files', 17, INK, display=True, bold=True), left, y)
            L.text(self.skin.fit('mvi', 'to ' + m['to'], 11, MUTED, width - 220), left + self._t('mv', 'Moving her files', 17, INK,
                   display=True, bold=True).w() + 14, y)
            self._bar(L, left, right, y - 34, frac)
            L.text(self._t('mvn', '%d%%   ·   %s of %s' % (100 * frac, fmt_size(m['done']), fmt_size(m['total'])), 10.5, MUTED), left, y - 64)
            L.text(self._t('mvh', 'Angel Engine starts again by itself when they are there.', 9.5, MUTED, width=width - 160), left, y0 + 52)
        elif self.state == 'done':
            L.text(self._t('ok', 'All set', 24, INK, display=True, bold=True), left, y - 10)
            L.text(self._t('ok2', 'Starting Angel Engine...', 12, MUTED), left, y - 40)
            self._bar(L, left, right, y - 74, 1.0)
        else:
            L.text(self._t('err', 'Some files did not download', 19, DANGER, display=True, bold=True), left, y)
            lines = ['%s: %s' % (p or c, why) for c, p, why in self.report[:6]]
            t = self._t('errl', '\n'.join(_wrap(' | '.join(lines), 110)[:7]) or 'Unknown error.', 10, MUTED, width=width, anchor_y='top')
            L.text(t, left, y - 22)
            L.text(self._t('errh', 'Check the connection and try again: what arrived is kept and not downloaded twice.', 11, INK,
                           width=width), left, y - 46 - t.h())
            self._pill(L, 'go', 'Try again', (right - 200, y0 + 26, right, y0 + 70), 'primary', size=12)
            if self.startable:
                self._pill(L, 'less', 'Start without the rest', (right - 430, y0 + 26, right - 212, y0 + 70), size=11)
            self._pill(L, 'quit', 'Quit', (left, y0 + 26, left + 120, y0 + 70), size=11.5)
        L.draw()

    def _hosts(self):
        """The sites in plain words (a CDN's address says nothing to most people)."""
        known = {'huggingface.co': 'Hugging Face', 'cdn.jsdelivr.net': 'jsDelivr', 'static.wikia.nocookie.net': 'the Blue Archive wiki'}
        names = list(dict.fromkeys(known.get(h, h) for h in self.hosts))
        return ', '.join(names[:-1]) + ' and ' + names[-1] if len(names) > 1 else (names or ['the sources named in the character'])[0]

    def _rows(self, L, x, y, width, active=None):
        """One row per item, like a Settings row: a switch for the AI parts (her own files are always needed: a dot), its name and
        model, Quality and Change for her voice and brain, its size or that it is here. Returns the y below the last one."""
        asking = self.state == 'ask'
        step = 50 if asking else 40
        for cid, name, st in self.needs:
            part = cid[6:] if cid.startswith('model:') else None
            on = self.pick.get(part, True) if part else True
            done = cid in self.finished or not st['missing']
            skipped = part is not None and not on
            ink = MUTED if (done and not asking) or skipped else INK
            cy = y - step / 2
            if part and asking:
                self._toggle(L, 'tick_' + part, on, x, cy)
            else:
                col = ACCENT if (done or active == name or asking) else a(MUTED, 160)
                L.fill(rounded(x + 18, cy - 4, x + 26, cy + 4, 4), col)
            tx = x + 60
            sub = (('Your pick: ' if st.get('custom') else '') + st['model'] + ('  ·  ' + st['quality'] if st.get('quality') else '')
                   if part and st.get('model') else '')
            if st.get('warn') and asking:
                sub = (sub + '   ' if sub else '') + st['warn']
            L.text(self._t(('row', cid), name, 12.5, ink, bold=active == name), tx, cy + (4 if sub else -4))
            if sub:
                L.text(self.skin.fit(('mod', cid), sub, 9, DANGER if st.get('warn') and asking else MUTED, width - 380), tx, cy - 13)
            label = 'Here' if done else 'Left out' if skipped else fmt_size(st['bytes'])
            L.text(self._t(('size', cid), label, 11, ACCENT if done else MUTED, anchor_x='right', anchor_y='center'), x + width, cy)
            if part in CHANGEABLE and asking and not self.editing:
                bx = x + width - 92
                self._pill(L, 'chg_' + part, 'Change', (bx - 82, cy - 13, bx, cy + 13), size=9.5)
                if st.get('quality') and not st.get('custom'):          # (her voice comes at several precisions: F16 ... Q4_K)
                    self._pill(L, 'qual_' + part, 'Quality', (bx - 172, cy - 13, bx - 90, cy + 13), size=9.5)
            L.line(x, y - step, x + width, y - step, a(LINE, 255))
            y -= step
        return y

    def _preset(self):
        """Which preset the ticks match, if any."""
        have = {p for p, on in self.pick.items() if on}
        for name, _label, parts in PRESETS:
            if have == parts & set(self.pick):
                return name
        return None

    def _change(self, part):
        self.editing, self.field, self.edit_err = part, '', ''

    def _use(self):
        """Check the typed model on Hugging Face (in a thread: it is a network call) and switch the part to it."""
        text, part = self.field.strip(), self.editing
        if not text or self.edit_busy:
            return
        self.edit_busy, self.edit_err = True, ''

        def work():
            try:
                from engine.llm.platform import total_ram_gb
                from engine.pkgmgr import hf_pick
                pack = hf_pick.resolve(text, part, models.here(), total_ram_gb())
                models.set_custom(part, pack)
                self._refresh()
                self.pick[part] = True
                self.editing = None
            except Exception as ex:
                self.edit_err = str(ex) or type(ex).__name__
            finally:
                self.edit_busy = False
        threading.Thread(target=work, daemon=True).start()

    def _refresh(self):
        """The AI rows again (a new pick changes sizes and names); her own rows stay."""
        rows = model_needs()
        self.needs = ([n for n in self.needs if _her(n[0])] + rows +           # (same order as before: hers, the AI parts, the music)
                      [n for n in self.needs if n[0].startswith('music:')])
        for cid, _n, st in rows:
            self.pick.setdefault(cid[6:], bool(st.get('wanted', True)))
        for _c, _n, st in rows:
            for h in st['hosts']:
                if h not in self.hosts:
                    self.hosts.append(h)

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
        self.skin.tick(min(dt, 1 / 20), self.hover, self.pressed)
        pick.drain()                                         # (the folder dialog's answer)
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

    def on_mouse_release(self, x, y, button, mods):
        self.pressed = None

    def on_mouse_press(self, x, y, button, mods):
        name = self._hit(x, y)
        self.pressed = name
        if not name:
            return
        if name == 'go':
            if self.state in ('ask', 'error'):
                self.start()
        elif name == 'less':                                 # (after an error: start with what arrived)
            self.state, self.finished_at = 'done', time.time()
        elif name == 'quit':
            self.cancel.set()
            arcade.exit()
        elif name == 'cancel':
            self.cancel.set()
        elif name == 'skip':
            self._stop_prep()
        elif self.state != 'ask' or self.edit_busy:
            return
        elif name == 'place':
            self._place()
        elif name.startswith('tick_'):
            part = name[5:]
            self.pick[part] = not self.pick.get(part, True)
            if part == 'voice' and not self.pick[part] and 'gpu' in self.pick:
                self.pick['gpu'] = False                     # (the graphics-card runtime is only for her voice)
        elif name.startswith('p_'):
            parts = next(p for n, _l, p in PRESETS if n == name)
            for part in self.pick:
                self.pick[part] = part in parts
        elif name.startswith('chg_'):
            self._change(name[4:])
        elif name.startswith('qual_'):
            try:
                models.next_quality(name[5:])
            except Exception as ex:
                print('(could not change the quality: %s: %s)' % (type(ex).__name__, ex))
            self._refresh()
        elif name == 'use':
            self._use()
        elif name == 'back':
            self.editing, self.edit_err = None, ''

    def _place(self):
        """Change: pick another folder (or drive) for her files; whatever is already in the current one is moved there, then
        the app starts again from the new place (engine/app/home_place.py)."""
        def chosen(folder):
            if not folder or self.state != 'ask':
                return
            to = home_place.target_for(folder)
            why = home_place.check(to)
            if why:
                self.disk = why
                return
            self.disk = ''
            self.moving = {'to': to, 'done': 0, 'total': max(1, home_place.used_bytes())}
            self.state = 'moving'

            def progress(done, total):
                self.moving['done'], self.moving['total'] = done, total

            def finished(err):
                pick.later(self._placed, err)
            home_place.move_async(to, progress, finished)
        pick.pick_folder('Choose where to keep her files (chats, characters, models)', chosen)

    def _placed(self, err):
        if err:
            self.state, self.disk, self.moving = 'ask', err, None
            return
        try:
            home_place.restart()                             # the new copy finds her files in the new folder
        except Exception as ex:
            self.state, self.disk = 'ask', 'Moved. Start Angel Engine again (%s).' % ex
            return
        self.cancel.set()
        arcade.exit()

    def on_text(self, text):
        if self.editing and not self.edit_busy:
            self.field = (self.field + ''.join(ch for ch in text if ch.isprintable()))[:300]

    def on_key_press(self, key, mods):
        K = pyglet.window.key
        if self.editing:
            if key == K.BACKSPACE:
                self.field = self.field[:-1]
            elif key in (K.RETURN, K.ENTER):
                self._use()
            elif key == K.ESCAPE:
                self.editing, self.edit_err = None, ''
            elif key == K.V and mods & (K.MOD_COMMAND | K.MOD_CTRL):
                try:
                    self.field = (self.field + (self.get_clipboard_text() or '').strip())[:300]
                except Exception:
                    pass
            return
        if key in (K.RETURN, K.ENTER) and self.state in ('ask', 'error'):
            self.start()
        elif key == K.ESCAPE:
            self.cancel.set()
            if self.state not in ('downloading', 'preparing'):
                arcade.exit()

    def on_close(self):
        self.cancel.set()
        self._stop_prep()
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


def _her(cid):
    """A row of the character's own files (not an AI part 'model:...', not the app's menu music 'music:menu')."""
    return not cid.startswith(('model:', 'music:'))


def music_needs():
    """The app's menu music (Constant Moderato and Aoharu) when it is not here yet: one small row, downloaded with her files. Its being
    missing alone never opens the window (Settings > Scene > Menu music fetches it too)."""
    try:
        from engine.app import menu_music
        st = menu_music.status()
    except Exception as ex:
        print('(could not check the menu music: %s: %s)' % (type(ex).__name__, ex))
        return []
    return [('music:menu', 'Menu music (Constant Moderato, Aoharu)', st)] if st and st['missing'] else []


def model_needs():
    """The AI models this computer still misses, in the same form; empty when the user turned the question off or a tool runs without them."""
    if os.environ.get('ANGEL_NO_MODELS') == '1':
        return []
    try:
        return [('model:' + part, label, st) for part, label, st in models.needs(everything=True)]
    except Exception as ex:                                  # an unreadable list must not keep her from starting
        print('(could not check the AI models: %s: %s)' % (type(ex).__name__, ex))
        return []


def wants_window(needs):
    """Is anything the user wants missing? (Her own files, or a part they ticked: a part left out does not open the window again.)"""
    return any(st['missing'] and (_her(c) or (c.startswith('model:') and st.get('wanted', True))) for c, _n, st in needs)


def run(needs, auto=False, character=None):
    """Open the window, return True when the app can start (her files are in place), False when the user quit or it failed."""
    win = FirstRun(needs, auto=auto, character=character)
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
