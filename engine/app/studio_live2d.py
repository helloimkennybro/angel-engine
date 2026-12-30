"""The Studio for a Live2D (Cubism) character.

Same window, panel, widgets, undo/redo, "Reset all" and JSON / Mind / Voice / App tabs as the Spine Studio (studio.py); the tabs that edit a
skeleton (areas, clips, keyframes, states) are replaced by the ones a VTuber rig has:

  Faces     every emotion is a table of face targets (mouth, brows, eyes, head angles and expression-file weights): edit it and see it on her
  Presence  the "someone is there" layer: how fast the head and eyes follow the cursor, the dead zone, micro-saccades, sway, boredom timers
  Gaze      how far she turns toward the cursor, where she looks while she thinks, how much she breathes, her frame cap

Every edit is a sparse override in data/overrides/<id>.json (the same file the Spine Studio writes), live at once, undoable, resettable,
never in engine source. Stdlib + arcade only."""
import json

from engine import pack
from engine.rig import vtuber as VT
from engine.rig.vtuber_presence import Presence
from engine.app import studio as S
from engine.app import studio_data as sd

FACE_KEYS = (('mouth_form', 'Mouth', 'smile (+) to frown (-)', -1.0, 1.0, 0.05),
             ('brow_l', 'Left brow', 'raised (+) to lowered (-)', -1.0, 1.0, 0.05),
             ('brow_r', 'Right brow', 'raised (+) to lowered (-)', -1.0, 1.0, 0.05),
             ('eye_x', 'Eyes left / right', 'where her eyes point', -1.0, 1.0, 0.05),
             ('eye_y', 'Eyes down / up', 'where her eyes point', -1.0, 1.0, 0.05),
             ('angle_x', 'Head turn', 'degrees', -30.0, 30.0, 0.5),
             ('angle_y', 'Head nod', 'degrees', -30.0, 30.0, 0.5),
             ('angle_z', 'Head tilt', 'degrees', -30.0, 30.0, 0.5))

PRESENCE_KEYS = (
    ('head_omega', 'Head speed', 'how fast the head turns (rad/s): higher is snappier', 2.0, 20.0, 0.25),
    ('focus_omega', 'Attention speed', 'how fast her eyes jump to a new spot while she tracks', 4.0, 30.0, 0.5),
    ('head_follow', 'Head follows', 'how much of a gaze offset the head takes up (the eyes do the rest)', 0.0, 1.0, 0.01),
    ('dead_zone', 'Dead zone', 'gaze offsets smaller than this move only the eyes', 0.0, 0.6, 0.01),
    ('saccade', 'Micro-saccades', 'size of the tiny eye jitters that make her look alive', 0.0, 0.15, 0.005),
    ('sway', 'Body sway', 'degrees of slow roll', 0.0, 4.0, 0.1),
    ('lean', 'Lean into a look', 'degrees of roll toward where she looks', 0.0, 4.0, 0.1),
    ('blink_on_shift', 'Blink on big looks', 'chance a large gaze shift brings a blink', 0.0, 1.0, 0.05),
    ('wander', 'Idle wander', 'how far her gaze wanders when nothing happens', 0.0, 1.0, 0.05),
    ('think_tilt', 'Thinking tilt', 'degrees of roll toward the glance while she thinks', 0.0, 8.0, 0.1),
    ('track_hold', 'Tracking hold', 's after the last cursor move she still counts as tracking', 0.0, 12.0, 0.25),
    ('drift_after', 'Drift after', 's without cursor movement before her gaze starts to wander', 2.0, 60.0, 1.0),
    ('away_after', 'Relax after', 's without any input before she relaxes', 10.0, 300.0, 5.0))

LOOK_DEFAULT = {'angle_x': 26.0, 'angle_y': 18.0, 'eye_x': 0.9, 'eye_y': 0.7, 'body_x': 8.0, 'body_y': 5.0}
THINK_DEFAULT = {'eye_x': -0.25, 'eye_y': 0.18, 'angle_x': -4.0, 'angle_y': 2.5, 'angle_z': 3.0}
LOOK_LABELS = {'angle_x': ('Head turn (max)', 'degrees at the edge of the look range', 0.0, 45.0, 0.5),
               'angle_y': ('Head nod (max)', 'degrees', 0.0, 45.0, 0.5),
               'eye_x': ('Eyes left / right (max)', '0 to 1 of the eye range', 0.0, 1.0, 0.05),
               'eye_y': ('Eyes down / up (max)', '0 to 1 of the eye range', 0.0, 1.0, 0.05),
               'body_x': ('Body turn (max)', 'degrees', 0.0, 20.0, 0.5),
               'body_y': ('Body lean (max)', 'degrees', 0.0, 20.0, 0.5)}
THINK_LABELS = {'eye_x': ('Eyes left / right', 'where her eyes go while she thinks', -1.0, 1.0, 0.05),
                'eye_y': ('Eyes down / up', 'where her eyes go while she thinks', -1.0, 1.0, 0.05),
                'angle_x': ('Head turn', 'degrees', -20.0, 20.0, 0.5),
                'angle_y': ('Head nod', 'degrees', -20.0, 20.0, 0.5),
                'angle_z': ('Head tilt', 'degrees', -20.0, 20.0, 0.5)}


class Live2DStudioUI(S.StudioUI):
    TABS = (('Faces', 'Emotions'), ('Presence', 'Tracking'), ('Gaze', 'Look & think'), ('Reactions', 'Lines'), ('Mind', 'Persona'),
            ('Voice', 'Datasets'), ('App', 'Interface'), ('JSON', 'Text'))

    def __init__(self, win):
        super().__init__(win)
        self.tab = 'Faces'
        self.face_i = 0
        self.preview_until = 0.0

    # -- no skeleton here: nothing to pick in the scene, no keyframes to tick
    def tab_table(self):
        return {'Faces': self._tab_faces, 'Presence': self._tab_presence, 'Gaze': self._tab_gaze, 'Reactions': self._tab_reactions, 'Mind': self._tab_mind,
                'Voice': self._tab_voice, 'App': self._tab_app, 'JSON': self._tab_json}

    def _tab_voice(self):
        """A character can ship without a voice: say so, and say how a voice is added, instead of failing."""
        if isinstance(pack.current().cfg.get('voice'), dict):
            return super()._tab_voice()
        l, b, r, t = self.panel
        self.begin_list('voice_none', (l, b + 16, r, t - 16))
        self.heading('No voice yet', 'vn')
        self.paragraph('vn1', 'This character has no voice section in its character.json, so she does not speak aloud: replies appear in the '
                              'speech card only.')
        self.paragraph('vn2', 'To give her one, add a "voice" section (reference clips, emotions, settings) in the JSON tab under Character, '
                              'or install a package that includes one. The Voice tab then edits it like any other character\'s.')
        self.end_list()

    def _bones(self):
        return []                                   # a Live2D rig has no skeleton to draw

    def _scene_overlay(self):
        self.header_rect = None

    def _scene_press(self, x, y):
        return False

    def pose_init(self):
        self.pose_ui_rects, self.pose_play = [], False       # the keyframe editor is Spine-only

    def pose_reload(self, data=None):
        pass

    def pose_tick(self, dt):
        pass

    def pose_active(self):
        return False

    # -- helpers
    def _vt(self):
        return pack.current().cfg.get('vtuber', {})

    def emotion_names(self):
        return sorted(self.win.model.emotions)

    def preview(self, name):
        """Show the emotion at full strength for a few seconds (it fades back on its own)."""
        try:
            self.win.model.ctrl.feel(name, 1.0, hold=4.0, source='studio')
        except Exception:
            pass

    def _count(self, node):
        return sum(1 for _ in node) if isinstance(node, dict) else 0

    # -- Faces
    def _tab_faces(self):
        l, b, r, t = self.panel
        names = self.emotion_names()
        if not names:
            return
        self.face_i %= len(names)
        name = names[self.face_i]
        model = self.win.model
        cur = dict(model.emotions.get(name, {}))
        path = ('vtuber', 'emotions', name)
        top = t - 16

        def step(d):
            self.face_i = (self.face_i + d) % len(names)
            self.preview(names[self.face_i])
        self.stepper((l + 18, top - 34, r - 18, top), 'Emotion', name, lambda: step(-1), lambda: step(1), 'face')
        top -= 44
        half = (r - l - 36 - 8) / 2
        self.button((l + 18, top - 32, l + 18 + half, top), 'Show it on her', lambda: self.preview(name), primary=True)
        over = sd.is_overridden(self.cid, path)
        self.button((l + 18 + half + 8, top - 32, r - 18, top), 'Reset this face' if over else 'Shipped face', lambda: self.reset_face(name),
                    danger=over)
        top -= 42
        self.begin_list('faces:' + name, (l, b + 56, r, top))
        self.heading('Face targets', ('fh', name))
        for key, label, note, lo, hi, st in FACE_KEYS:
            row = self.row(46, 3)
            if row[1] > self.list_rect[3] or row[3] < self.list_rect[1]:
                continue
            self.slider(row, label, note, float(cur.get(key, 0.0)), lo, hi, st, ('fs', name, key),
                        lambda v, k=key: self.set_face(name, k, v), '%.3g')
        files = model.expressions.names()
        if files:
            self.heading('Expression files (her own face art)', ('fe', name))
            weights = cur.get('expressions', {}) if isinstance(cur.get('expressions'), dict) else {}
            for fname in files:
                row = self.row(46, 3)
                if row[1] > self.list_rect[3] or row[3] < self.list_rect[1]:
                    continue
                self.slider(row, fname, 'weight of this expression file in this emotion', float(weights.get(fname, 0.0)), 0.0, 1.0, 0.05,
                            ('fx', name, fname), lambda v, f=fname: self.set_face_file(name, f, v), '%.2f')
        self.end_list()
        self.button((l + 18, b + 12, r - 18, b + 46), 'Reset all faces to the shipped ones', self.reset_all_faces, danger=True)

    def set_face(self, name, key, v):
        cur = dict(self.win.model.emotions.get(name, {}))
        v = round(float(v), 3)
        if abs(v) < 1e-9:
            cur.pop(key, None)
        else:
            cur[key] = v
        self.commit(('vtuber', 'emotions', name), cur)
        self.preview(name)

    def set_face_file(self, name, fname, v):
        cur = dict(self.win.model.emotions.get(name, {}))
        ex = dict(cur.get('expressions') or {})
        v = round(float(v), 3)
        if v <= 0:
            ex.pop(fname, None)
        else:
            ex[fname] = v
        if ex:
            cur['expressions'] = ex
        else:
            cur.pop('expressions', None)
        self.commit(('vtuber', 'emotions', name), cur)
        self.preview(name)

    def reset_face(self, name):
        self.reset(('vtuber', 'emotions', name))
        self.preview(name)

    def reset_all_faces(self):
        self.reset(('vtuber', 'emotions'))
        self.toast('Every face is back to the shipped one.')

    # -- Presence
    def _tab_presence(self):
        l, b, r, t = self.panel
        cur = {**Presence.DEFAULTS, **(self._vt().get('presence') or {})}
        top = t - 16
        self.begin_list('presence', (l, b + 56, r, top))
        self.paragraph('pr_note', 'How she acts as if someone is really there. Move the mouse over the scene to feel each change: it is live, '
                                   'saved as you drag, and undoable.')
        for key, label, note, lo, hi, st in PRESENCE_KEYS:
            row = self.row(46, 3)
            if row[1] > self.list_rect[3] or row[3] < self.list_rect[1]:
                continue
            path = ('vtuber', 'presence', key)
            over = sd.is_overridden(self.cid, path)
            self.slider(row, label, note, float(cur[key]), lo, hi, st, ('ps', key), lambda v, p=path: self.commit(p, round(float(v), 4)), '%.4g',
                        (lambda p=path: self.reset(p)) if over else None)
        self.end_list()
        self.button((l + 18, b + 12, r - 18, b + 46), 'Reset tracking to the defaults', lambda: self.reset(('vtuber', 'presence')), danger=True)

    # -- Gaze
    def _tab_gaze(self):
        l, b, r, t = self.panel
        v = self._vt()
        top = t - 16
        self.begin_list('gaze', (l, b + 56, r, top))
        self.heading('Reach and breathing', 'g_reach')
        for key, label, note, lo, hi, st, dflt in (
                ('look_reach', 'Look reach', 'screen distance at which she is looking as far as she goes', 200.0, 2000.0, 25.0, 900.0),
                ('look_omega', 'Look smoothing', 'how fast the look settles (rad/s)', 2.0, 20.0, 0.25, 9.0),
                ('breath', 'Breathing', 'how much she breathes (0 = none)', 0.0, 2.0, 0.05, 1.0),
                ('max_fps', 'Frame cap', 'frames per second this rig runs at most', 20.0, 120.0, 5.0, 60.0)):
            row = self.row(46, 3)
            if row[1] > self.list_rect[3] or row[3] < self.list_rect[1]:
                continue
            path = ('vtuber', key)
            over = sd.is_overridden(self.cid, path)
            self.slider(row, label, note, float(v.get(key, dflt)), lo, hi, st, ('gz', key),
                        lambda val, p=path, k=key: self.commit(p, int(round(val)) if k == 'max_fps' else round(float(val), 3)),
                        '%.4g', (lambda p=path: self.reset(p)) if over else None)
        for group, defaults, labels in (('look', LOOK_DEFAULT, LOOK_LABELS), ('think', THINK_DEFAULT, THINK_LABELS)):
            self.heading('When she looks at the cursor' if group == 'look' else 'When she is thinking', 'g_' + group)
            cur = {**defaults, **(v.get(group) or {})}
            for key, (label, note, lo, hi, st) in labels.items():
                row = self.row(46, 3)
                if row[1] > self.list_rect[3] or row[3] < self.list_rect[1]:
                    continue
                path = ('vtuber', group, key)
                over = sd.is_overridden(self.cid, path)
                self.slider(row, label, note, float(cur.get(key, 0.0)), lo, hi, st, ('gz', group, key),
                            lambda val, p=path: self.commit(p, round(float(val), 3)), '%.4g', (lambda p=path: self.reset(p)) if over else None)
        self.end_list()
        self.button((l + 18, b + 12, r - 18, b + 46), 'Reset gaze to the defaults', self.reset_gaze, danger=True)

    def reset_gaze(self):
        for k in ('look', 'think', 'look_reach', 'look_omega', 'breath', 'max_fps'):
            if sd.is_overridden(self.cid, ('vtuber', k)):
                self.reset(('vtuber', k))
