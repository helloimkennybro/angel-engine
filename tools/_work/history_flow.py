"""Undo / redo / Reset all and the States tab, in the real Studio window. Run via run1.sh only.

SAFE BY CONSTRUCTION: it refuses to run if any of the user's own tweak files exist (the overrides file, the interface
file, the voice layer, added voice clips, saved animations, reset backups), so the only files it ever deletes are the ones it
made itself a moment earlier."""
import glob
import json
import os
import shutil
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
CH = os.environ.get('SHOT_CHARACTER', 'yuuka')
sys.argv = ['run.py', '--studio', '--no-voice', '--no-llm-autoload', '--character', CH]
import arcade
from PIL import Image
import pyglet
from engine import pack, safe_io, paths
from engine.app import ui_params
from engine.app.main import Viewer
from engine.behavior import controller as C

win = Viewer(visible=True)
win.FPS = 30
ui = win.ui
DT = 1 / 60
res = []
state = {'wait': 0}
OV = pack.override_file(CH)
APP = ui_params.PATH
ANIM_DIR = pack.current().path('animations')


def ok(name, cond, extra=''):
    res.append(bool(cond))
    print(('PASS ' if cond else 'FAIL ') + name + (('  ' + str(extra)) if extra != '' else ''))


def snap(name):
    win.switch_to()
    for _ in range(3):
        win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(os.path.join(GAME, 'images', f'{name}.png'))
    print('saved', name)


def frames(n=3):
    for _ in range(n):
        win.on_update(DT)
        win.on_draw()


def tick():
    """Let the history see what changed (it polls every quarter second)."""
    ui.h_next = 0.0
    ui.hist_tick(0)


def user_data_present():
    """Paths of the user's own tweak files that exist right now."""
    conf, rec, _ = ui.v_paths()
    candidates = [OV, APP, sys.modules['voice_config'].user_path(conf), os.path.join(rec, 'user'),
                  os.path.join(paths.DATA, 'backups')]
    candidates += glob.glob(os.path.join(ANIM_DIR, '*.json'))
    return [p for p in candidates if os.path.exists(p)]


def cleanup():
    """Only called after the guard passed: every file here was made by this test."""
    for p in (OV, APP):
        if os.path.exists(p):
            os.remove(p)
    try:
        conf, rec, _ = ui.v_paths()
        up = sys.modules['voice_config'].user_path(conf)
        if os.path.exists(up):
            os.remove(up)
        shutil.rmtree(os.path.join(rec, 'user'), ignore_errors=True)
        shutil.rmtree(os.path.join(rec, '.trash'), ignore_errors=True)
    except Exception as e:     # noqa: BLE001
        print('cleanup voice:', e)
    for f in glob.glob(os.path.join(ANIM_DIR, 'hist_test*.json')):
        os.remove(f)
    for f in glob.glob(os.path.join(paths.DATA, 'backups', f'{CH}-*.json')):
        os.remove(f)
    try:
        os.rmdir(os.path.join(paths.DATA, 'backups'))
    except OSError:
        pass
    try:
        safe_io.prune(ANIM_DIR, pack.current().dir)
    except Exception:       # noqa: BLE001
        pass
    win.reload_config()


def run():
    K = arcade.key
    present = user_data_present()
    if present:
        print('REFUSING TO RUN: these are your own files and this test would delete them:', present)
        print('RESULT 0 pass 1 fail')
        pyglet.app.exit()
        return
    try:
        ui.hist_init()
        ok('starts with nothing to undo', not ui.h_undo and not ui.h_redo)
        base_lively = C.AnimationController.LIVELY

        # ---- a tweak, merged drags, undo / redo
        ui.open_tab('Tuning')
        ui.commit(('controller_tuning', 'LIVELY'), 0.5)
        tick()
        ui.commit(('controller_tuning', 'LIVELY'), 0.6)
        tick()
        ok('two quick edits are one step', len(ui.h_undo) == 1, [e['label'] for e in ui.h_undo])
        ok('its label names what changed', 'controller_tuning' in ui.h_undo[-1]['label'], ui.h_undo[-1]['label'])
        ok('the tweak is live', abs(C.AnimationController.LIVELY - 0.6) < 1e-9)
        ui.hist_undo()
        frames()
        ok('undo gives the shipped value back', abs(C.AnimationController.LIVELY - base_lively) < 1e-9 and not os.path.exists(OV),
           C.AnimationController.LIVELY)
        ui.hist_redo()
        ok('redo brings the tweak back', abs(C.AnimationController.LIVELY - 0.6) < 1e-9 and os.path.exists(OV))
        ui.hist_undo()

        # ---- the keyboard
        ui.commit(('controller_tuning', 'LIVELY'), 0.45)
        tick()
        ui.on_key_press(K.Z, K.MOD_COMMAND)
        ok('Cmd+Z undoes', abs(C.AnimationController.LIVELY - base_lively) < 1e-9)
        ui.on_key_press(K.Z, K.MOD_COMMAND | K.MOD_SHIFT)
        ok('Cmd+Shift+Z redoes', abs(C.AnimationController.LIVELY - 0.45) < 1e-9)
        ui.on_key_press(K.Z, K.MOD_COMMAND)
        ui.h_undo.clear()
        ui.h_redo.clear()

        # ---- the interface values
        key0 = ui_params.SCHEMA[0][1]
        ui._app_set(key0, 1.4)
        tick()
        ok('an interface edit is a step', len(ui.h_undo) == 1 and os.path.exists(APP), ui.h_undo[-1]['label'] if ui.h_undo else '')
        ui.hist_undo()
        ok('undo removes the interface file again', not os.path.exists(APP) and
           abs(ui_params.load()[key0] - ui_params.KEYS[key0][2]) < 1e-9)
        ui.h_redo.clear()

        # ---- the voice layer and a clip delete
        conf, rec, _ = ui.v_paths()
        vc = sys.modules['voice_config']
        VUSER = vc.user_path(conf)
        ui.v_edit(lambda u, m: u.__setitem__('_steps', 6))
        tick()
        ok('a voice edit is a step', os.path.exists(VUSER) and 'voice' in ui.h_undo[-1]['label'], ui.h_undo[-1]['label'])
        ui.hist_undo()
        ok('undo removes the voice layer', not os.path.exists(VUSER))
        ui.h_redo.clear()
        ui.h_undo.clear()
        durs = ui.v_load(force=True)['durations']
        src = os.path.join(rec, next(f for f in sorted(os.listdir(rec)) if f.endswith('.ogg') and 3.0 < durs.get(f, 0) < 9.0))
        ui.v_dataset.set('hist_test')
        ui.v_add_clip(src)
        tick()
        rel = next(iter(json.load(open(VUSER))['_user_clips']))
        copy = os.path.join(rec, rel)
        ok('the added clip is on disk', os.path.isfile(copy))
        time.sleep(1.0)                                    # (a person cannot add and remove a clip within one step's merge window)
        ui.v_remove_clip(rel)
        tick()
        ok('removing it moves the file to the trash', not os.path.exists(copy) and os.path.isfile(os.path.join(rec, '.trash', rel)))
        ui.hist_undo()
        ok('undo puts the audio file back', os.path.isfile(copy) and rel in json.load(open(VUSER))['_user_clips'])
        ui.hist_undo()
        ok('undoing the add removes the voice layer again', not os.path.exists(VUSER))
        shutil.rmtree(os.path.join(rec, 'user'), ignore_errors=True)
        shutil.rmtree(os.path.join(rec, '.trash'), ignore_errors=True)
        ui.h_undo.clear()
        ui.h_redo.clear()
        tick()

        # ---- a saved animation
        os.makedirs(ANIM_DIR, exist_ok=True)
        doc = {'format': 1, 'name': 'hist_test', 'duration': 1.0, 'loop': False, 'bones': {}}
        safe_io.write_text(os.path.join(ANIM_DIR, 'hist_test.json'), json.dumps(doc))
        tick()
        ok('a saved animation is a step', 'animation hist_test' in ui.h_undo[-1]['label'], ui.h_undo[-1]['label'])
        ui.hist_undo()
        ok('undo removes the animation file', not os.path.exists(os.path.join(ANIM_DIR, 'hist_test.json')))
        ui.hist_redo()
        ok('redo brings it back', os.path.exists(os.path.join(ANIM_DIR, 'hist_test.json')))
        ui.h_undo.clear()
        ui.h_redo.clear()

        # ---- the state machine
        ui.open_tab('States')
        frames()
        ok('the States tab draws', ui.tab == 'States')
        snap('90a_states')
        ui._states_toggle('IDLE', 'SPEAKING')
        tick()
        ok('unticking a cell changes the live table', 'SPEAKING' not in C.TRANSITIONS['IDLE'] and 'LISTENING' in C.TRANSITIONS['IDLE'])
        ok('it is saved as a tweak, not in character.json',
           json.load(open(OV))['controller']['TRANSITIONS']['IDLE'] == ['LISTENING', 'THINKING', 'REACTING'])
        ui.hist_undo()
        ok('undo puts the tick back', C.TRANSITIONS['IDLE'] == {'LISTENING', 'THINKING', 'SPEAKING', 'REACTING'})
        ui._states_after('AFTER_SPEECH', 1)
        ui._states_after('AFTER_REACTION', 1)
        ui.commit(('controller_tuning', 'LISTEN_TIMEOUT'), 12.0)
        got = (C.AnimationController.AFTER_SPEECH, C.AnimationController.AFTER_REACTION, C.AnimationController.LISTEN_TIMEOUT)
        ok('the end-of-event choices reach the controller', got == ('IDLE', 'IDLE', 12.0), got)
        ui._states_face('IDLE', 'brow_l', 1)
        ui._states_face('THINKING', 'brow_r', 1)
        frames()
        ok('a base face can be set for a state', pack.current().cfg['controller']['STATE_FACE']['IDLE'].get('brow_l') == 1)
        ui.commit(('controller', 'STATE_FACE', 'THINKING', 'brow_l'), None)
        ok('null removes a shipped face feature', 'brow_l' not in C.STATE_FACE['THINKING'] and C.STATE_FACE['THINKING'].get('brow_r') == 2,
           C.STATE_FACE['THINKING'])
        ui.commit(('controller', 'STATE_BLINK', 'IDLE'), 1.7)
        ok('a blink rate for a state with none shipped', pack.current().cfg['controller']['STATE_BLINK']['IDLE'] == 1.7)
        frames(20)
        win.ctrl.think()
        frames(10)
        win.ctrl.speak_begin()
        frames(10)
        ok('with edits in place she still thinks and speaks', win.ctrl.state == 'SPEAKING', win.ctrl.state)
        win.ctrl.speak_end()
        frames(10)
        ok('after a response she goes where the table says', win.ctrl.state == 'IDLE', win.ctrl.state)
        ui._states_reset()
        ok('Reset every behavior state restores the shipped ones',
           C.TRANSITIONS == {k: set(v) for k, v in C.DEFAULT_TRANSITIONS.items()} and
           C.AnimationController.AFTER_SPEECH == 'LISTENING' and C.AnimationController.LISTEN_TIMEOUT == 0.0 and
           C.STATE_FACE['THINKING'] == {'brow_l': 2, 'brow_r': 1} and 'IDLE' not in pack.current().cfg['controller']['STATE_BLINK'],
           (C.AnimationController.AFTER_SPEECH, C.STATE_FACE['THINKING']))
        ui.h_undo.clear()
        ui.h_redo.clear()
        tick()

        # ---- Reset all: two clicks, a backup, undoable
        ui.commit(('controller_tuning', 'LIVELY'), 0.5)
        ui._app_set(key0, 1.3)
        ui.v_edit(lambda u, m: u.__setitem__('_steps', 7))
        safe_io.write_text(os.path.join(ANIM_DIR, 'hist_test2.json'), json.dumps(dict(doc, name='hist_test2')))
        tick()
        mine = [OV, APP, VUSER, os.path.join(ANIM_DIR, 'hist_test2.json')]
        ok('four kinds of edits are on disk', all(os.path.exists(p) for p in mine),
           [os.path.basename(p) for p in mine if not os.path.exists(p)])
        snap('90b_before_reset')
        ui.hist_reset_all()
        frames()
        ok('the first click only arms the button', all(os.path.exists(p) for p in mine))
        snap('90c_reset_armed')
        ui.hist_reset_all()
        frames()
        ok('the second click removes every tweak', not any(os.path.exists(p) for p in mine),
           [os.path.basename(p) for p in mine if os.path.exists(p)])
        ok('and she is the shipped character again', abs(C.AnimationController.LIVELY - base_lively) < 1e-9 and
           'hist_test2' not in win.model.skel.data.animations)
        backups = glob.glob(os.path.join(paths.DATA, 'backups', f'{CH}-*.json'))
        ok('a backup of what she had was written first', len(backups) == 1 and len(json.load(open(backups[0]))) >= 4, backups)
        ok('character.json is untouched by the reset', os.path.exists(pack.current().path('character.json')))
        ok('the reset is itself an undo step', ui.h_undo and ui.h_undo[-1]['label'] == 'Reset all',
           ui.h_undo[-1]['label'] if ui.h_undo else '')
        ui.hist_undo()
        frames()
        ok('undo brings everything back', all(os.path.exists(p) for p in mine) and abs(C.AnimationController.LIVELY - 0.5) < 1e-9)
        ok('including the saved animation, live in the rig', 'hist_test2' in win.model.skel.data.animations)
        snap('90d_after_undo')
        ui.open_tab('Visual')
        frames()
        ok('the Visual tab still draws with the buttons in the strip', ui.tab == 'Visual')
    finally:
        cleanup()
        ok('cleanup left no tweak files', not any(os.path.exists(p) for p in (OV, APP)))
        ok('and no leftover folders', not os.path.isdir(os.path.join(paths.DATA, 'backups')) and
           (not os.path.isdir(ANIM_DIR) or not os.listdir(ANIM_DIR)))
    print('RESULT', sum(res), 'pass', len(res) - sum(res), 'fail')
    pyglet.app.exit()


def go(_dt):
    if win.ctrl.intro:
        return
    state['wait'] += 1
    if state['wait'] < 12:
        for _ in range(10):
            win.on_update(DT)
        return
    pyglet.clock.unschedule(go)
    run()


pyglet.clock.schedule_interval(go, 0.25)
pyglet.app.run()
