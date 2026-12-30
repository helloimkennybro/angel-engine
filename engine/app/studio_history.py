"""Undo, redo and the emergency reset for everything the editors write.

It does not wrap each editor. It watches the user's data files (the tweaks in data/overrides/<id>.json, the voice layer,
the interface values, the saved animations, character.json) and keeps a snapshot of them. After any change the files
differ from the snapshot, and (before, after) is one undo step; edits that follow each other within a moment (dragging a
slider) are one step. Undo and redo write the snapshot back through engine/safe_io.py, so the app reloads exactly as if the
user had made the change by hand, and every feature of every tab is reversible without each one having to know about it.

Soft-deleted voice clips live in voices/.trash until the next Studio session; an undo moves them back.
The red "Reset all" button (two clicks) saves a copy of everything to data/backups/ first, then removes every tweak, the
user layer of the voice, the interface values and the saved animations: the character is exactly what ships again.
Audio files you added stay where they are. character.json itself is never reset (it can be undone).
"""
import json
import math
import os
import sys
import time

import arcade

from engine import pack, paths, safe_io
from engine.app import ui_params

KEEP = 200               # undo steps kept
MERGE = 0.9              # edits closer together than this (s) are one step
POLL = 0.25


def install(cls, S):
    a, inside = S.a, S.inside

    def icon_undo(cx, cy, color, mirror):
        """A circular arrow (undo; mirrored: redo)."""
        m = -1 if mirror else 1
        pts = []
        for i in range(0, 15):
            ang = math.radians(50 + i * 17)
            pts.append((cx + m * math.cos(ang) * 6.5, cy + math.sin(ang) * 6.5))
        for p, q in zip(pts, pts[1:]):
            arcade.draw_line(p[0], p[1], q[0], q[1], color, 1.7)
        hx, hy = pts[0]
        arcade.draw_triangle_filled(hx + m * 1.5, hy + 4.8, hx - m * 4.2, hy + 0.4, hx + m * 4.6, hy - 1.0, color)

    class HistoryMixin:

        # ---------------------------------------------------------------- what is watched

        def h_paths(self):
            pk = pack.current()
            out = [pack.override_file(pk.id), ui_params.PATH, pk.path('character.json')]
            vc = sys.modules.get('voice_config')             # (imported by studio_forms, which this module follows)
            try:
                conf, _, _ = self.v_paths()
                if vc is not None:
                    out.append(vc.user_path(conf))
            except (KeyError, AttributeError):
                pass
            folder = pk.path('animations')
            if os.path.isdir(folder):
                out += [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.endswith('.json')]
            return out

        @staticmethod
        def h_sig_of(path):
            try:
                st = os.stat(path)
                return (st.st_mtime_ns, st.st_size)
            except OSError:
                return None

        @staticmethod
        def h_read(path):
            try:
                with open(path, encoding='utf-8') as f:
                    return f.read()
            except OSError:
                return None

        def h_signature(self):
            names = set(self.h_paths()) | set(self.h_snap)
            return {p: self.h_sig_of(p) for p in names}

        def hist_init(self):
            self.h_undo, self.h_redo = [], []
            self.h_next, self.h_note, self.h_armed = 0.0, None, 0.0
            self.h_snap, self.h_sig = {}, {}
            sig = self.h_signature()
            self.h_snap = {p: (self.h_read(p) if s is not None else None) for p, s in sig.items()}
            self.h_sig = sig
            try:                                             # a new session: nothing is left to bring back from before
                _, rec, _ = self.v_paths()
                safe_io.empty_trash(rec)
            except (KeyError, AttributeError, OSError, PermissionError):
                pass

        # ---------------------------------------------------------------- recording

        def h_label(self, before, after):
            parts = []
            ov = pack.override_file(pack.current().id)
            for p in sorted(set(before) | set(after)):
                if before.get(p) == after.get(p):
                    continue
                name = os.path.basename(p)
                if p == ov:
                    try:
                        b, c = json.loads(before.get(p) or '{}'), json.loads(after.get(p) or '{}')
                        keys = sorted(k for k in set(b) | set(c) if b.get(k) != c.get(k))
                    except ValueError:
                        keys = []
                    parts.append('tweak: ' + ', '.join(keys[:2]) if keys else 'tweaks')
                elif name == 'ui_params.json':
                    parts.append('interface look')
                elif name.endswith('.user.json'):
                    parts.append('voice')
                elif name == 'character.json':
                    parts.append('character.json')
                else:
                    state = 'deleted' if after.get(p) is None else ('saved' if before.get(p) is not None else 'new')
                    parts.append(f'animation {name[:-5]} {state}')
            return ' + '.join(parts[:2]) or 'change'

        def hist_tick(self, dt):
            now = time.perf_counter()
            if now < self.h_next:
                return
            self.h_next = now + POLL
            sig = self.h_signature()
            if sig == self.h_sig:
                return
            snap = {p: (self.h_snap.get(p) if (self.h_sig.get(p) == s and p in self.h_snap) else
                        (self.h_read(p) if s is not None else None)) for p, s in sig.items()}
            if snap != self.h_snap:
                label = self.h_note or self.h_label(self.h_snap, snap)
                last = self.h_undo[-1] if self.h_undo else None
                if last and not self.h_note and now - last['t'] < MERGE and last['label'] == label:
                    last['after'], last['t'] = snap, now
                else:
                    self.h_undo.append({'label': label, 'before': self.h_snap, 'after': snap, 't': now})
                    del self.h_undo[:-KEEP]
                self.h_redo.clear()
            self.h_note = None
            self.h_snap, self.h_sig = snap, sig

        # ---------------------------------------------------------------- undo / redo / reset

        def h_restore(self, snap):
            """Write a snapshot back: files it has get its text, files it lacks are removed."""
            for p in sorted(set(self.h_snap) | set(snap) | set(self.h_paths())):
                want, have = snap.get(p), self.h_read(p)
                if want == have:
                    continue
                if want is None:
                    safe_io.remove(p)
                else:
                    safe_io.write_text(p, want)
            try:                                              # clips deleted since come back from the trash
                conf, rec, _ = self.v_paths()
                user = json.loads(snap.get(sys.modules['voice_config'].user_path(conf)) or '{}')
                for rel in (user.get('_user_clips') or {}):
                    if not os.path.isfile(os.path.join(rec, rel)):
                        safe_io.unstash(rel, rec)
            except (KeyError, AttributeError, ValueError, OSError, PermissionError):
                pass
            folder = pack.current().path('animations')
            try:
                safe_io.prune(folder, pack.current().dir)
            except (OSError, PermissionError):
                pass
            sig = self.h_signature()
            self.h_snap = {p: (self.h_read(p) if s is not None else None) for p, s in sig.items()}
            self.h_sig = sig
            self.h_refresh()

        def h_refresh(self):
            try:
                self.win.reload_config()
            except Exception:                                  # noqa: BLE001  (a half-written edit must not crash the Studio)
                pass
            if hasattr(self, 'pose_reload'):
                self.pose_reload()
            try:
                self.v_load(force=True)
            except (KeyError, AttributeError, OSError):
                pass

        def hist_undo(self):
            self.hist_tick(0)
            if not self.h_undo:
                self.toast('Nothing to undo.')
                return False
            e = self.h_undo.pop()
            try:
                self.h_restore(e['before'])
            except (OSError, PermissionError) as err:
                self.h_undo.append(e)
                self.toast(f'Could not undo: {err}')
                return False
            self.h_redo.append(e)
            self.toast('Undid: ' + e['label'])
            return True

        def hist_redo(self):
            self.hist_tick(0)
            if not self.h_redo:
                self.toast('Nothing to redo.')
                return False
            e = self.h_redo.pop()
            try:
                self.h_restore(e['after'])
            except (OSError, PermissionError) as err:
                self.h_redo.append(e)
                self.toast(f'Could not redo: {err}')
                return False
            self.h_undo.append(e)
            self.toast('Redid: ' + e['label'])
            return True

        def hist_reset_all(self):
            now = time.perf_counter()
            if now > self.h_armed:                              # the first click only arms it
                self.h_armed = now + 4.0
                self.toast('Click Reset all again to confirm. Undo brings everything back.')
                return False
            self.h_armed = 0.0
            self.hist_tick(0)
            pk = pack.current()
            keep = {p: t for p, t in self.h_snap.items() if t is not None and os.path.basename(p) != 'character.json'}
            if not keep:
                self.toast('Nothing to reset: she is exactly what ships.')
                return False
            try:
                stamp = time.strftime('%Y%m%d-%H%M%S')
                safe_io.write_text(os.path.join(paths.DATA, 'backups', f'{pk.id}-{stamp}.json'),
                                   json.dumps({os.path.relpath(p, paths.GAME): t for p, t in keep.items()},
                                              ensure_ascii=False, indent=1))
                self.h_note = 'Reset all'
                for p in keep:
                    safe_io.remove(p)
                try:
                    safe_io.prune(pk.path('animations'), pk.dir)
                except (OSError, PermissionError):
                    pass
            except (OSError, PermissionError) as err:
                self.toast(f'Not reset: {err}')
                return False
            self.h_next = 0.0
            self.hist_tick(0)
            self.h_refresh()
            self.toast('Back to what ships. Undo restores it; a copy is in data/backups.')
            return True

        # ---------------------------------------------------------------- the buttons (right end of the tab strip)

        def hist_buttons(self, w, y0, h):
            """Undo, Redo and the red Reset all, at the right end of the strip. Returns the x where they begin."""
            cy = (y0 + h) / 2
            can_undo, can_redo = bool(self.h_undo), bool(self.h_redo)
            armed = time.perf_counter() < self.h_armed
            rw = 118 if armed else 88
            r_reset = (w - 22 - rw, cy - 15, w - 22, cy + 15)
            hot = inside(self.mx, self.my, r_reset)
            self.rr(*r_reset, 15, (214, 60, 52, 235) if armed else ((190, 54, 48, 235) if hot else (150, 44, 42, 215)),
                    (255, 140, 130, 120), 1.0, gloss=0.4)
            self.txt('hreset', 'Click again' if armed else 'Reset all', (r_reset[0] + r_reset[2]) / 2, cy, 11, (255, 255, 255),
                     True, 'center', 'center')
            self.hit(r_reset, lambda x_, y_: self.hist_reset_all())
            x = r_reset[0] - 10
            for mirror, enabled, cb in ((False, can_redo, self.hist_redo), (True, can_undo, self.hist_undo)):
                box = (x - 32, cy - 15, x, cy + 15)
                hot = inside(self.mx, self.my, box) and enabled
                self.rr(*box, 15, (255, 255, 255, 40 if hot else (16 if enabled else 6)))
                icon_undo((box[0] + box[2]) / 2, cy, (235, 235, 235, 255) if enabled else (140, 140, 140, 110), mirror)
                self.hit(box, lambda x_, y_, cb=cb: cb())
                x = box[0] - 6
            return x

    for name, fn in vars(HistoryMixin).items():
        if callable(fn) or isinstance(fn, staticmethod):
            setattr(cls, name, fn)
