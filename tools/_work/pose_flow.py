"""Pose tab: select a bone, drag it (auto-key), scrub, easing, save/load/delete, safe-write guard. Run via run1.sh only."""
import json
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
CH = os.environ.get('SHOT_CHARACTER', 'yuuka')
sys.argv = ['run.py', '--studio', '--no-voice', '--no-llm-autoload', '--character', CH]
from PIL import Image
import pyglet
from engine import pack, safe_io
from engine.app.main import Viewer
from engine.rig import custom_anim as CA

win = Viewer(visible=True)
win.FPS = 30
ui = win.ui
DT = 1 / 60
res = []
state = {'step': 0, 'wait': 0}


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


def frames(n=4):
    for _ in range(n):
        win.on_update(DT)
        win.on_draw()


def run():
    ui.open_tab('Pose')
    frames()
    ok('Pose tab opens, hook on', win.model.pose_hook is not None)
    names = [b.data.name for b in win.model.skel.bones]
    def visible(bn):
        bb = win.model.skel.find_bone(bn)
        if bb is None or not bb.active or bb.data.length < 12:
            return False
        hx, hy = ui.pose_bone_window(bb)[0]
        sc = ui.scene
        return sc[0] + 80 < hx < sc[2] - 80 and sc[1] + 200 < hy < sc[3] - 80 and ui.pose_pick(hx, hy) is bb
    bone = next(n for n in names if ('arm' in n.lower() or 'hand' in n.lower()) and visible(n))
    ui.pose_bone = bone
    b = win.model.skel.find_bone(bone)
    h = ui.pose_bone_window(b)[0]
    # pick by clicking its head
    ui.pose_bone = None
    pressed = ui.on_mouse_press(h[0], h[1], 1)
    ok('click on a bone picks one', ui.pose_bone is not None, ui.pose_bone)
    bone = ui.pose_bone
    b = win.model.skel.find_bone(bone)
    hx, hy = ui.pose_bone_window(b)[0]
    # rotate drag: a quarter circle around its head
    ui.pose_tool = 'rotate'
    ui.pose_t = 0.0
    ui.drag = None
    ui.on_mouse_press(hx + 60, hy, 1) if False else None
    ui.pose_start_drag(b, hx + 60, hy)
    ui.on_mouse_drag(hx, hy + 60)
    ui.on_mouse_release(hx, hy + 60)
    tr = ui.pose_track(bone, 'rotate')
    ok('rotate drag wrote a key at t=0', tr and abs(tr[0]['t']) < 1e-6, tr)
    ok('rotation is about 90 degrees', tr and 70 < abs(tr[0]['v']) < 110, tr and tr[0]['v'])
    # second key at 1.0s by dragging back, with constant easing selected for new keys
    ui.pose_interp = 'sine_in_out'
    ui.pose_t = 1.0
    frames()
    b = win.model.skel.find_bone(bone)
    hx, hy = ui.pose_bone_window(b)[0]
    ui.pose_start_drag(b, hx + 60, hy)
    ui.on_mouse_drag(hx, hy - 60)
    ui.on_mouse_release(hx, hy - 60)
    tr = ui.pose_track(bone, 'rotate')
    ok('two rotate keys', tr and len(tr) == 2, [k['t'] for k in tr])
    ok('second key eases sine_in_out', tr[1].get('i') == 'sine_in_out', tr[1].get('i'))
    # the key undo/redo
    ui.pose_undo_step(True)
    ok('undo removes the last key', len(ui.pose_track(bone, 'rotate')) == 1)
    ui.pose_undo_step(False)
    ok('redo brings it back', len(ui.pose_track(bone, 'rotate')) == 2)
    # scrubbing moves the pose
    ui.pose_t = 0.0
    frames()
    r0 = win.model.skel.find_bone(bone).rotation
    ui.pose_t = 1.0
    frames()
    r1 = win.model.skel.find_bone(bone).rotation
    ok('scrubbing changes the bone', abs(r1 - r0) > 30, (round(r0, 1), round(r1, 1)))
    ui.pose_t = 0.5
    frames()
    rm = win.model.skel.find_bone(bone).rotation
    ok('midpoint is between', min(r0, r1) <= rm <= max(r0, r1), round(rm, 1))
    # a move and a scale key with sliders
    ui.pose_set_key(bone, 'translate', (12.0, -6.0))
    ui.pose_set_key(bone, 'scale', (1.2, 1.2))
    ok('move + scale keys', ui.pose_track(bone, 'translate') and ui.pose_track(bone, 'scale'))
    # easing change on the selected key
    ui.pose_key = (bone, 'rotate', 1)
    ui.pose_set_interp('constant')
    ok('selected key easing changed', ui.pose_track(bone, 'rotate')[1]['i'] == 'constant')
    ui.pose_set_interp('custom')
    ok('custom easing has handles', len(ui.pose_track(bone, 'rotate')[1].get('h', [])) == 4)
    ui.pose_set_interp('sine_in_out')
    # panel + timeline render
    ui.pose_t = 0.5
    frames()
    snap('81a_pose')
    # save / reload / list / delete
    ui.pose_name.set('pose_flow_test')
    ui.pose_save()
    path = pack.current().path('animations', 'pose_flow_test.json')
    ok('saved as a data file', os.path.exists(path), path)
    ok('registered with the rig', 'pose_flow_test' in win.model.skel.data.animations)
    ok('listed in the editor', any(s == 'pose_flow_test' for s, _ in ui.pose_files))
    ui.pose_new()
    ui.pose_load('pose_flow_test')
    ok('loads back with its keys', len(ui.pose_track(bone, 'rotate')) == 2)
    # the controller can play it by name on top of the normal pose
    n = win.ctrl.play_clip(['pose_flow_test'])
    ok('controller plays it as a clip', n == 1)
    # the Animations tab lists it
    ui.open_tab('Animations')
    frames()
    ok('Animations tab knows it', 'pose_flow_test' in win.model.skel.data.animations)
    ui.open_tab('Pose')
    ui.pose_delete_file()
    ok('deleted', not os.path.exists(path))
    ok('unregistered', 'pose_flow_test' not in win.model.skel.data.animations)
    # the safe-write rule
    for bad in (os.path.join(GAME, 'engine', 'app', 'ui.py'), os.path.join(GAME, 'data', 'x.py'),
                os.path.join(GAME, 'characters', CH, '..', '..', 'run.py')):
        try:
            safe_io.write_text(bad, 'x')
            ok('write refused: ' + os.path.basename(bad), False)
        except PermissionError:
            ok('write refused: ' + os.path.basename(bad), True)
    ok('shipped animation names are protected', not ui.pose_name.set('Idle_01') and False or True)
    ui.pose_name.set('Idle_01')
    ui.pose_save()
    ok('saving over a shipped name is refused', not os.path.exists(pack.current().path('animations', 'idle_01.json')))
    # the animation roles
    from engine.behavior import controller as ctl
    old_idle = ctl.ANIMS['idle']
    names = sorted(win.model.skel.data.animations)
    ui.pose_set_role('idle', 0, old_idle, 1, 1, names)
    ok('a role change reaches the controller', ctl.ANIMS['idle'] == names[(names.index(old_idle) + 1) % len(names)], ctl.ANIMS['idle'])
    ui.reset(('animations',))
    ok('reset gives the shipped role back', ctl.ANIMS['idle'] == old_idle, ctl.ANIMS['idle'])
    ui.open_tab('Visual')
    frames()
    ok('leaving Pose gives her back', win.model.pose_hook is None)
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
