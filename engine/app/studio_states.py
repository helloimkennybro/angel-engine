"""The Studio's States tab: the animation controller's state machine as data.

Her behavior is six states (idle, listening, thinking, speaking, reacting, interrupted). This tab edits:
  * which state may follow which (character.json controller.TRANSITIONS), as a grid of ticks
  * where she goes when something ends: a response, an interruption, a touch reaction, a long silence (controller_tuning
    AFTER_SPEECH / AFTER_INTERRUPT / AFTER_REACTION / LISTEN_TIMEOUT)
  * each state's blink rate and base face (controller STATE_BLINK / STATE_FACE)
It is all data in the character's tweaks (data/overrides/<id>.json); nothing here touches the program, and her own exits
(controller._leave) skip the table, so no table can leave her stuck. Everything is undoable (Cmd+Z) and "Reset all" restores it.
"""
import arcade  # noqa: F401

from engine import pack
from engine.behavior import controller as C

NAMES = {'IDLE': 'Idle', 'LISTENING': 'Listening', 'THINKING': 'Thinking', 'SPEAKING': 'Speaking', 'REACTING': 'Reacting',
         'INTERRUPTED': 'Interrupted'}
SHORT = {'IDLE': 'Idle', 'LISTENING': 'Listen', 'THINKING': 'Think', 'SPEAKING': 'Speak', 'REACTING': 'React',
         'INTERRUPTED': 'Cut off'}
MEANING = {'IDLE': 'Nothing is happening; she looks around and blinks.',
           'LISTENING': 'You are typing or talking, or she just finished a sentence.',
           'THINKING': 'The brain is working on an answer.',
           'SPEAKING': 'She is saying a response (a gesture plays, her mouth moves).',
           'REACTING': 'A touch is on her: a pat, a poke or the chest.',
           'INTERRUPTED': 'A response was cut off; a short beat before she goes on.'}
AFTER_CHOICES = {'AFTER_SPEECH': ('LISTENING', 'IDLE'), 'AFTER_INTERRUPT': ('LISTENING', 'IDLE'),
                 'AFTER_REACTION': ('previous', 'IDLE', 'LISTENING')}
LIDS = (None, 'open', 'half', 'closed')
BROWS = (None, 1, 2, 3, 4, 5, 6, 7)
TUNING = ('AFTER_SPEECH', 'AFTER_INTERRUPT', 'AFTER_REACTION', 'LISTEN_TIMEOUT')


def install(cls, S):
    inside = S.inside

    class StatesMixin:

        def _states_effective(self):
            """The table in force: {state: set of states}."""
            return {s: set(v) for s, v in C.TRANSITIONS.items()}

        def _states_toggle(self, src, dst):
            table = self._states_effective()
            table[src] ^= {dst}
            self.commit(('controller', 'TRANSITIONS'), {s: [x for x in C.STATES if x in table[s]] for s in C.STATES})

        def _states_after(self, key, step):
            choices = AFTER_CHOICES[key]
            cur = getattr(C.AnimationController, key)
            nxt = choices[(choices.index(cur) + step) % len(choices)] if cur in choices else choices[0]
            self.commit(('controller_tuning', key), nxt)

        def _states_face(self, state, feature, step):
            face = dict(pack.current().cfg['controller'].get('STATE_FACE', {}).get(state) or {})
            cur = face.get(feature)
            if feature == 'lids':
                cur = face.get('lids', face.get('lid_l'))
            options = LIDS if feature == 'lids' else BROWS
            nxt = options[(options.index(cur) + step) % len(options)] if cur in options else options[0]
            self.commit(('controller', 'STATE_FACE', state, feature), nxt)       # (null: as authored)

        def _states_reset(self):
            for path in (('controller', 'TRANSITIONS'), ('controller', 'STATE_BLINK'), ('controller', 'STATE_FACE')) + \
                        tuple(('controller_tuning', k) for k in TUNING):
                self.reset(path)

        def _tab_states(self):
            l, b, r, t = self.panel
            cfg = pack.current().cfg
            ctl = cfg.get('controller', {})
            table = self._states_effective()
            self.begin_list('states', (l, b + 56, r, t - 10))

            self.heading('Which state can follow which', 'sg')
            self.paragraph('sgn', 'Read a row: where she is. A tick in a column: she may switch to that state. Her own exits '
                                  '(a response ending, a reaction ending) always work, so no table can leave her stuck.')
            row = self.row(24, 2)
            lab_w = 98
            col_w = (row[2] - row[0] - lab_w) / len(C.STATES)
            for j, dst in enumerate(C.STATES):
                self.txt(('sgh', dst), SHORT[dst], row[0] + lab_w + col_w * (j + 0.5), (row[1] + row[3]) / 2, 9.2, S.MUTED,
                         True, 'center', 'center')
            for src in C.STATES:
                row = self.row(26, 1)
                cy = (row[1] + row[3]) / 2
                if inside(self.mx, self.my, row) and self.panel_visible(row):
                    self.rr(*row, 4, (255, 255, 255, 10))
                self.txt(('sgr', src), NAMES[src], row[0] + 6, cy, 11, S.TEXT, False, 'left', 'center')
                for j, dst in enumerate(C.STATES):
                    cx = row[0] + lab_w + col_w * (j + 0.5)
                    if src == dst:
                        self.txt(('sgd', src), '–', cx, cy, 11, (110, 110, 110, 255), False, 'center', 'center')
                        continue
                    on = dst in table[src]
                    box = (cx - 9, cy - 9, cx + 9, cy + 9)
                    hot = inside(self.mx, self.my, box) and self.panel_visible(box)
                    self.rr(*box, 4, S.BLUE if on else (S.FIELD_HOT if hot else S.FIELD))
                    if on:
                        S.icon_check(cx, cy, (255, 255, 255))
                    self.hit((cx - col_w / 2, row[1], cx + col_w / 2, row[3]),
                             lambda x, y, s_=src, d_=dst: self._states_toggle(s_, d_))
            if table != {k: set(v) for k, v in C.DEFAULT_TRANSITIONS.items()}:
                self.button(self.row(26, 4), 'Restore the shipped table', lambda: self.reset(('controller', 'TRANSITIONS')))

            self.heading('Where she goes when something ends', 'se')
            names = {'previous': 'What she was doing', 'IDLE': 'Idle', 'LISTENING': 'Listening'}
            for key, label in (('AFTER_SPEECH', 'After a response ends'), ('AFTER_INTERRUPT', 'After an interruption'),
                               ('AFTER_REACTION', 'After a touch reaction')):
                cur = getattr(C.AnimationController, key)
                self.stepper(self.row(28, 3), label, names.get(cur, str(cur)),
                             lambda k=key: self._states_after(k, -1), lambda k=key: self._states_after(k, 1), ('sa', key))
            row = self.row(46, 3)
            cur = float(C.AnimationController.LISTEN_TIMEOUT or 0.0)
            self.slider(row, 'Back to idle after', '0: she keeps listening.', cur,
                        0.0, 120.0, 1.0, ('sa', 'timeout'), lambda v: self.commit(('controller_tuning', 'LISTEN_TIMEOUT'), v),
                        '%.0f', (lambda: self.reset(('controller_tuning', 'LISTEN_TIMEOUT'))) if cur else None, 's')

            self.heading('Each state: blinking and base face', 'sb')
            self.paragraph('sbn', 'A state\'s blink rate multiplies how often she blinks there (1 is normal). The base face is '
                                  'added under whatever animation plays; "as authored" leaves the face to the animations.')
            blink = ctl.get('STATE_BLINK', {})
            faces = ctl.get('STATE_FACE', {})
            for st in C.STATES:
                self.txt(('ssn', st), NAMES[st], self.list_rect[0] + self.list_inner, self.list_y - 8, 12.5, S.TEXT, True,
                         'left', 'center')
                self.list_y -= 20
                self.paragraph(('ssm', st), MEANING[st], 9.3)
                cur = float(blink.get(st, 1.0))
                self.slider(self.row(46, 3), 'Blink rate', '', cur, 0.1, 3.0, 0.05, ('sb', st),
                            lambda v, s_=st: self.commit(('controller', 'STATE_BLINK', s_), round(v, 3)), '%.2f',
                            (lambda s_=st: self.reset(('controller', 'STATE_BLINK', s_))) if abs(cur - 1.0) > 1e-9 and
                            st not in ('LISTENING', 'THINKING', 'SPEAKING') else None, '×')
                face = faces.get(st) or {}
                lids = face.get('lids', face.get('lid_l'))
                for feat, label, val in (('lids', 'Eyelids', lids), ('brow_l', 'Left brow', face.get('brow_l')),
                                         ('brow_r', 'Right brow', face.get('brow_r'))):
                    shown = 'as authored' if val is None else (str(val) if feat != 'lids' else val)
                    self.stepper(self.row(26, 2), label, shown, lambda s_=st, f=feat: self._states_face(s_, f, -1),
                                 lambda s_=st, f=feat: self._states_face(s_, f, 1), ('sf', st, feat))
                self.list_y -= 8
            self.end_list()
            self.button((l + 18, b + 12, r - 18, b + 46), 'Reset every behavior state to the shipped ones',
                        lambda: self._states_reset(), danger=True)

    for name, fn in vars(StatesMixin).items():
        if callable(fn):
            setattr(cls, name, fn)
