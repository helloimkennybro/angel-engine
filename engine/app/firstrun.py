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


class FirstRun(arcade.Window):
    """state: ask -> downloading [-> preparing] -> done | error. `closed_ok` is True only when every file is in place.
    preparing: her voice's clips are encoded once (engine/voice/prepare_voice.py), started as soon as her voice and her files are here
    (so it mostly runs while the brain still downloads); Skip starts her anyway and the voice server finishes it in the background."""

    def __init__(self, needs, auto=False, visible=True):
        super().__init__(W, H, 'Angel Engine: first run', resizable=False, vsync=True, visible=visible)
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
        self.startable = None                                # after an error: can she start without the rest?
        self.cancel = threading.Event()
        self.thread = None
        self.finished_at = None
        self.prep = None                                     # the voice preparation process, or None
        self.prep_prog = {'done': 0, 'total': 0}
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
        complete = not self.report and all(assets.missing(c) == 0 for c, _n, _s in todo if not c.startswith('model:'))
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
            if any(assets.missing(c) for c, _n, _s in self.needs if not c.startswith('model:')):
                return
            cid = next((c for c, _n, _s in self.needs if not c.startswith('model:')), None)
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
        def ready():                                 # her common emotions are prepared: the voice server does the rest while she is quiet
            q = self.prep_prog
            return q.get('core') is not None and q.get('core_done', 0) >= q['core']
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
        if tuple(t.color[:3]) != tuple(color[:3]):
            t.color = color
        t.x, t.y = x, y
        t.draw()

    def _button(self, name, label, cx, cy, w, h, primary=True, enabled=True, small=False, on=False):
        hot = enabled and self.hover == name
        fill = (ACCENT_DARK if hot else ACCENT) if primary else ((226, 234, 250) if on else (236, 238, 244) if hot else CARD)
        if not enabled:
            fill = (200, 205, 216)
        arcade.draw_rect_filled(arcade.XYWH(cx, cy, w, h), fill)
        if not primary:
            arcade.draw_rect_outline(arcade.XYWH(cx, cy, w, h), ACCENT if on else LINE, 2)
        self._text('b_' + name, label, cx, cy, 12 if small else 15, (255, 255, 255) if primary else (ACCENT_DARK if on else INK), bold=True,
                   anchor_x='center', anchor_y='center')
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
            self._text('what', 'What to install:', left, y, 17, INK, bold=True)
            for i, (name, label, _parts) in enumerate(PRESETS):
                self._button(name, label, W - left - 470 + 160 * i + 70, y + 6, 150, 32, primary=False, small=True,
                             on=self._preset() == name)
            y = self._rows(left, y - 40, width) - 4
            if self.editing:
                what = 'her voice (an Irodori-TTS model)' if self.editing == 'voice' else 'her brain (a chat model)'
                self._text('ed1', 'Hugging Face model for %s: type or paste owner/name or its link, then Use.' % what, left, y - 6, 13, INK)
                box = arcade.LRBT(left, W - left - 250, y - 52, y - 20)
                arcade.draw_rect_filled(box, (250, 251, 254))
                arcade.draw_rect_outline(box, ACCENT, 2)
                shown = self.field[-70:] + ('|' if int(time.time() * 2) % 2 else ' ')
                self._text('ed2', shown, left + 10, y - 42, 14, INK)
                self._button('use', 'Checking...' if self.edit_busy else 'Use', W - left - 185, y - 36, 110, 32, enabled=not self.edit_busy, small=True)
                self._button('back', 'Back', W - left - 60, y - 36, 110, 32, primary=False, small=True)
                if self.edit_err:
                    self._text('ed3', '\n'.join(_wrap(self.edit_err, 120)[:2]), left, y - 74, 12, DANGER, width=width - 10)
            else:
                self._text('from', 'Downloaded from %s. Every file is checked, a stopped download goes on where it was, and nothing that is already here is '
                                   'replaced. Anything left out can be installed later in Settings.' % self._hosts(), left, y - 6, 13, MUTED, width=width - 10)
                rights = ' '.join(dict.fromkeys(st['license'] for c, _n, st in self.needs if not c.startswith('model:') and st.get('license')))
                made = [st['license'] for c, _n, st in self.needs if c.startswith('model:') and st.get('license')]
                self._text('rights', rights + ((' ' if rights else '') + 'AI models: ' + ', '.join(made) + '.' if made else ''),
                           left, y - 52, 11, MUTED, width=width - 10)
            if self.disk:
                self._text('disk', self.disk, left, 172, 14, DANGER, bold=True)
            size = self.chosen_bytes()
            self._button('go', ('Download %s and start' % fmt_size(size)) if size else 'Start', 700, 112, 340, 50, enabled=not self.edit_busy)
            self._button('quit', 'Quit', 220, 112, 140, 50, primary=False)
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
        elif self.state == 'preparing':
            q = self.prep_prog
            frac = min(1, q.get('core_done', 0) / q['core']) if q.get('core') else 0
            self._text('pv', 'Preparing her voice (once)', left, y, 19, INK, bold=True)
            arcade.draw_rect_filled(arcade.LRBT(left, W - left, y - 62, y - 40), (232, 235, 243))
            if frac > 0:
                arcade.draw_rect_filled(arcade.LRBT(left, left + width * frac, y - 62, y - 40), ACCENT)
            self._text('pvn', '%d of %d voice clips' % (q.get('core_done', 0), q.get('core', 0)), left, y - 95, 14, MUTED)
            self._text('pvh', 'Her clips for the emotions she uses most are turned into voice files once, so her first replies do not wait. '
                       'The others are prepared later while she is quiet. Skip starts her now.', left, y - 150, 13, MUTED, width=width - 20)
            self._button('skip', 'Skip', W / 2, 112, 160, 50, primary=False)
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
        """One line per item: a box to tick (the AI parts; her own files are always needed), its name and model, its size or that it is
        here, and a Change button for her voice and brain. Returns the y below the last one."""
        asking = self.state == 'ask'
        for cid, name, st in self.needs:
            part = cid[6:] if cid.startswith('model:') else None
            on = self.pick.get(part, True) if part else True
            done = cid in self.finished or not st['missing']
            skipped = part is not None and not on
            ink = MUTED if (done and not asking) or skipped else INK
            if part and asking:
                box = arcade.XYWH(x + 12, y + 5, 18, 18)
                arcade.draw_rect_filled(box, ACCENT if on else CARD)
                arcade.draw_rect_outline(box, ACCENT if on else MUTED, 2)
                if on:
                    arcade.draw_line(x + 6, y + 5, x + 10, y, (255, 255, 255), 3)
                    arcade.draw_line(x + 10, y, x + 18, y + 11, (255, 255, 255), 3)
                self.buttons['tick_' + part] = (x, y - 8, x + 330, y + 18)
            self._text('row_' + cid, name, x + 36, y, 15, ink, bold=active == name)
            if part and st.get('model'):
                self._text('mod_' + cid, ('Your pick: ' if st.get('custom') else '') + st['model'], x + 36, y - 17, 11, MUTED)
            if part in CHANGEABLE and asking and not self.editing:
                self._button('chg_' + part, 'Change', x + width - 150, y + 2, 84, 26, primary=False, small=True)
            label = 'Here' if done else 'Left out' if skipped else fmt_size(st['bytes'])
            self._text('size_' + cid, label, x + width, y, 15, ACCENT if done else MUTED, anchor_x='right')
            if st.get('warn') and asking:
                self._text('warn_' + cid, st['warn'][:110], x + 360, y - 17, 11, DANGER)
            arcade.draw_line(x, y - 26, x + width, y - 26, LINE, 1)
            y -= 44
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
        self.needs = [n for n in self.needs if not n[0].startswith('model:')] + rows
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
        elif name == 'use':
            self._use()
        elif name == 'back':
            self.editing, self.edit_err = None, ''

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
    return any(st['missing'] and (not c.startswith('model:') or st.get('wanted', True)) for c, _n, st in needs)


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
