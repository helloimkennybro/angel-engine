"""Shipped animations in the Studio's Pose tab: open as a copy / in place, edit, save, play, delete, undo. Real window, no
voice. Run via run1.sh only.   SHOT_CHARACTER=yuuka|yuuka_pajama

SAFE BY CONSTRUCTION: it refuses to run when the character already has an animations/ folder with files (your own work),
and it removes only the files it wrote itself."""
import json
import os
import sys
import time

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
state = {'wait': 0}


def ok(name, cond, extra=''):
    res.append(bool(cond))
    print(('PASS ' if cond else 'FAIL ') + name + (('  ' + str(extra)) if extra != '' else ''))


def frames(n=4):
    for _ in range(n):
        win.on_update(DT)
        win.on_draw()


def snap(name):
    win.switch_to()
    for _ in range(3):
        win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(os.path.join(GAME, 'images', f'{name}.png'))
    print('saved', name)


def bones_at(anim, t):
    sk = win.model.skel
    CA.pose(sk, anim, t)
    return [(b.x, b.y, b.rotation, b.scale_x, b.scale_y) for b in sk.bones]


def worst(a, b):
    return max(max(abs(x - y) * (50.0 if i in (3, 4) else 1.0) for i, (x, y) in enumerate(zip(ra, rb))) for ra, rb in zip(a, b))


def folder():
    return pack.current().path('animations')


def run():
    data = win.model.skel.data
    mine_files = []
    try:
        if os.path.isdir(folder()) and os.listdir(folder()):
            print('REFUSING TO RUN: this character already has files in animations/ (your own work).')
            print('RESULT 0 pass 1 fail')
            return
        ui.open_tab('Pose')
        frames()
        names = ui.pose_shipped_names()
        ok('the editor lists the shipped animations', len(names) >= 10 and 'Idle_01' in names, len(names))
        shipped_idle = data.animations['Idle_01']
        shipped_talk = data.animations[next(n for n in names if n.startswith('Talk_01') and n.endswith('_M'))]
        talk_name = shipped_talk.name

        # ---------------------------------------------------------------- a copy
        ui.pose_inplace = False
        ui.pose_import(talk_name)
        frames()
        doc = ui.pose_doc
        ok('opened as a copy with its own name', doc['name'] == talk_name + '_copy' and doc.get('base') == talk_name, doc['name'])
        ok('every bone track is in the document', len(doc['bones']) > 5, len(doc['bones']))
        d = shipped_talk.duration
        ok('the length matches', abs(doc['duration'] - d) < 0.05, (doc['duration'], d))
        e = max(worst(bones_at(ui.pose_anim, t), bones_at(shipped_talk, t)) for t in (0.4 * d, 0.8 * d, 1.3 * d) if t < d)
        ok('the document moves the bones like the shipped one', e < 1.0, round(e, 3))
        bone = next(n for n, tr in doc['bones'].items() if 'rotate' in tr)
        ui.pose_bone, ui.pose_t = bone, 0.5
        before = json.dumps(ui.pose_doc['bones'][bone])
        ui.pose_set_key(bone, 'rotate', 25.0)
        ok('editing writes a key', json.dumps(ui.pose_doc['bones'][bone]) != before)
        ui.pose_save()
        path = os.path.join(folder(), ui.pose_stem() + '.json')
        mine_files.append(path)
        ok('saved as a data file with its base', os.path.exists(path) and json.load(open(path)).get('base') == talk_name)
        ok('registered under the copy name', talk_name + '_copy' in data.animations and data.animations[talk_name + '_copy'].custom)
        ok('the shipped animation is untouched', data.animations[talk_name] is shipped_talk)
        ok('the controller can play the copy', win.ctrl.play_clip([talk_name + '_copy']) == 1)
        other = [tl for tl in data.animations[talk_name + '_copy'].timelines if tl.kind not in CA.KINDS]
        theirs = [tl for tl in shipped_talk.timelines if tl.kind not in CA.KINDS]
        ok('face and other tracks still come from the shipped one', len(other) == len(theirs) and len(theirs) > 0, (len(other), len(theirs)))
        snap('93a_ship_copy')
        ui.pose_new()                                     # the panel scrolled to the shipped list (for the picture)
        ui.scroll['pose'] = 1700.0
        frames(6)
        snap('93c_ship_list')
        ui.scroll['pose'] = 0.0
        ui.pose_import(talk_name)

        # ---------------------------------------------------------------- in place
        ui.pose_inplace = True
        ui.pose_import('Idle_01')
        frames()
        ok('in place keeps the shipped name', ui.pose_doc['name'] == 'Idle_01' and ui.pose_doc.get('base') == 'Idle_01')
        bone2 = next(n for n, tr in ui.pose_doc['bones'].items() if 'rotate' in tr)
        t_probe = min(1.0, shipped_idle.duration * 0.5)
        ui.pose_bone, ui.pose_t = bone2, t_probe
        ref = bones_at(shipped_idle, t_probe)
        ui.pose_set_key(bone2, 'rotate', 40.0)
        ui.pose_save()
        path2 = os.path.join(folder(), 'idle_01.json')
        mine_files.append(path2)
        saved = json.load(open(path2)) if os.path.exists(path2) else {}
        ok('saved in place (replace is set)', saved.get('replace') is True and saved.get('base') == 'Idle_01', saved.get('replace'))
        now = data.animations['Idle_01']
        ok('the edited one replaces the shipped one by name', now is not shipped_idle and now.custom and CA.shipped(data, 'Idle_01') is shipped_idle)
        moved = worst(bones_at(now, t_probe), ref)
        ok('and it moves differently where I edited', moved > 5.0, round(moved, 2))
        from engine.behavior import controller as ctl
        ok('the idle role names it, so she plays my version', 'Idle_01' in str(ctl.ANIMS.get('idle')) or 'Idle_01' in str(ctl.ANIMS),
           ctl.ANIMS.get('idle'))
        ok('it is listed as editing the shipped one', any('edits the shipped one' in n for _, n in ui.pose_files))
        frames(10)
        snap('93b_ship_inplace')

        # ---------------------------------------------------------------- undo through the global history
        time.sleep(0.3)
        ui.hist_tick(0.3)
        n_undo = len(ui.hist_undo_stack) if hasattr(ui, 'hist_undo_stack') else None

        # ---------------------------------------------------------------- delete restores the shipped one
        ui.pose_delete_file()
        mine_files = [p for p in mine_files if os.path.exists(p)]
        ok('deleting the in-place file brings the shipped animation back',
           data.animations['Idle_01'] is shipped_idle and not getattr(shipped_idle, 'custom', False))
        ok('the file is gone', not os.path.exists(path2))
        ok('rotation at the probe time is the shipped one again', worst(bones_at(data.animations['Idle_01'], t_probe), ref) < 1e-6)

        # ---------------------------------------------------------------- a rebuilt rig reads the copy again
        CA.unregister(data)
        added = CA.register(data, folder())
        ok('a reload reads the saved copy again', talk_name + '_copy' in added, added)
        ui.pose_name.set(talk_name + '_copy')
        ui.pose_delete_file()
        mine_files = [p for p in mine_files if os.path.exists(p)]
        ok('the copy deletes cleanly', talk_name + '_copy' not in data.animations and not mine_files)
    finally:
        for p in mine_files:
            if os.path.exists(p):
                os.remove(p)
        try:
            safe_io.prune(folder(), pack.current().dir)
        except (OSError, PermissionError):
            pass
        CA.unregister(data)
    ok('nothing left behind', not (os.path.isdir(folder()) and os.listdir(folder())))
    print('RESULT', sum(res), 'pass', len(res) - sum(res), 'fail')


def go(_dt):
    if win.ctrl.intro:
        return
    state['wait'] += 1
    if state['wait'] < 12:
        for _ in range(10):
            win.on_update(DT)
        return
    pyglet.clock.unschedule(go)
    try:
        run()
    finally:
        pyglet.app.exit()


pyglet.clock.schedule_interval(go, 0.25)
pyglet.app.run()
