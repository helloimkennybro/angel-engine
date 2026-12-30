"""The behavior-state data (character.json controller.TRANSITIONS, controller_tuning AFTER_* / LISTEN_TIMEOUT): the
shipped values reproduce the old table exactly, an edited table is used, and an edited table can never trap her.
No window: the controller runs on a stand-in rig."""
import os, sys, json, copy
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from engine import pack
from engine.behavior import controller as C

fails = 0
def ok(name, cond, detail=''):
    global fails
    fails += (not cond)
    print('PASS' if cond else 'FAIL', name, detail)

OLD = {'IDLE': {'LISTENING', 'THINKING', 'SPEAKING', 'REACTING'}, 'LISTENING': {'IDLE', 'THINKING', 'SPEAKING', 'REACTING'},
       'THINKING': {'IDLE', 'LISTENING', 'SPEAKING', 'REACTING', 'INTERRUPTED'},
       'SPEAKING': {'IDLE', 'LISTENING', 'THINKING', 'REACTING', 'INTERRUPTED'},
       'REACTING': {'IDLE', 'LISTENING', 'THINKING', 'SPEAKING', 'INTERRUPTED'},
       'INTERRUPTED': {'IDLE', 'LISTENING', 'THINKING', 'SPEAKING'}}
class Cfg:
    """what the app hands configure(): the character data with lists as tuples"""
    def __init__(self, cfg):
        self.cfg = cfg
    def get(self, k, default=None):
        return pack._tuples(self.cfg[k]) if k in self.cfg else default

for cid in ('yuuka', 'yuuka_pajama'):
    C.configure(pack.switch(cid))
    ok(f'{cid}: shipped table equals the old one', C.TRANSITIONS == OLD)
    ok(f'{cid}: shipped exits', (C.AnimationController.AFTER_SPEECH, C.AnimationController.AFTER_INTERRUPT,
       C.AnimationController.AFTER_REACTION, C.AnimationController.LISTEN_TIMEOUT) == ('LISTENING', 'LISTENING', 'previous', 0.0))

# an edited table
pack.switch('yuuka')
cfg = copy.deepcopy(pack.current().cfg)
cfg['controller']['TRANSITIONS']['IDLE'] = ['LISTENING']
C.configure(Cfg(cfg))
ok('an edited row is used', C.TRANSITIONS['IDLE'] == {'LISTENING'})
ok('other rows keep their values', C.TRANSITIONS['SPEAKING'] == OLD['SPEAKING'])
cfg['controller']['TRANSITIONS'] = {'IDLE': ['NOPE', 'IDLE', 'SPEAKING']}
C.configure(Cfg(cfg))
ok('unknown names and self-loops are dropped', C.TRANSITIONS['IDLE'] == {'SPEAKING'})
ok('a state the data omits keeps its shipped row', C.TRANSITIONS['REACTING'] == OLD['REACTING'])
C.configure(pack.current())
ok('removing the tweak gives the shipped table back', C.TRANSITIONS == OLD)

class Stub(C.AnimationController):
    def __init__(self):
        self.state, self.prev, self.listen_left = 'SPEAKING', 'IDLE', 0.0
        self.layers, self.speech = {}, None
        self.glance, self.glance_timer = None, 0
        self.think_spot = 0
        self.expr = type('E', (), {'notice': lambda s: None})()
    def _present(self): pass
    def blink_soon(self): pass
    def _glance_gap(self): return 1.0
C.STATE_FACE = {s: {} for s in C.STATES}
s = Stub()
C.TRANSITIONS = {k: set() for k in C.STATES}              # a table that allows nothing at all
ok('a table with no exits refuses a normal request', s.enter('LISTENING') is False)
ok('her own exit still gets out (to IDLE)', s._leave('LISTENING') is True and s.state == 'IDLE', s.state)
C.TRANSITIONS = {k: set(v) for k, v in OLD.items()}
s.state = 'LISTENING'
C.AnimationController.LISTEN_TIMEOUT = 5.0
s.enter('IDLE'); s.enter('LISTENING')
ok('entering LISTENING starts the timeout', abs(s.listen_left - 5.0) < 1e-9, s.listen_left)
C.AnimationController.LISTEN_TIMEOUT = 0.0
C.configure(pack.current())
print('RESULT', 'ALL PASS' if not fails else f'{fails} FAILED')
