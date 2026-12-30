"""Studio functional check: real mouse events through the Viewer, then the saved overrides and the live app state.
Leaves no files behind (the Studio's overrides for the character are removed at the end)."""
import json
import math
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
sys.argv = ['run.py', '--studio', '--no-voice', '--no-llm-autoload', '--character', 'yuuka']
import arcade
from engine import pack
from engine.app.main import Viewer
from engine.rig import jiggle

win = Viewer(visible=True)
win.FPS = 30
ui = win.ui
cid = pack.current().id
ov = pack.override_file(cid)
had = os.path.exists(ov)
assert not had, 'refusing to run over real user overrides: ' + ov
ok = []


def check(name, cond, extra=''):
    ok.append(bool(cond))
    print(('PASS ' if cond else 'FAIL ') + name, extra)


def frames(n=3):
    win.switch_to()
    for _ in range(n):
        win.on_update(1 / 60)
        win.on_draw()


try:
    for _ in range(30):
        win.on_update(1 / 60)
    frames()
    shapes = {s['id']: s for s in ui.shapes()}
    c1 = shapes[('chest', 0)]
    before = list(ui.chest_circles()[0])
    cx, cy = c1['c']
    win.on_mouse_press(cx, cy, arcade.MOUSE_BUTTON_LEFT, 0)
    win.on_mouse_drag(cx + 40, cy + 10, 40, 10, arcade.MOUSE_BUTTON_LEFT, 0)
    win.on_mouse_release(cx + 40, cy + 10, arcade.MOUSE_BUTTON_LEFT, 0)
    frames()
    after = ui.chest_circles()[0]
    check('drag moves a chest circle', math.hypot(after[0] - before[0], after[1] - before[1]) > 3, f'{before[:2]} -> {after[:2]}')
    saved = json.load(open(ov))['chest']['HIT_CIRCLES']
    check('the move is saved to the overrides file', abs(saved[0][0] - after[0]) < 1e-6)
    check('the live physics hit test uses it', abs(jiggle.ChestJiggle.HIT_CIRCLES[0][0] - after[0]) < 1e-6)

    s = {q['id']: q for q in ui.shapes()}[('chest', 0)]
    hx, hy = s['c'][0] + s['r'], s['c'][1]
    r0 = ui.chest_circles()[0][2]
    win.on_mouse_press(hx, hy, arcade.MOUSE_BUTTON_LEFT, 0)
    win.on_mouse_drag(hx + 30, hy, 30, 0, arcade.MOUSE_BUTTON_LEFT, 0)
    win.on_mouse_release(hx + 30, hy, arcade.MOUSE_BUTTON_LEFT, 0)
    check('the handle resizes it', ui.chest_circles()[0][2] > r0 + 2, f'{r0:.1f} -> {ui.chest_circles()[0][2]:.1f}')

    n = len(ui.regions())
    ui.add_region()
    frames()
    check('+ New area adds a region', len(ui.regions()) == n + 1)
    reg = ui.regions()[-1]
    ui.set_region(reg, emotion='happy', intensity=0.6)
    check('region settings save', json.load(open(ov))['regions'][-1].get('emotion') == 'happy')
    point = {q['id']: q for q in ui.shapes()}[('region', reg['id'])]['c']
    hit = win.model.region_at(*win.to_skeleton(*point))
    check('the new region is hit by the model', hit is not None and hit.get('id') == reg['id'], str(hit and hit.get('id')))
    frames()
    ui.delete_region(reg)
    check('delete removes it', len(ui.regions()) == n)

    ui.commit(('controller_tuning', next(iter(pack.current().cfg['controller_tuning']))), 1.0)
    check('a Tuning value is saved', 'controller_tuning' in json.load(open(ov)))

    ui.clip = [next(iter(win.model.skel.data.animations))]
    ui.clip_name.set('flow test')
    ui.save_clip()
    check('a clip is saved', 'flow test' in (json.load(open(ov)).get('clips') or {}) or any(
        c.get('name') == 'flow test' for c in (json.load(open(ov)).get('clips') or []) if isinstance(c, dict)))
    ui.reset_areas()
    frames()
    check('reset to default returns the shipped circles', ui.chest_circles()[0][:2] == before[:2])
finally:
    if os.path.exists(ov):
        os.remove(ov)
    for extra in (pack.override_file(cid + '.lines'),):
        if os.path.exists(extra):
            os.remove(extra)
print('RESULT', sum(ok), '/', len(ok))
