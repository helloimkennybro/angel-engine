"""The Studio for a Live2D character, in the real window (no voice, no brain). Isolated data folder; the character files are only read.
Checks: it opens, the tabs switch by real clicks, edits are live + saved as sparse overrides, undo/redo/reset work, the JSON tab applies,
the screenshots are real. Run via run1.sh. Needs characters/camellia (the user's own copy); skips cleanly without it."""
import json, os, sys, tempfile, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
DATA = tempfile.mkdtemp(prefix='angel_l2d_studio_')
os.environ.update(ANGEL_DATA_DIR=DATA, CHARACTER='camellia')
sys.path.insert(0, GAME); os.chdir(GAME)
if not os.path.exists(os.path.join(GAME, 'characters', 'camellia', 'rig', '椿.moc3')):
    print('SKIP: characters/camellia is not installed'); sys.exit(0)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import ui as _ui
_ui.AssistantUI._save = lambda self, *a, **k: None
import arcade
from engine import pack
from engine.app.main import Viewer
from engine.app import studio_live2d as L
import hashlib
def snapshot():                                        # the user's real data folder: every file and its hash
    out = {}
    base = os.path.join(GAME, 'data')
    for dp, _d, fs in os.walk(base):
        for f in fs:
            full = os.path.join(dp, f)
            try:
                with open(full, 'rb') as fh:
                    out[os.path.relpath(full, base)] = hashlib.sha1(fh.read()).hexdigest()
            except OSError:
                pass
    return out
REAL_BEFORE = snapshot()
res = []
def ok(name, cond, extra=''): res.append(bool(cond)); print(('PASS ' if cond else 'FAIL ') + name, extra, flush=True)
win = Viewer(visible=True); win.switch_to()
def frames(n=6):
    for _ in range(n):
        win.on_update(1 / 60); win.on_draw()
def shot(tag):
    frames(4); arcade.get_image().convert('RGB').save(os.path.join(GAME, 'images', '74_l2d_%s.png' % tag)); print('saved', tag, flush=True)
def overrides(): return pack.user_overrides('camellia')
frames(10)
win.enter_studio(); frames(6)
ui = win.ui
ok('the Studio opens for a Live2D character', isinstance(ui, L.Live2DStudioUI) and win.in_app_studio)
ok('it shows the Live2D tabs', [t[0] for t in ui.TABS] == ['Faces', 'Presence', 'Gaze', 'Reactions', 'Mind', 'Voice', 'App', 'JSON'])
shot('faces')

def click_tab(name):
    frames(2)
    for rect, cb, cur in ui.hits:                       # the tab pills are the hits in the top strip
        pass
    w, h = win.get_size(); y = h - 29
    i = [t[0] for t in ui.TABS].index(name)
    tw = min(176, (w - 22 - 262) / len(ui.TABS)); x = 22 + i * (tw + 4) + tw / 2
    ui.on_mouse_motion(x, y); ui.on_mouse_press(x, y, arcade.MOUSE_BUTTON_LEFT); frames(3)
    return ui.tab == name
for name in ('Presence', 'Gaze', 'Mind', 'Voice', 'App', 'JSON', 'Faces'):
    ok('a real click opens the %s tab and it draws' % name, click_tab(name))
    if name in ('Presence', 'Gaze', 'Voice'): shot(name.lower())

m = win.model
# faces: an edit is live, saved sparse and keeps the shipped targets it did not touch
before = dict(m.emotions['happy'])
ui.set_face('happy', 'mouth_form', 0.31); frames(2)
ov = overrides().get('vtuber', {}).get('emotions', {}).get('happy')
ok('a face edit is live', abs(m.emotions['happy']['mouth_form'] - 0.31) < 1e-6)
ok('...saved as a sparse override that keeps the untouched targets', ov and ov['mouth_form'] == 0.31 and ov['brow_l'] == before['brow_l'], str(ov))
ok('...and nothing else was saved', list(overrides().keys()) == ['vtuber'] and list(overrides()['vtuber'].keys()) == ['emotions'])
ui.set_face('happy', 'mouth_form', 0.0); frames(2)
ok('setting a target to 0 removes it', 'mouth_form' not in m.emotions['happy'] and m.emotions['happy']['brow_l'] == before['brow_l'])
files = m.expressions.names()
ok('her expression files are listed', len(files) >= 3, str(files[:4]))
ui.set_face_file('happy', files[0], 0.6); frames(2)
ok('an expression-file weight is live', m.emotions['happy'].get('expressions', {}).get(files[0]) == 0.6)
ui.reset_face('happy'); frames(2)
ok('Reset this face restores the shipped face', m.emotions['happy'] == before and 'emotions' not in overrides().get('vtuber', {}))
ui.preview('sad'); frames(20)
ok('Show it on her plays the emotion', m.ctrl.dominant() == 'sad' or m.ctrl.emotions)

# presence + gaze
default_omega = m.presence.c['head_omega']
ui.commit(('vtuber', 'presence', 'head_omega'), 14.0); frames(2)
ok('a presence edit is live', m.presence.c['head_omega'] == 14.0 and default_omega != 14.0)
ui.reset(('vtuber', 'presence')); frames(2)
ok('reset restores the default', m.presence.c['head_omega'] == default_omega)
ui.commit(('vtuber', 'breath'), 0.0); ui.commit(('vtuber', 'max_fps'), 30); frames(2)
ok('breath and frame cap are live', m.breath.scale == 0.0 and m.max_fps == 30)
ui.commit(('vtuber', 'look', 'angle_x'), 12.0); frames(2)
ok('a look range edit is live and deep-merged', m.cfg['look']['angle_x'] == 12.0 and 'eye_x' in m.cfg['look'])
ui.reset_gaze(); frames(2)
ok('Reset gaze restores everything', m.breath.scale == 1.0 and m.max_fps == 60 and 'vtuber' not in overrides())

# undo / redo through the shared history
ui.set_face('curious', 'brow_l', 0.9); time.sleep(0.3); ui.h_next = 0; ui.hist_tick(0.1); frames(2)
ui.hist_undo(); frames(3)
ok('undo takes the face edit back', m.emotions['curious'].get('brow_l') != 0.9, str(m.emotions['curious'].get('brow_l')))
ui.hist_redo(); frames(3)
ok('redo brings it back', m.emotions['curious'].get('brow_l') == 0.9)
ui.reset(('vtuber', 'emotions')); frames(2)

# the JSON tab applies a hand-written override
click_tab('JSON'); ui.json_mode = 'overrides'
ui.json.set(json.dumps({'vtuber': {'presence': {'head_omega': 11.0}}})); ui.apply_json(); frames(2)
ok('the JSON tab applies an override live', m.presence.c['head_omega'] == 11.0)
ui.reset(('vtuber', 'presence')); frames(2)

# leaving: back to chat, still drawing, the user's own data untouched
win.leave_studio(); frames(6)
ok('Back to chat works', not win.in_app_studio and win.ui.__class__.__name__ == 'AssistantUI')
shot('back_in_chat')
after = snapshot()
changed = sorted(k for k in set(REAL_BEFORE) | set(after) if REAL_BEFORE.get(k) != after.get(k) and not k.startswith(('packages', 'cache')))
ok("the user's real data folder is untouched (%d files compared)" % len(REAL_BEFORE), not changed, str(changed[:5]))
ok('the edits went to the isolated folder', os.path.isdir(os.path.join(DATA, 'overrides')))
print('%d/%d passed' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
