"""The Studio's Mind, Voice and App tabs, and the text-area widget they share.

Mind   the character's persona text, rules, sampler settings, examples and app wording (character.json, as tweaks)
Voice  her emotion presets, the clip library, supplementary datasets and the sampler (voices/voice.user.json)
App    the interface's look and motion (data/ui_params.json)

Every edit is data. Nothing here writes engine code (engine/safe_io.py refuses it): tweaks go to data/overrides/<id>.json,
the voice layer to characters/<id>/voices/, the interface values to data/ui_params.json, new clips to the voices folder.
"""
import json
import os
import re
import sys
import time
import unicodedata

import arcade
import pyglet

from engine import pack, paths, safe_io
from engine.app import pick, studio_data as sd, ui_params
from engine.app.audio import load_media

sys.path.insert(0, os.path.join(paths.VOICE, 'tts'))
import voice_config  # noqa: E402  (plain Python; the voice process uses the same module)


def install(cls, S):
    a, inside, Buf = S.a, S.inside, S.Buf

    class FBuf(Buf):
        """A text field that commits when you press Enter or click away (one write per edit, not per key)."""

        def __init__(self, text='', commit=None):
            super().__init__(text)
            self.orig, self.commit, self.cpl = text, commit, 40

        def load(self, text):
            self.set(text)
            self.orig = text

    def width_est(ch, size):
        return size * (1.06 if unicodedata.east_asian_width(ch) in 'WF' else 0.62)

    def wrap(text, width, size):
        """[(start, end)] of the wrapped lines of text (an estimate of the width of each letter; breaks at spaces)."""
        out, start, x, last_space = [], 0, 0.0, -1
        for i, ch in enumerate(text):
            w = width_est(ch, size)
            if ch == ' ':
                last_space = i
            if x + w > width and i > start:
                cut = last_space + 1 if last_space >= start and ch != ' ' else i
                out.append((start, cut))
                start, x, last_space = cut, sum(width_est(c, size) for c in text[cut:i]), -1
            x += w
        out.append((start, len(text)))
        return out

    class FormsMixin:

        # ------------------------------------------------------------------ shared: fields that commit

        def forms_init(self):
            self.fbufs = {}
            self.vpreview = None
            self.v_emotion = 0
            self.v_filter = FBuf('')
            self.v_dataset = FBuf('my_voice')
            self.v_newemo = FBuf('')
            self.v_state = None
            self.v_stamp = None
            self.v_status = ''
            self.v_target = None
            self.m_ex = 0

        def fbuf(self, key, text, commit=None):
            b = self.fbufs.get(key)
            if b is None:
                b = self.fbufs[key] = FBuf(text, commit)
            b.commit = commit
            if not b.focus and b.orig != text:
                b.load(text)
            return b

        def form_blur(self, keep=None):
            """Commit the text field that was being edited (if it changed) when focus moves elsewhere."""
            for b in list(self.fbufs.values()) + [self.v_filter, self.v_dataset, self.v_newemo]:
                if b is keep or not b.focus:
                    continue
                b.focus = False
                if b.commit is not None and b.text != b.orig:
                    b.commit(b.text)
                    b.orig = b.text

        def form_enter(self, buf):
            if isinstance(buf, FBuf):
                buf.focus = False
                self.focus_buf = None
                if buf.commit is not None and buf.text != buf.orig:
                    buf.commit(buf.text)
                    buf.orig = buf.text
                return True
            return False

        def area(self, rect, buf, key, placeholder=''):
            """A wrapped, editable paragraph. Click to type; Enter or a click elsewhere keeps it."""
            l, b, r, t = rect
            self.rr(*rect, 6, S.FIELD_IN, S.BLUE_HOT if buf.focus else (70, 70, 70), 1.6 if buf.focus else 1.0)
            size, lead = 11.5, 16.0
            width = r - l - 34
            text = buf.lines[0]
            buf.cpl = max(8, int(width / (size * 0.62)))
            rows = wrap(text, width, size)
            if not text and not buf.focus:
                self.txt(('ar', key, 'ph'), placeholder, l + 12, t - 14, size, (110, 110, 110), False, 'left', 'center')
            for i, (s0, s1) in enumerate(rows):
                y = t - 14 - i * lead
                if y < b + 4:
                    break
                self.txt(('ar', key, i), text[s0:s1].rstrip(), l + 12, y, size, S.TEXT, False, 'left', 'center')
            if buf.focus and int((time.perf_counter() - self.t0) * 2) % 2 == 0:
                for i, (s0, s1) in enumerate(rows):
                    if s0 <= buf.col <= s1 or i == len(rows) - 1:
                        y = t - 14 - i * lead
                        probe = self.txt(('ar', key, 'cur'), text[s0:buf.col], l + 12, y, size, a(S.TEXT, 0), False, 'left',
                                         'center')
                        cx = l + 12 + probe.content_width
                        arcade.draw_line(cx + 1, y - 8, cx + 1, y + 8, S.TEXT, 1.4)
                        break

            def click(x, y):
                self.form_blur(keep=buf)
                self.focus_buf = buf
                for o in (self.anim_filter, self.clip_name, self.line_buf, self.json) + tuple(self.extra_bufs):
                    o.focus = o is buf
                i = min(max(int((t - 6 - y) / lead), 0), len(rows) - 1)
                s0, s1 = rows[i]
                col = s0
                acc = 0.0
                for k in range(s0, s1):
                    acc += width_est(text[k], size)
                    if acc - width_est(text[k], size) / 2 > x - l - 12:
                        break
                    col = k + 1
                buf.col, buf.sel_all = min(col, len(text)), False
            self.hit(rect, click, 'text')

        def form_field(self, row, key, text, commit, placeholder=''):
            buf = self.fbuf(key, text, commit)
            self.field(row, buf, placeholder, key)
            return buf

        def form_area(self, height, key, text, commit, placeholder=''):
            buf = self.fbuf(key, text, commit)
            self.area(self.row(height, 6), buf, key, placeholder)
            return buf

        def label(self, text, key):
            r = self.row(16, 0)
            self.txt(('lb', key), text, r[0], (r[1] + r[3]) / 2, 10, S.MUTED, False, 'left', 'center')

        def over_dot(self, row, path, reset=None):
            """An orange dot at the end of a row: this value is yours, click to forget it."""
            if sd.is_overridden(self.cid, path):
                arcade.draw_circle_filled(row[2] - 2, row[3] - 9, 4.2, S.ORANGE, 14)
                self.hit((row[2] - 14, row[3] - 18, row[2] + 6, row[3]), lambda x, y: self.reset(path))

        # ------------------------------------------------------------------ Mind

        def _tab_mind(self):
            l, b, r, t = self.panel
            cfg = pack.current().cfg
            P = cfg.get('persona') if isinstance(cfg.get('persona'), dict) else {}
            self.begin_list('mind', (l, b + 8, r, t - 10))
            bufs = []
            self.heading('Who she is', 'mw')
            for key, title, h in (('who', 'Who she is', 112), ('speaking_style', 'How she speaks', 96),
                                  ('language', 'Language rule', 84), ('emotion_tag_protocol', 'How she tags emotions', 96)):
                self.label(title, ('ml', key))
                row_top = self.list_y
                bufs.append(self.form_area(h, ('mind', key), str(P.get(key, '')),
                                           lambda v, k=key: self.commit(('persona', k), v)))
                self.over_dot((self.list_rect[0] + 6, row_top - h, self.list_rect[2] - 8, row_top), ('persona', key))
            self.heading('Rules she always follows', 'mr')
            rules = list(P.get('rules') or [])
            self.paragraph('mrn', 'One rule per box, added to every request after her voice examples. Empty a box to drop it.')
            for i, rule in enumerate(rules):
                bufs.append(self.form_area(96, ('mind', 'rule', i), str(rule), lambda v, i=i: self._set_rule(i, v)))
            self.button(self.row(30, 6), 'Add a rule', lambda: self.commit(('persona', 'rules'), rules + ['New rule.']))
            self.heading('How she writes', 'mg')
            from engine.llm import config as llm_config
            base = llm_config.DEFAULT_CONFIG['params'].copy()
            try:
                base.update(llm_config.load_config()['params'])
            except Exception:
                pass
            gen = P.get('generation') if isinstance(P.get('generation'), dict) else {}
            self.paragraph('mgn', 'Her own settings. A value you set here wins over Settings > Model for her; the orange dot '
                                  'gives it back.')
            for key, label, lo, hi, step, fmt in (('temperature', 'Randomness', 0.0, 2.0, 0.05, '%.2f'),
                                                   ('top_p', 'Top p', 0.05, 1.0, 0.01, '%.2f'),
                                                   ('repetition_penalty', 'Repetition penalty', 1.0, 1.6, 0.01, '%.2f'),
                                                   ('max_tokens', 'Longest reply (tokens)', 16, 1024, 1, '%d'),
                                                   ('context', 'Memory (tokens, needs a model reload)', 512, 16384, 64, '%d')):
                row = self.row(34, 2)
                cur = gen.get(key, base.get(key, lo))
                self.slider(row, label, '', cur, lo, hi, step, ('mgs', key),
                            lambda v, k=key: self.commit(('persona', 'generation', k), v), fmt)
                self.over_dot(row, ('persona', 'generation', key))
            stop = gen.get('stop', base.get('stop', []))
            self.label('Stop at (comma separated)', 'mst')
            bufs.append(self.form_field(self.row(28, 6), ('mind', 'stop'), ', '.join(stop),
                                        lambda v: self.commit(('persona', 'generation', 'stop'),
                                                              [x.strip() for x in v.split(',') if x.strip()]),
                                        '<|im_start|>user, …'))
            self.heading('Replies she imitates', 'me')
            exs = [list(x) for x in (cfg.get('brain', {}).get('examples') or []) if isinstance(x, (list, tuple)) and len(x) == 2]
            self.paragraph('men', 'Small models follow an example far better than an instruction. Each pair is something the '
                                  'user says and the reply she should give, tags and all.')
            for i, (u, rp) in enumerate(exs):
                self.label(f'Example {i + 1}: the user says', ('mex', i, 'u'))
                bufs.append(self.form_area(56, ('mind', 'exu', i), u, lambda v, i=i: self._set_example(exs, i, 0, v)))
                self.label('she replies', ('mex', i, 'r'))
                bufs.append(self.form_area(110, ('mind', 'exr', i), rp, lambda v, i=i: self._set_example(exs, i, 1, v)))
                self.button(self.row(26, 8), f'Remove example {i + 1}', lambda i=i: self._drop_example(exs, i), danger=True)
            self.button(self.row(30, 6), 'Add an example',
                        lambda: self.commit(('brain', 'examples'), exs + [['Hello.', '[warm 0.5] こんにちは。 ⟨⟩ Hello.']]))
            self.heading('Speech to voice and face', 'mv')
            for p in sd.params(cfg, 'brain') + sd.params(cfg, 'persona')[:0]:
                if p.path[:2] == ('brain', 'examples'):
                    continue
                row = self.row(46 if p.note else 34, 3)
                if p.kind == 'bool':
                    self.toggle(row, p.label, p.note, bool(p.value), ('mb', p.path), lambda v, p=p: self.commit(p.path, v))
                else:
                    self.slider(row, p.group + ': ' + p.label if p.group and p.group != p.label else p.label, p.note, p.value,
                                p.lo, p.hi, p.step, ('mb', p.path), lambda v, p=p: self.commit(p.path, v),
                                '%d' if p.kind == 'int' else '%.4g',
                                (lambda p=p: self.reset(p.path)) if sd.is_overridden(self.cid, p.path) else None)
            self.heading('Words in the app', 'mu')
            U = cfg.get('ui') if isinstance(cfg.get('ui'), dict) else {}
            for key in sorted(k for k, v in U.items() if isinstance(v, str) and not k.startswith('_')):
                self.label(sd.human(key), ('mul', key))
                row = self.row(28, 6)
                bufs.append(self.form_field(row, ('mind', 'ui', key), U[key], lambda v, k=key: self.commit(('ui', k), v)))
                self.over_dot(row, ('ui', key))
            self.end_list()
            self.extra_bufs = tuple(bufs)

        def _set_rule(self, i, v):
            rules = list((pack.current().cfg.get('persona') or {}).get('rules') or [])
            if i < len(rules):
                rules[i] = v
            self.commit(('persona', 'rules'), [x for x in rules if x.strip()])

        def _set_example(self, exs, i, j, v):
            exs[i][j] = v
            self.commit(('brain', 'examples'), exs)

        def _drop_example(self, exs, i):
            self.commit(('brain', 'examples'), exs[:i] + exs[i + 1:])

        # ------------------------------------------------------------------ Voice (voices/voice.user.json)

        def v_paths(self):
            v = pack.current().cfg['voice']
            return v['config'], v['recordings'], v['manifest']

        def v_load(self, force=False):
            conf, rec, man = self.v_paths()
            st = voice_config.stamp(conf)
            if force or st != self.v_stamp or self.v_state is None:
                merged, user = voice_config.load(conf)
                durations = {}
                for f, m in voice_config.read_json(man).items():
                    durations[f] = (m or {}).get('duration', 0.0)
                files = sorted(f for f in os.listdir(rec) if voice_config.is_audio(f)) if os.path.isdir(rec) else []
                self.v_state = {'merged': merged, 'user': user, 'durations': durations, 'files': files}
                self.v_stamp = st
            return self.v_state

        def v_write(self, user):
            conf, _, _ = self.v_paths()
            user = {k: v for k, v in user.items() if v not in ({}, [])}
            path = voice_config.user_path(conf)
            if user:
                safe_io.write_text(path, json.dumps(user, ensure_ascii=False, indent=1))
            else:
                safe_io.remove(path)
            self.v_load(force=True)

        def v_edit(self, fn):
            st = self.v_load()
            user = json.loads(json.dumps(st['user']))
            try:
                fn(user, st['merged'])
                self.v_write(user)
            except (OSError, PermissionError, ValueError) as e:
                self.toast(f'Voice not changed: {e}')

        def v_preview(self, rel):
            _, rec, _ = self.v_paths()
            path = os.path.join(rec, rel)
            try:
                if self.vpreview is not None:
                    self.vpreview.pause()
                self.vpreview = load_media(path).play()
            except Exception as e:
                self.toast(f'Cannot play that clip: {e}')

        def v_duration(self, path):
            try:
                return float(pyglet.media.load(path, streaming=False).duration)
            except Exception:
                import subprocess
                import numpy as np
                import imageio_ffmpeg
                out = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-v', 'error', '-i', path, '-f', 'f32le', '-ac', '1',
                                      '-ar', '16000', '-'], capture_output=True, stdin=subprocess.DEVNULL)
                if out.returncode != 0:
                    raise ValueError('that file is not audio I can read')
                return len(np.frombuffer(out.stdout, dtype=np.float32)) / 16000.0

        def v_add_clip(self, src):
            if not src:
                return
            name = re.sub(r'[^A-Za-z0-9_-]+', '_', self.v_dataset.lines[0].strip()) or 'my_voice'
            base = re.sub(r'[^A-Za-z0-9_.-]+', '_', os.path.basename(src))
            rel = f'user/{name}/{base}'
            _, rec, _ = self.v_paths()
            try:
                dur = self.v_duration(src)
                if dur < 1.0:
                    raise ValueError('that clip is under a second long')
                safe_io.copy_in(src, os.path.join(rec, rel))
            except (OSError, ValueError, PermissionError) as e:
                self.toast(f'Not added: {e}')
                return

            def edit(user, merged):
                user.setdefault('_datasets', {}).setdefault(name, {'enabled': True})
                user.setdefault('_user_clips', {})[rel] = {'duration': round(dur, 2), 'dataset': name, 'base': True,
                                                           'transcript': ''}
            self.v_edit(edit)
            self.toast(f'Added {base} ({dur:.1f} s) to "{name}".')

        def v_remove_clip(self, rel):
            _, rec, _ = self.v_paths()

            def edit(user, merged):
                user.get('_user_clips', {}).pop(rel, None)
                for k, v in list(user.items()):
                    if isinstance(v, dict) and isinstance(v.get('refs'), list):
                        v['refs'] = [x for x in v['refs'] if x != rel] or merged.get(k, {}).get('refs', [])
                safe_io.stash(os.path.join(rec, rel), rec)          # (soft delete: Undo brings the file back)
                safe_io.prune(os.path.dirname(os.path.join(rec, rel)), rec)
            self.v_edit(edit)

        def v_drop_dataset(self, name):
            st = self.v_load()
            for rel, m in list(st['merged'].get('_user_clips', {}).items()):
                if m.get('dataset') == name:
                    self.v_remove_clip(rel)

            def edit(user, merged):
                user.get('_datasets', {}).pop(name, None)
            self.v_edit(edit)

        def _tab_voice(self):
            l, b, r, t = self.panel
            st = self.v_load()
            merged, user = st['merged'], st['user']
            self.begin_list('voice', (l, b + 8, r, t - 10))
            bufs = [self.v_filter, self.v_dataset, self.v_newemo]
            self.heading('How she sounds', 'vs')
            self.paragraph('vsn', 'Applies from her next sentence. The shipped voice files are never edited: your changes '
                                  'live in voices/voice.user.json and reset with the orange dot.')

            def setting(key, label, note, lo, hi, step, default, fmt, tag=''):
                row = self.row(46, 3)
                cur = float(merged.get(key, default))
                self.slider(row, label, note, cur, lo, hi, step, ('vset', key),
                            lambda v, key=key: self.v_edit(lambda u, m: u.__setitem__(key, v)), fmt,
                            (lambda key=key: self.v_edit(lambda u, m: u.pop(key, None))) if key in user else None, tag)
            setting('_steps', 'Quality steps', 'Cleaner but slower. 8 ships.', 1, 24, 1, 8, '%d')
            setting('_duration_scale', 'Speaking pace', 'Above 1 slower, below 1 faster.', 0.6, 1.6, 0.01, 1.0, '%.2f', 'x')
            setting('_ref_seconds', 'Reference length', 'Seconds of her voice each line hears.', 8, 60, 1, 30.0,
                    '%d', ' s')
            self.label('Warm-up line (spoken silently when the voice starts)', 'vwl')
            bufs.append(self.form_field(self.row(28, 6), ('voice', 'warm'), merged.get('_warmup', ''),
                                        lambda v: self.v_edit(lambda u, m: u.__setitem__('_warmup', v)), 'Warm-up'))

            names = sorted(k for k in merged if not k.startswith('_'))
            self.v_emotion %= max(len(names), 1)
            emo = names[self.v_emotion]
            preset = merged[emo]
            self.heading('Emotion: ' + emo, 've')
            self.stepper(self.row(30, 4), 'Emotion', emo + ('  (yours)' if emo in user and user[emo] is not None else ''),
                         lambda: setattr(self, 'v_emotion', self.v_emotion - 1),
                         lambda: setattr(self, 'v_emotion', self.v_emotion + 1), 'vemo')
            self.label('Delivery caption (Japanese, emotion only)', 'vcap')
            bufs.append(self.form_field(self.row(28, 6), ('voice', 'cap', emo), preset.get('caption') or '',
                                        lambda v, e=emo: self.v_edit(lambda u, m: u.setdefault(e, {}).__setitem__('caption', v or None)),
                                        'none'))
            self.label('Style emoji', 'vem')
            bufs.append(self.form_field(self.row(28, 6), ('voice', 'emo', emo), preset.get('emoji') or '',
                                        lambda v, e=emo: self.v_edit(lambda u, m: u.setdefault(e, {}).__setitem__('emoji', v or None)),
                                        'none'))
            self.label('Reference clips (her voice for this emotion)', 'vrf')
            refs = list(preset.get('refs') or [])
            for i, ref in enumerate(refs):
                row = self.row(26, 3)
                self.rr(*row, 5, S.FIELD)
                self.txt(('vr', emo, i), self.fit(('vrf', emo, ref), ref, row[2] - row[0] - 80, 10.5), row[0] + 10,
                         (row[1] + row[3]) / 2, 10.5, S.TEXT, False, 'left', 'center')
                play = (row[2] - 66, row[1] + 2, row[2] - 36, row[3] - 2)
                drop = (row[2] - 32, row[1] + 2, row[2] - 4, row[3] - 2)
                for box, glyph, cb in ((play, '▶', lambda x, y, ref=ref: self.v_preview(voice_config.clip_file(merged.get('_clip_name', '%s.ogg'), ref))),
                                       (drop, '✕', lambda x, y, i=i: self._v_drop_ref(emo, refs, i))):
                    self.rr(*box, 4, S.FIELD_HOT if inside(self.mx, self.my, box) and self.panel_visible(box) else S.FIELD)
                    self.txt(('vrb', emo, i, glyph), glyph, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, 10, S.TEXT, False,
                             'center', 'center')
                    self.hit(box, cb)
            self.paragraph('vrh', 'Add clips from the library below with “+ ref”. The first ones lead the reference.')
            row = self.row(30, 6)
            half = (row[2] - row[0] - 6) / 2
            self.button((row[0], row[1], row[0] + half, row[3]), 'Reset this emotion',
                        lambda e=emo: self.v_edit(lambda u, m: u.pop(e, None)), danger=emo in user)
            self.button((row[0] + half + 6, row[1], row[2], row[3]), 'Remove emotion',
                        lambda e=emo: self._v_remove_emotion(e), danger=True)
            self.label('New emotion (a name her replies can tag; it starts as a copy of neutral)', 'vne')
            row = self.row(28, 6)
            bufs[2].commit = None
            self.field((row[0], row[1], row[2] - 96, row[3]), self.v_newemo, 'name', 'vnew')
            self.button((row[2] - 90, row[1], row[2], row[3]), 'Add', self._v_new_emotion)

            self.heading('Clip library', 'vl')
            self.paragraph('vln', 'Everything she can learn her voice from: her own recordings and the clips you add.')
            row = self.row(28, 6)
            self.field(row, self.v_filter, 'Search clips…', 'vflt')
            flt = self.v_filter.lines[0].lower().strip()
            mine = merged.get('_user_clips') or {}
            lib = [(f, st['durations'].get(f, 0.0), False) for f in st['files']] + \
                  [(p, m.get('duration', 0.0), True) for p, m in sorted(mine.items())]
            shown = [x for x in lib if flt in x[0].lower()]
            for rel, dur, own in shown[:300]:
                row = self.row(24, 2)
                if row[1] > self.list_rect[3] or row[3] < self.list_rect[1]:
                    continue
                hot = inside(self.mx, self.my, row) and self.panel_visible(row)
                if hot:
                    self.rr(*row, 4, (255, 255, 255, 14))
                self.txt(('vc', rel), self.fit(('vcf', rel), rel, row[2] - row[0] - 150, 10), row[0] + 6, (row[1] + row[3]) / 2,
                         10, S.ORANGE if own else S.TEXT, False, 'left', 'center')
                self.txt(('vcd', rel), '%.1fs' % dur, row[2] - 140, (row[1] + row[3]) / 2, 9.5, S.MUTED, False, 'right', 'center')
                for x0, glyph, cb in ((row[2] - 130, '▶', lambda x, y, rel=rel: self.v_preview(rel)),
                                      (row[2] - 98, '+ ref', lambda x, y, rel=rel: self._v_add_ref(emo, refs, rel)),
                                      (row[2] - 26, '✕', lambda x, y, rel=rel: self.v_remove_clip(rel))):
                    if glyph == '✕' and not own:
                        continue
                    w = {'▶': 28, '+ ref': 66, '✕': 24}[glyph]
                    box = (x0, row[1] + 1, x0 + w, row[3] - 1)
                    self.rr(*box, 4, S.FIELD_HOT if inside(self.mx, self.my, box) and self.panel_visible(box) else S.FIELD)
                    self.txt(('vcb', rel, glyph), glyph, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, 9.5, S.TEXT, False,
                             'center', 'center')
                    self.hit(box, cb)

            self.heading('Your datasets', 'vd')
            self.paragraph('vdn', 'A dataset is a set of extra clips, for example another character you want to blend in, or '
                                  'more of her. Clips in a switched-on dataset join the pool every reference is topped up from.')
            self.label('Add clips to the dataset named', 'vdl')
            row = self.row(28, 6)
            self.field(row, self.v_dataset, 'my_voice', 'vdset')
            row = self.row(30, 6)
            self.button(row, 'Choose an audio file to add…',
                        lambda: pick.pick_file('audio', 'Choose a voice clip (a second or longer, one speaker)',
                                               self.v_add_clip) or self.toast('A file dialog is already open.'), True)
            for name, info in sorted((merged.get('_datasets') or {}).items()):
                count = sum(1 for m in mine.values() if m.get('dataset') == name)
                secs = sum(m.get('duration', 0.0) for m in mine.values() if m.get('dataset') == name)
                row = self.row(34, 4)
                self.toggle(row, name, f'{count} clips, {secs:.0f} s', bool(info.get('enabled', True)), ('vds', name),
                            lambda v, name=name: self.v_edit(lambda u, m: u.setdefault('_datasets', {}).setdefault(
                                name, {}).__setitem__('enabled', v)))
                box = (row[2] - 90, row[1] + 4, row[2], row[3] - 4)
                self.button(box, 'Delete', lambda name=name: self.v_drop_dataset(name), danger=True)
            self.end_list()
            self.extra_bufs = tuple(bufs)

        def _v_drop_ref(self, emo, refs, i):
            if len(refs) <= 1:
                self.toast('An emotion needs at least one reference clip.')
                return
            new = refs[:i] + refs[i + 1:]
            self.v_edit(lambda u, m: u.setdefault(emo, {}).__setitem__('refs', new))

        def _v_add_ref(self, emo, refs, rel):
            if rel in refs:
                self.toast('Already a reference of this emotion.')
                return
            self.v_edit(lambda u, m: u.setdefault(emo, {}).__setitem__('refs', refs + [rel]))
            self.toast(f'Added to {emo}.')

        def _v_remove_emotion(self, emo):
            if emo == 'neutral':
                self.toast('Neutral is the base of every emotion and cannot be removed.')
                return
            self.v_edit(lambda u, m: u.__setitem__(emo, None))

        def _v_new_emotion(self):
            name = re.sub(r'[^a-z_]+', '_', self.v_newemo.lines[0].strip().lower()).strip('_')
            if not name:
                self.toast('Type a name first (letters and underscores).')
                return
            st = self.v_load()
            if name in st['merged']:
                self.toast('That emotion exists already.')
                return
            neutral = st['merged']['neutral']
            self.v_edit(lambda u, m: u.__setitem__(name, {'refs': list(neutral.get('refs', [])), 'caption': None, 'emoji': None}))
            self.v_newemo.set('')
            self.v_emotion = sorted(k for k in self.v_load()['merged'] if not k.startswith('_')).index(name)

        # ------------------------------------------------------------------ App (data/ui_params.json)

        def _tab_app(self):
            l, b, r, t = self.panel
            cur = ui_params.load()
            self.begin_list('app', (l, b + 56, r, t - 10))
            group = None
            self.paragraph('apn', 'How the interface looks and moves, as multipliers: 1.0 is what ships. It applies live in '
                                  'the app window; nothing here changes the program.')
            for g, key, label, note, lo, hi, default in ui_params.SCHEMA:
                if g != group:
                    group = g
                    self.heading(g, ('ag', g))
                row = self.row(46, 3)
                over = abs(cur[key] - default) > 1e-9
                self.slider(row, label, note, cur[key], lo, hi, 0.01, ('ap', key), lambda v, k=key: self._app_set(k, v), '%.2f',
                            (lambda k=key: self._app_set(k, None)) if over else None, '×')
            self.end_list()
            self.button((l + 18, b + 12, r - 18, b + 46), 'Reset the interface to the default look', lambda: self._app_reset(),
                        danger=True)

        def _app_set(self, key, value):
            cur = ui_params.load()
            if value is None:
                cur[key] = ui_params.KEYS[key][2]
            else:
                cur[key] = value
            sparse = {k: round(v, 4) for k, v in cur.items() if abs(v - ui_params.KEYS[k][2]) > 1e-9}
            try:
                if sparse:
                    safe_io.write_text(ui_params.PATH, json.dumps(sparse, indent=1))
                else:
                    safe_io.remove(ui_params.PATH)
            except (OSError, PermissionError) as e:
                self.toast(f'Not saved: {e}')

        def _app_reset(self):
            try:
                safe_io.remove(ui_params.PATH)
            except (OSError, PermissionError) as e:
                self.toast(f'Not reset: {e}')

    for name, fn in vars(FormsMixin).items():
        if callable(fn) and not name.startswith('__'):
            setattr(cls, name, fn)
    cls.FBuf = FBuf
