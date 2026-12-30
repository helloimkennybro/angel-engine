"""The Studio's Pose tab: move the rig yourself, like Blender, and save it as an animation.

Pick a bone (click it in the scene or in the list), drag it with the Rotate / Move / Scale tool, and a key is written at
the playhead (auto-key). The timeline at the bottom of the scene shows the keys; drag the ruler to scrub, drag a key to
retime it. Every key says how it eases into the next one (Linear, Constant, Bezier, Sine ... Back, or your own handles).
Saved animations are plain JSON in  characters/<id>/animations/  (see engine/rig/custom_anim.py): the engine loads them
next to the shipped ones, so clips, touch areas and the animation roles can use them by name. The editor writes data only
(engine/safe_io.py); it never touches the engine's code.
"""
import copy
import json
import math
import os
import re
import time

import arcade

from engine import pack, paths, safe_io
from engine.rig import custom_anim as CA

TOOLS = (('rotate', 'Rotate', 'R'), ('translate', 'Move', 'G'), ('scale', 'Scale', 'S'))
CHANNELS = (('rotate', 'Rotate'), ('translate', 'Move'), ('scale', 'Scale'))
UNDO_MAX = 60
LABEL_W = 78
TL_H = 168


def install(cls, S):
    """Attach the Pose tab's methods to the StudioUI class (S is the studio module: palette, widgets, Buf)."""
    a, inside, Buf = S.a, S.inside, S.Buf

    class PoseMixin:

        # ------------------------------------------------------------------ state

        def pose_init(self):
            self.pose_doc = CA.blank('my_animation', 2.0)
            self.pose_name = Buf('my_animation')
            self.pose_filter = Buf('')
            self.pose_t = 0.0
            self.pose_play = False
            self.pose_bone = None                     # the selected bone's name
            self.pose_tool = 'rotate'
            self.pose_interp = 'bezier'               # what a new key eases with
            self.pose_key = None                      # (bone, kind, index) of the selected key
            self.pose_anim = None                     # the document as a rig animation (rebuilt on every edit)
            self.pose_dirty = False
            self.pose_undo, self.pose_redo = [], []
            self.pose_files = []
            self.pose_inplace = False                 # opening a shipped animation: a copy (False) or in place (True)
            self.pose_off_until = 0.0                 # "play on her": the editor pose steps aside until then
            self.pose_ui_rects = []
            self.pose_scan()
            self.pose_rebuild()

        def pose_active(self):
            return self.tab == 'Pose' and time.perf_counter() >= self.pose_off_until

        def pose_scan(self):
            folder = pack.current().path('animations')
            self.pose_files = [(stem, d['name'] + ('   · edits the shipped one' if d.get('base') == d['name'] else ''))
                               for stem, d in sorted(CA.read_folder(folder).items())]

        def pose_rebuild(self):
            doc = CA.normalize(self.pose_doc)
            self.pose_doc = doc
            self.pose_anim = CA.build(self.model.skel.data, doc)

        def pose_apply(self, skel):
            """Model.pose_hook: the skeleton at the playhead (setup pose + this document)."""
            if self.pose_anim is not None:
                CA.pose(skel, self.pose_anim, self.pose_t)

        def pose_tick(self, dt):
            self.model.pose_hook = self.pose_apply if self.pose_active() else None
            if self.tab == 'Pose' and self.pose_play:
                self.pose_t += dt
                d = self.pose_doc['duration']
                if self.pose_t >= d:
                    if self.pose_doc.get('loop'):
                        self.pose_t %= d
                    else:
                        self.pose_t, self.pose_play = d, False

        def pose_snap(self, t):
            return round(min(max(t, 0.0), self.pose_doc['duration']) * CA.FPS) / CA.FPS

        # ------------------------------------------------------------------ editing the document

        def pose_push(self):
            self.pose_undo.append(json.dumps(self.pose_doc))
            del self.pose_undo[:-UNDO_MAX]
            self.pose_redo.clear()
            self.pose_dirty = True

        def pose_undo_step(self, back=True):
            src, dst = (self.pose_undo, self.pose_redo) if back else (self.pose_redo, self.pose_undo)
            if not src:
                return
            dst.append(json.dumps(self.pose_doc))
            self.pose_doc = json.loads(src.pop())
            self.pose_key = None
            self.pose_dirty = True
            self.pose_rebuild()

        def pose_track(self, bone, kind, create=False):
            tracks = self.pose_doc['bones']
            if bone not in tracks:
                if not create:
                    return None
                tracks[bone] = {}
            if kind not in tracks[bone]:
                if not create:
                    return None
                tracks[bone][kind] = []
            return tracks[bone][kind]

        def pose_index(self, track, t):
            for i, k in enumerate(track):
                if abs(k['t'] - t) < 0.5 / CA.FPS:
                    return i
            return None

        def pose_value(self, bone_name, kind):
            """The bone's channel value at the playhead, relative to its setup pose (what a key stores)."""
            b = self.model.skel.find_bone(bone_name)
            if b is None:
                return 0.0 if kind == 'rotate' else ((1.0, 1.0) if kind == 'scale' else (0.0, 0.0))
            if kind == 'rotate':
                return b.rotation - b.data.rotation
            if kind == 'translate':
                return (b.x - b.data.x, b.y - b.data.y)
            sx = b.scale_x / b.data.scale_x if b.data.scale_x else 1.0
            sy = b.scale_y / b.data.scale_y if b.data.scale_y else 1.0
            return (sx, sy)

        def pose_set_key(self, bone, kind, value, push=True):
            """Write the key of this channel at the playhead (a new one, or the existing one's value)."""
            if push:
                self.pose_push()
            track = self.pose_track(bone, kind, create=True)
            t = self.pose_snap(self.pose_t)
            i = self.pose_index(track, t)
            fields = {'v': value} if kind == 'rotate' else {'x': value[0], 'y': value[1]}
            if i is None:
                track.append(dict(fields, t=t, i=self.pose_interp))
                track.sort(key=lambda k: k['t'])
                i = self.pose_index(track, t)
            else:
                track[i].update(fields)
            self.pose_key = (bone, kind, i)
            self.pose_rebuild()

        def pose_key_ref(self):
            if not self.pose_key:
                return None
            bone, kind, i = self.pose_key
            tr = self.pose_track(bone, kind)
            return tr[i] if tr is not None and i < len(tr) else None

        def pose_delete_key(self):
            k = self.pose_key_ref()
            if k is None:
                return
            self.pose_push()
            bone, kind, i = self.pose_key
            tr = self.pose_doc['bones'][bone][kind]
            del tr[i]
            if not tr:
                del self.pose_doc['bones'][bone][kind]
                if not self.pose_doc['bones'][bone]:
                    del self.pose_doc['bones'][bone]
            self.pose_key = None
            self.pose_rebuild()

        def pose_key_all(self):
            """Key every channel of the selected bone at the playhead (what it looks like now)."""
            if not self.pose_bone:
                self.toast('Pick a bone first.')
                return
            self.pose_push()
            for kind, _ in CHANNELS:
                self.pose_set_key(self.pose_bone, kind, self.pose_value(self.pose_bone, kind), push=False)

        def pose_set_interp(self, name):
            self.pose_interp = name
            k = self.pose_key_ref()
            if k is not None:
                self.pose_push()
                k['i'] = name
                if name == 'custom' and 'h' not in k:
                    k['h'] = [0.25, 0.1, 0.25, 1.0]
                self.pose_rebuild()

        def pose_step_interp(self, d):
            cur = (self.pose_key_ref() or {}).get('i', self.pose_interp)
            names = CA.INTERPOLATIONS
            self.pose_set_interp(names[(names.index(cur) + d) % len(names)])

        # ------------------------------------------------------------------ files

        def pose_stem(self):
            s = re.sub(r'[^a-z0-9_-]+', '_', self.pose_name.lines[0].strip().lower()).strip('_')
            return s or 'animation'

        def pose_save(self):
            doc = self.pose_doc
            doc['name'] = self.pose_name.lines[0].strip() or 'animation'
            if not doc['bones']:
                self.toast('Nothing to save yet: move a bone first.')
                return
            data = self.model.skel.data
            shipped = data.animations.get(doc['name'])
            if shipped is not None and not getattr(shipped, 'custom', False):
                if doc.get('base') != doc['name']:
                    self.toast(f'"{doc["name"]}" is a shipped animation: pick another name, or open it from Shipped '
                               f'animations below to edit it.')
                    return
            if doc.get('base') == doc['name']:
                doc['replace'] = True                     # the edited one plays wherever the shipped one did
            path = pack.current().path('animations', self.pose_stem() + '.json')
            try:
                safe_io.write_text(path, json.dumps(CA.normalize(doc), ensure_ascii=False, indent=1))
            except (OSError, PermissionError) as e:
                self.toast(f'Could not save: {e}')
                return
            self.pose_reload(data)
            self.pose_dirty = False
            self.toast(f'Saved "{doc["name"]}". It replaces the shipped one everywhere.' if doc.get('base') == doc['name']
                       else f'Saved "{doc["name"]}". It is in clips and touch areas now.')

        def pose_reload(self, data=None):
            data = data or self.model.skel.data
            CA.unregister(data)
            CA.register(data, pack.current().path('animations'))
            self.pose_scan()
            self.pose_rebuild()

        def pose_load(self, stem):
            docs = CA.read_folder(pack.current().path('animations'))
            if stem in docs:
                self.pose_doc = docs[stem]
                self.pose_name.set(docs[stem]['name'])
                self.pose_t, self.pose_play, self.pose_key = 0.0, False, None
                self.pose_undo.clear()
                self.pose_redo.clear()
                self.pose_dirty = False
                self.pose_rebuild()

        def pose_new(self):
            self.pose_doc = CA.blank('animation_%d' % (len(self.pose_files) + 1), 2.0)
            self.pose_name.set(self.pose_doc['name'])
            self.pose_t, self.pose_play, self.pose_key = 0.0, False, None
            self.pose_undo.clear()
            self.pose_redo.clear()
            self.pose_dirty = False
            self.pose_rebuild()

        def pose_duplicate(self):
            self.pose_name.set(self.pose_name.lines[0] + '_copy')
            self.pose_dirty = True
            self.toast('Copy made. Press Save to keep it.')

        def pose_shipped_names(self):
            data = self.model.skel.data
            return sorted(n for n in data.animations if CA.shipped(data, n) is not None)

        def pose_import(self, name):
            """Open a shipped animation in the editor: a copy ("name_copy"), or in place (saving replaces the shipped one
            wherever it plays; deleting the saved file brings the shipped one back)."""
            data = self.model.skel.data
            try:
                doc, notes = CA.import_shipped(data, name)
            except KeyError:
                self.toast('That animation is not in this rig.')
                return
            if not self.pose_inplace:
                taken = set(data.animations) | {n for _, n in self.pose_files}
                new, k = name + '_copy', 2
                while new in taken:
                    new, k = f'{name}_copy{k}', k + 1
                doc['name'] = new
            self.pose_doc = doc
            self.pose_name.set(doc['name'])
            self.pose_t, self.pose_play, self.pose_key, self.pose_bone = 0.0, False, None, None
            self.pose_undo.clear()
            self.pose_redo.clear()
            self.pose_dirty = True
            self.pose_rebuild()
            tracks = sum(len(v) for v in doc['bones'].values())
            if not tracks:
                self.toast(f'"{name}" moves no bones (it is face, eyes or slots only), so there is nothing to edit here.')
                return
            self.toast(f'Opened "{name}": {tracks} tracks on {len(doc["bones"])} bones. ' +
                       ('Saving replaces the shipped one.' if self.pose_inplace else 'Save keeps your copy.'))

        def pose_delete_file(self):
            was = self.pose_doc.get('base') == self.pose_doc.get('name')
            path = pack.current().path('animations', self.pose_stem() + '.json')
            try:
                gone = safe_io.remove(path)
            except (OSError, PermissionError) as e:
                self.toast(f'Could not delete: {e}')
                return
            try:
                safe_io.prune(pack.current().path('animations'), pack.current().dir)
            except (OSError, PermissionError):
                pass
            self.pose_reload()
            self.toast(('Deleted. The shipped animation is back.' if was else 'Deleted.') if gone
                       else 'That animation is not saved yet.')

        def pose_play_on_her(self):
            """Save, then let her play it with her own face and gaze (the editor pose steps aside)."""
            self.pose_save()
            name = self.pose_doc['name']
            if name in self.model.skel.data.animations:
                self.pose_play = False
                self.pose_off_until = time.perf_counter() + self.pose_doc['duration'] + 0.9
                self.win.ctrl.play_clip([name])

        # ------------------------------------------------------------------ the scene: picking and dragging bones

        def pose_bone_window(self, b):
            ln = max(b.data.length, 6.0)
            return self.to_window(*b.local_to_world(0, 0)), self.to_window(*b.local_to_world(ln, 0))

        def pose_pick(self, x, y):
            best, best_d = None, 15.0
            for b in self.model.skel.bones:
                if not b.active:
                    continue
                h, t = self.pose_bone_window(b)
                if b.data.length <= 0.01:
                    d = math.hypot(x - h[0], y - h[1])
                else:
                    vx, vy = t[0] - h[0], t[1] - h[1]
                    L2 = vx * vx + vy * vy or 1.0
                    u = min(max(((x - h[0]) * vx + (y - h[1]) * vy) / L2, 0.0), 1.0)
                    d = math.hypot(x - (h[0] + vx * u), y - (h[1] + vy * u))
                    d += 2.0 * (1 - u) * 0       # (heads and bodies pick alike)
                if d < best_d:
                    best, best_d = b, d
            return best

        def pose_scene_press(self, x, y):
            b = self.pose_pick(x, y)
            if b is None:
                return False
            self.pose_bone = b.data.name
            self.pose_play = False
            self.pose_start_drag(b, x, y)
            return True

        def pose_start_drag(self, b, x, y):
            X, Y = self.win.to_skeleton(x, y)
            hx, hy = b.local_to_world(0, 0)
            par = b.parent
            det = (par.a * par.d - par.b * par.c) if par is not None else 1.0
            self.pose_push()
            self.drag = {'kind': 'pbone', 'bone': b.data.name, 'tool': self.pose_tool, 'x0': x, 'X0': X, 'Y0': Y,
                         'ang0': math.degrees(math.atan2(Y - hy, X - hx)), 'flip': -1.0 if det < 0 else 1.0,
                         'rot0': self.pose_value(b.data.name, 'rotate'),
                         'mov0': self.pose_value(b.data.name, 'translate'),
                         'sc0': self.pose_value(b.data.name, 'scale'), 'moved': False}

        def pose_drag_bone(self, d, x, y):
            b = self.model.skel.find_bone(d['bone'])
            if b is None:
                return
            X, Y = self.win.to_skeleton(x, y)
            d['moved'] = d['moved'] or abs(x - d['x0']) > 2
            tool = d['tool']
            if tool == 'rotate':
                hx, hy = b.local_to_world(0, 0)
                ang = math.degrees(math.atan2(Y - hy, X - hx))
                delta = (ang - d['ang0'] + 540.0) % 360.0 - 180.0
                self.pose_set_key(d['bone'], 'rotate', round(d['rot0'] + delta * d['flip'], 2), push=False)
            elif tool == 'translate':
                par = b.parent
                if par is not None:
                    (x0, y0), (x1, y1) = par.world_to_local(d['X0'], d['Y0']), par.world_to_local(X, Y)
                else:
                    x0, y0, x1, y1 = d['X0'], d['Y0'], X, Y
                self.pose_set_key(d['bone'], 'translate', (round(d['mov0'][0] + x1 - x0, 2),
                                                           round(d['mov0'][1] + y1 - y0, 2)), push=False)
            else:
                f = math.exp((x - d['x0']) / 180.0)
                self.pose_set_key(d['bone'], 'scale', (round(d['sc0'][0] * f, 3), round(d['sc0'][1] * f, 3)), push=False)

        # ------------------------------------------------------------------ timeline (the bottom of the scene)

        def pose_tl_rect(self):
            return (22, 22, max(self.scene[2] - 22, 260), 22 + TL_H)

        def pose_x(self, t):
            l, b, r, _ = self.pose_tl_rect()
            x0, x1 = l + LABEL_W + 10, r - 14
            return x0 + (t / self.pose_doc['duration']) * (x1 - x0)

        def pose_t_at(self, x):
            l, b, r, _ = self.pose_tl_rect()
            x0, x1 = l + LABEL_W + 10, r - 14
            return self.pose_snap((x - x0) / max(x1 - x0, 1.0) * self.pose_doc['duration'])

        def pose_timeline(self):
            tl = self.pose_tl_rect()
            l, b, r, t = tl
            self.pose_ui_rects.append(tl)
            self.glass(l, b, r, t, 12, tint=(14, 16, 22, 0.82), shadow=0.22, spread=14, bright=-0.12)
            ruler = (l + LABEL_W + 10, t - 30, r - 14, t - 6)
            d = self.pose_doc['duration']
            step = 0.5 if d <= 6 else (1.0 if d <= 14 else 2.0)
            n = int(d / step) + 1
            for i in range(n + 1):
                tt = i * step
                if tt > d + 1e-6:
                    break
                x = self.pose_x(tt)
                arcade.draw_line(x, ruler[1] + 2, x, ruler[1] + 9, a(S.MUTED, 170), 1.0)
                self.txt(('pr', i), ('%g' % tt) + 's', x, ruler[1] + 17, 9, S.MUTED, False, 'center', 'center')
            # one row per channel of the selected bone, plus a summary row of every key in the animation
            rows = [('All keys', None)] + [(lab, k) for k, lab in CHANNELS]
            ry = t - 38
            self.txt('pbn', self.fit('pbn', self.pose_bone or 'no bone selected', LABEL_W + 4, 9.5), l + 12, t - 18, 9.5,
                     S.ORANGE if self.pose_bone else S.MUTED, True, 'left', 'center')
            for lab, kind in rows:
                row = (l + 8, ry - 24, r - 8, ry)
                self.rr(*row, 5, (255, 255, 255, 9))
                self.txt(('prl', lab), lab, l + 14, ry - 12, 10, S.TEXT if kind else S.MUTED, False, 'left', 'center')
                keys = []
                if kind is None:
                    seen = set()
                    for bn, tr in self.pose_doc['bones'].items():
                        for kk, ks in tr.items():
                            for i, k in enumerate(ks):
                                if k['t'] not in seen:
                                    seen.add(k['t'])
                                    keys.append((k['t'], None, None, None, k))
                elif self.pose_bone:
                    for i, k in enumerate(self.pose_track(self.pose_bone, kind) or []):
                        keys.append((k['t'], self.pose_bone, kind, i, k))
                for tt, bn, kk, i, k in keys:
                    x, y = self.pose_x(tt), ry - 12
                    sel = bn is not None and self.pose_key == (bn, kk, i)
                    col = S.ORANGE if sel else ((190, 200, 220) if kind is None else (122, 178, 255))
                    sz = 6.2 if sel else 5.0
                    arcade.draw_polygon_filled([(x - sz, y), (x, y + sz), (x + sz, y), (x, y - sz)], col)
                    arcade.draw_polygon_outline([(x - sz, y), (x, y + sz), (x + sz, y), (x, y - sz)], (20, 20, 20), 1.0)
                    if k.get('i') == 'constant':
                        arcade.draw_line(x + sz + 2, y, self.pose_x(min(tt + 0.2, d)), y, a(col, 110), 1.2)
                self.pose_row_hits(row, kind, keys)
                ry -= 28
            # the playhead
            px = self.pose_x(min(self.pose_t, d))
            arcade.draw_line(px, b + 8, px, t - 6, S.ORANGE, 1.6)
            arcade.draw_polygon_filled([(px - 7, t - 6), (px + 7, t - 6), (px, t - 17)], S.ORANGE)
            self.txt('pcur', '%.2fs' % self.pose_t, min(px + 10, r - 50), b + 12, 9.5, S.ORANGE, True, 'left', 'center')
            self.hit(ruler, lambda x, y: self.pose_scrub_start(x), 'hand')

        def pose_scrub_start(self, x):
            self.pose_play = False
            self.pose_t = self.pose_t_at(x)
            self.drag = {'kind': 'pscrub'}

        def pose_row_hits(self, row, kind, keys):
            def press(x, y):
                best = None
                for tt, bn, kk, i, k in keys:
                    dx = abs(self.pose_x(tt) - x)
                    if dx < 9 and (best is None or dx < best[0]):
                        best = (dx, tt, bn, kk, i)
                if best is None:
                    self.pose_play = False
                    self.pose_t = self.pose_t_at(x)
                    self.drag = {'kind': 'pscrub'}
                    return
                _, tt, bn, kk, i = best
                self.pose_play = False
                self.pose_t = tt
                if bn is not None:
                    self.pose_key = (bn, kk, i)
                    self.pose_bone = bn
                    self.drag = {'kind': 'pkey', 'key': (bn, kk, i), 't0': tt, 'pushed': False}
            self.hit(row, press, 'hand')

        def pose_drag_other(self, d, x, y):
            """Timeline drags: the playhead, and a key being retimed."""
            if d['kind'] == 'pscrub':
                self.pose_t = self.pose_t_at(x)
            elif d['kind'] == 'pkey':
                bn, kk, i = d['key']
                tr = self.pose_track(bn, kk)
                if tr is None or i >= len(tr):
                    return
                nt = self.pose_t_at(x)
                if nt == tr[i]['t']:
                    return
                if self.pose_index([k for j, k in enumerate(tr) if j != i], nt) is not None:
                    return                                           # that spot is taken
                if not d['pushed']:
                    self.pose_push()
                    d['pushed'] = True
                key = tr[i]
                key['t'] = nt
                tr.sort(key=lambda k: k['t'])
                self.pose_key = (bn, kk, tr.index(key))
                d['key'] = self.pose_key
                self.pose_t = nt
                self.pose_rebuild()

        # ------------------------------------------------------------------ the scene overlay

        def pose_overlay(self):
            self.pose_ui_rects = []
            self.header_rect = None
            self._bones_overlay()
            b = self.model.skel.find_bone(self.pose_bone) if self.pose_bone else None
            if b is not None:
                hx, hy = self.to_window(*b.local_to_world(0, 0))
                col = S.ORANGE
                if self.pose_tool == 'rotate':
                    arcade.draw_circle_outline(hx, hy, 38, a(col, 200), 1.8, 48)
                    arcade.draw_circle_outline(hx, hy, 38, a((255, 255, 255), 50), 5.0, 48)
                elif self.pose_tool == 'translate':
                    for ux, uy in ((1, 0), (0, 1)):
                        arcade.draw_line(hx, hy, hx + ux * 44, hy + uy * 44, a(col, 230), 2.2)
                        tx, ty = hx + ux * 44, hy + uy * 44
                        arcade.draw_polygon_filled([(tx + ux * 8, ty + uy * 8), (tx - uy * 5, ty + ux * 5),
                                                    (tx + uy * 5, ty - ux * 5)], col)
                else:
                    arcade.draw_lrbt_rectangle_outline(hx - 30, hx + 30, hy - 30, hy + 30, a(col, 220), 1.8)
                    for cx, cy in ((hx - 30, hy - 30), (hx + 30, hy - 30), (hx - 30, hy + 30), (hx + 30, hy + 30)):
                        arcade.draw_lrbt_rectangle_filled(cx - 4, cx + 4, cy - 4, cy + 4, (255, 255, 255))
                arcade.draw_circle_filled(hx, hy, 5.5, (255, 255, 255), 16)
                arcade.draw_circle_outline(hx, hy, 5.5, (24, 24, 24), 1.6, 16)
            self.pose_timeline()
            # the tool bar (the viewport header), top left of the scene
            x0, y1 = 14, self.scene[3] - 12
            wd = 16 + sum(78 for _ in TOOLS)
            bar = (x0, y1 - 36, x0 + wd, y1)
            self.pose_ui_rects.append(bar)
            self.header_rect = bar
            self.glass(*bar, 10, tint=(14, 16, 22, 0.78), shadow=0.2, spread=12, drop=-6, bright=-0.1)
            x = x0 + 8
            for key, label, hot in TOOLS:
                box = (x, y1 - 30, x + 72, y1 - 6)
                on = self.pose_tool == key
                self.rr(*box, 6, S.BLUE if on else S.FIELD)
                self.txt(('ptl', key), f'{label}  {hot}', (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, 11,
                         (255, 255, 255) if on else S.TEXT, False, 'center', 'center')
                self.hit(box, lambda xx, yy, k=key: setattr(self, 'pose_tool', k))
                x += 78

        # ------------------------------------------------------------------ the panel

        def _tab_pose(self):
            l, b, r, t = self.panel
            self.extra_bufs = (self.pose_name, self.pose_filter)
            top = t - 14
            # the animation: name, new / save / delete
            self.field((l + 18, top - 34, r - 18, top), self.pose_name, 'Animation name', 'pname')
            top -= 42
            third = (r - l - 36 - 12) / 3
            for i, (lab, cb, kw) in enumerate((('New', self.pose_new, {}), ('Save  ⌘S', self.pose_save, {'primary': True}),
                                               ('Delete', self.pose_delete_file, {'danger': True}))):
                x = l + 18 + i * (third + 6)
                self.button((x, top - 30, x + third, top), lab, cb, **kw)
            top -= 38
            half = (r - l - 36 - 6) / 2
            self.button((l + 18, top - 30, l + 18 + half, top), 'Duplicate', self.pose_duplicate)
            self.button((l + 24 + half, top - 30, r - 18, top), 'Play on her', self.pose_play_on_her)
            top -= 40
            self.begin_list('pose', (l, b + 6, r, top))
            # transport
            if self.pose_doc.get('base'):
                self.paragraph('pbase', f'Based on the shipped "{self.pose_doc["base"]}". Bone motion is yours; her face, '
                                        f'eyes and everything else it does keep playing from the shipped one.')
            self.heading('Playback', 'pp')
            row = self.row(30, 4)
            q = (row[2] - row[0] - 12) / 3
            self.button((row[0], row[1], row[0] + q, row[3]), 'Pause' if self.pose_play else 'Play',
                        lambda: setattr(self, 'pose_play', not self.pose_play), True)
            self.button((row[0] + q + 6, row[1], row[0] + 2 * q + 6, row[3]), 'To start',
                        lambda: (setattr(self, 'pose_t', 0.0), setattr(self, 'pose_play', False)))
            self.button((row[0] + 2 * q + 12, row[1], row[2], row[3]), 'Loop: on' if self.pose_doc.get('loop') else 'Loop: off',
                        lambda: self.pose_doc.update(loop=not self.pose_doc.get('loop')) or setattr(self, 'pose_dirty', True))
            d = self.pose_doc['duration']
            self.slider(self.row(34, 2), 'Time', f'{CA.FPS:g} frames per second', self.pose_t, 0.0, d, 1 / CA.FPS, 'pt',
                        lambda v: (setattr(self, 'pose_t', v), setattr(self, 'pose_play', False)), '%.2f', tag=' s')
            self.slider(self.row(34, 2), 'Length', 'seconds', d, 0.2, 20.0, 0.1, 'pdur',
                        lambda v: self.pose_set_duration(v), '%.1f', tag=' s')
            # the selected bone
            self.heading('Bone: ' + (self.pose_bone or 'none (click a bone)'), 'pb')
            bn = self.pose_bone
            if bn:
                rot = self.pose_value(bn, 'rotate')
                mv = self.pose_value(bn, 'translate')
                sc = self.pose_value(bn, 'scale')
                self.slider(self.row(34, 2), 'Rotation', 'degrees', rot, -180.0, 180.0, 0.5, 'prot',
                            lambda v: self.pose_set_key(bn, 'rotate', v), '%.1f', tag='°')
                self.slider(self.row(34, 2), 'Move X', 'units', mv[0], -300.0, 300.0, 0.5, 'pmx',
                            lambda v: self.pose_set_key(bn, 'translate', (v, self.pose_value(bn, 'translate')[1])), '%.1f')
                self.slider(self.row(34, 2), 'Move Y', 'units', mv[1], -300.0, 300.0, 0.5, 'pmy',
                            lambda v: self.pose_set_key(bn, 'translate', (self.pose_value(bn, 'translate')[0], v)), '%.1f')
                self.slider(self.row(34, 2), 'Scale X', 'times', sc[0], 0.1, 3.0, 0.01, 'psx',
                            lambda v: self.pose_set_key(bn, 'scale', (v, self.pose_value(bn, 'scale')[1])), '%.2f')
                self.slider(self.row(34, 2), 'Scale Y', 'times', sc[1], 0.1, 3.0, 0.01, 'psy',
                            lambda v: self.pose_set_key(bn, 'scale', (self.pose_value(bn, 'scale')[0], v)), '%.2f')
                self.button(self.row(30, 6), 'Key every channel here', self.pose_key_all)
            else:
                self.paragraph('pnb', 'Click a bone in the scene, or pick one below. Drag it with the Rotate, Move or '
                                      'Scale tool (R, G, S): a key is written at the playhead.')
            # the selected key: how it eases into the next
            k = self.pose_key_ref()
            self.heading('Key easing' + (f': {self.pose_key[1]} at {k["t"]:.2f}s' if k else ' (new keys)'), 'pk')
            cur = k.get('i', 'linear') if k else self.pose_interp
            self.stepper(self.row(30, 4), 'Easing', CA.label(cur), lambda: self.pose_step_interp(-1),
                         lambda: self.pose_step_interp(1), 'pi')
            grid = self.row(0, 0)
            for chunk in (('linear', 'constant', 'bezier'), ('sine_in_out', 'quad_in_out', 'cubic_in_out'),
                          ('expo_in_out', 'back_out', 'custom')):
                rw = self.row(26, 4)
                q = (rw[2] - rw[0] - 12) / 3
                for j, name in enumerate(chunk):
                    box = (rw[0] + j * (q + 6), rw[1], rw[0] + j * (q + 6) + q, rw[3])
                    on = cur == name
                    self.rr(*box, 5, S.BLUE if on else S.FIELD)
                    self.txt(('pe', name), CA.label(name), (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, 10,
                             (255, 255, 255) if on else S.TEXT, False, 'center', 'center')
                    self.hit(box, lambda x, y, n=name: self.pose_set_interp(n))
            if k is not None and k.get('i') == 'custom':
                h = k.setdefault('h', [0.25, 0.1, 0.25, 1.0])
                for j, lab in enumerate(('Handle 1 x', 'Handle 1 y', 'Handle 2 x', 'Handle 2 y')):
                    lo, hi = (0.0, 1.0) if j % 2 == 0 else (-1.0, 2.0)
                    self.slider(self.row(34, 2), lab, '', h[j], lo, hi, 0.01, ('ph', j),
                                lambda v, j=j: self.pose_set_handle(j, v), '%.2f')
            if k is not None:
                self.button(self.row(30, 6), 'Delete this key  ⌫', self.pose_delete_key, danger=True)
            else:
                self.paragraph('pkh', 'Click a diamond in the timeline to pick a key. Drag it sideways to retime it.')
            # which animation plays for each situation (the animation controller's roles, character.json "animations")
            self.heading('Her animation roles', 'par')
            self.paragraph('parn', 'Which animation plays when. Pairs are body, then face. It applies the next time that '
                                   'situation happens (idle and look apply at once). Your own animations are on this list too.')
            A = pack.current().cfg.get('animations') or {}
            names = sorted(self.model.skel.data.animations)
            role_bufs = []
            for role in ('intro', 'idle', 'look', 'look_end', 'pat', 'pat_end'):
                val = A.get(role)
                parts = list(val) if isinstance(val, (list, tuple)) else [val]
                for j, cur in enumerate(parts):
                    label = role.replace('_', ' ') + (('  (body)' if j == 0 else '  (face)') if len(parts) > 1 else '')
                    self.stepper(self.row(28, 3), label, str(cur),
                                 lambda r=role, j=j, c=cur, n=len(parts): self.pose_set_role(r, j, c, -1, n, names),
                                 lambda r=role, j=j, c=cur, n=len(parts): self.pose_set_role(r, j, c, 1, n, names), ('par', role, j))
            for key, title in (('talk', 'Talk gestures start with'), ('body_suffix', 'Body name ends with'),
                               ('face_suffix', 'Face name ends with')):
                self.label(title, ('parl', key))
                role_bufs.append(self.form_field(self.row(28, 4), ('role', key), str(A.get(key, '')),
                                                 lambda v, k=key: self.commit(('animations', k), v)))
            self.button(self.row(30, 6), 'Reset roles to the shipped ones', lambda: self.reset(('animations',)), danger=True)
            self.extra_bufs = (self.pose_name, self.pose_filter) + tuple(role_bufs)
            # the shipped ones, to edit
            self.heading('Shipped animations', 'psh')
            self.paragraph('pshn', 'Her own motions, made editable: every bone track becomes keys you can move, retime and '
                                   'ease. Her face and eyes keep playing from the shipped one.')
            self.toggle(self.row(40, 4), 'Open them in place',
                        'On: saving replaces the shipped one everywhere. Off: a copy.',
                        self.pose_inplace, 'pinp', lambda v: setattr(self, 'pose_inplace', bool(v)))
            data = self.model.skel.data
            for name in self.pose_shipped_names():
                rw = self.row(26, 3)
                hot = inside(self.mx, self.my, rw) and self.panel_visible(rw)
                edited = getattr(data.animations.get(name), 'custom', False)
                bony = any(tl.kind in CA.KINDS for tl in (CA.shipped(data, name) or data.animations[name]).timelines)
                self.rr(*rw, 5, S.FIELD_HOT if hot else S.FIELD)
                self.txt(('psn', name), self.fit(('psf', name), name, rw[2] - rw[0] - 110, 11), rw[0] + 10,
                         (rw[1] + rw[3]) / 2, 11, S.TEXT, False, 'left', 'center')
                self.txt(('pst', name), 'edited' if edited else ('Open' if bony else 'face only'), rw[2] - 10,
                         (rw[1] + rw[3]) / 2, 10, S.ORANGE if edited else S.MUTED, False, 'right', 'center')
                self.hit(rw, lambda x, y, n=name: self.pose_import(n))
            # saved animations
            self.heading('Saved animations', 'pf')
            if not self.pose_files:
                self.paragraph('pnf', 'None yet. Save one and it shows up here, and in Animations, clips and touch areas.')
            for stem, name in self.pose_files:
                rw = self.row(28, 3)
                on = stem == self.pose_stem()
                hot = inside(self.mx, self.my, rw) and self.panel_visible(rw)
                self.rr(*rw, 5, S.BLUE if on else (S.FIELD_HOT if hot else S.FIELD))
                self.txt(('pf', stem), self.fit(('pff', stem), name, rw[2] - rw[0] - 20, 11), rw[0] + 10, (rw[1] + rw[3]) / 2,
                         11, (255, 255, 255) if on else S.TEXT, False, 'left', 'center')
                self.hit(rw, lambda x, y, s=stem: self.pose_load(s))
            # the bones
            self.heading('Bones', 'pbl')
            self.field(self.row(28, 4), self.pose_filter, 'Search bones…', 'pbf')
            flt = self.pose_filter.lines[0].lower().strip()
            shown = [x.data.name for x in self.model.skel.bones if flt in x.data.name.lower()]
            for name in shown[:400]:
                rw = self.row(24, 2)
                if rw[1] > self.list_rect[3] or rw[3] < self.list_rect[1]:
                    continue
                on = name == self.pose_bone
                hot = inside(self.mx, self.my, rw) and self.panel_visible(rw)
                if on or hot:
                    self.rr(*rw, 5, S.BLUE if on else (255, 255, 255, 20))
                keyed = name in self.pose_doc['bones']
                self.txt(('pbn2', name), self.fit(('pbf2', name), name, rw[2] - rw[0] - 30, 10.5), rw[0] + 10,
                         (rw[1] + rw[3]) / 2, 10.5, (255, 255, 255) if on else S.TEXT, False, 'left', 'center')
                if keyed:
                    arcade.draw_polygon_filled([(rw[2] - 16, (rw[1] + rw[3]) / 2), (rw[2] - 11, (rw[1] + rw[3]) / 2 + 5),
                                                (rw[2] - 6, (rw[1] + rw[3]) / 2), (rw[2] - 11, (rw[1] + rw[3]) / 2 - 5)],
                                               S.ORANGE)
                self.hit(rw, lambda x, y, n=name: setattr(self, 'pose_bone', n))
            self.end_list()

        def pose_set_role(self, role, j, cur, d, n, names):
            if cur not in names:
                names = names + [cur]
            new = names[(names.index(cur) + d) % len(names)]
            self.commit(('animations', role, j) if n > 1 else ('animations', role), new)

        def pose_set_duration(self, v):
            self.pose_push()
            self.pose_doc['duration'] = float(v)
            self.pose_t = min(self.pose_t, self.pose_doc['duration'])
            self.pose_rebuild()

        def pose_set_handle(self, j, v):
            k = self.pose_key_ref()
            if k is not None:
                self.pose_push()
                k.setdefault('h', [0.25, 0.1, 0.25, 1.0])[j] = float(v)
                self.pose_rebuild()

        # ------------------------------------------------------------------ keys

        def pose_key_press(self, key, cmd, shift):
            K = arcade.key
            if cmd and key == K.S:
                self.pose_save()
                return True
            if cmd and key == K.Z:
                if not (self.pose_undo if not shift else self.pose_redo):
                    return False                                  # nothing unsaved to undo here: the global history
                self.pose_undo_step(back=not shift)
                return True
            if self.focus_buf is not None and self.focus_buf.focus:
                return False
            if key == K.SPACE:
                self.pose_play = not self.pose_play
                return True
            if key in (K.BACKSPACE, K.DELETE):
                self.pose_delete_key()
                return True
            for tool, _, hot in TOOLS:
                if key == getattr(K, hot):
                    self.pose_tool = tool
                    return True
            if key == K.I:
                self.pose_key_all()
                return True
            if key in (K.LEFT, K.RIGHT):
                self.pose_t = self.pose_snap(self.pose_t + (1 if key == K.RIGHT else -1) / CA.FPS)
                self.pose_play = False
                return True
            return False

    for name, fn in vars(PoseMixin).items():
        if callable(fn) and not name.startswith('__'):
            setattr(cls, name, fn)
