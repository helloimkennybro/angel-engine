"""Real window, Camellia: where does she look / tilt for a cursor at left, right, up, down? Usage: vtuber_look.py out.png"""
import os, sys
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ.setdefault('CHARACTER', 'camellia'); sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
import arcade
from PIL import Image, ImageDraw
out = sys.argv[1]
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None        # nothing a test does may be written to the user's data
win = M.Viewer(visible=True)
if win.ui is not None: win.ui._save = lambda _n, _d: None        # a test never writes the user's settings or chats; m = win.model; c = m.ctrl
def run(sec):
    for _ in range(int(sec * 60)): win.on_update(1 / 60)
def snap(label):
    win._sync_viewport(); win.on_draw()
    im = arcade.get_image().convert('RGB').crop((960, 100, 1600, 620)).resize((400, 325))
    d = ImageDraw.Draw(im); d.text((6, 5), label, fill=(200, 0, 0)); return im
shots = []
run(1.0)
for label, pos in (('cursor RIGHT (+900,+300)', (900.0, 300.0)), ('cursor LEFT (-900,+300)', (-900.0, 300.0)),
                   ('cursor UP (0,+1400)', (0.0, 1400.0)), ('cursor DOWN (0,-200)', (0.0, -200.0)), ('cursor centre', (0.0, 760.0))):
    c.cursor(pos); run(1.8); shots.append(snap(label))
    cm = m.cm; print(label, {k: round(cm.get(k), 1) for k in ('ParamAngleX', 'ParamAngleY', 'ParamAngleZ', 'ParamBodyAngleX', 'ParamBodyAngleZ', 'ParamEyeBallX', 'ParamEyeBallY')})
sheet = Image.new('RGB', (400 * 3, 325 * 2), (255, 255, 255))
for k, im in enumerate(shots): sheet.paste(im, ((k % 3) * 400, (k // 3) * 325))
sheet.save(out); print('saved', out)
win.close()
