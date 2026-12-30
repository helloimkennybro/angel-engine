"""Real window, Camellia, no voice: drive the controller through idle / cursor / thinking / speaking / emotions /
touch and save a contact sheet of her face. Usage: vtuber_behavior.py out_sheet.png"""
import os, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ.setdefault('CHARACTER', 'camellia'); sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
import arcade
from PIL import Image, ImageDraw
out = sys.argv[1]
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None        # nothing a test does may be written to the user's data
win = M.Viewer(visible=True)
if win.ui is not None:
    win.ui._save = lambda _n, _d: None        # a test never writes the user's settings or chats
m = win.model
c = m.ctrl
def run(sec):
    for _ in range(int(sec * 60)): win.on_update(1 / 60)
def snap(label):
    win._sync_viewport(); win.on_draw()
    im = arcade.get_image().convert('RGB').crop((880, 60, 1700, 640)).resize((410, 290))
    ImageDraw.Draw(im).text((6, 5), label, fill=(200, 0, 0)); return im
shots = []
run(1.0); shots.append(snap('idle 1s'))
c.cursor((800.0, 1000.0)); run(1.6); shots.append(snap('cursor right-up'))
c.cursor((-800.0, 100.0)); run(1.6); shots.append(snap('cursor left-down'))
c.cursor(None); run(1.5); shots.append(snap('cursor gone'))
c.post('think', rid=1); run(1.8); shots.append(snap('thinking 1.8s (%s)' % c.state))
c.post('speak_begin', rid=1); run(0.3); c.lips.set_level(0.9); run(0.3); shots.append(snap('speaking, mouth 0.9'))
c.lips.set_level(0.0); c.post('speak_end', rid=1); run(0.5)
c.feel('embarrassed', 0.9); run(1.5); shots.append(snap('embarrassed 0.9'))
c.calm(); run(2.0); c.feel('happy', 0.9); run(1.2); shots.append(snap('happy 0.9'))
c.calm(); c.feel('frustrated', 0.9); run(1.5); shots.append(snap('frustrated 0.9'))
c.calm(); run(2.0); c.react('pat'); run(1.2); shots.append(snap('pat held'))
c.react_end('pat'); run(2.5); c.react('poke', (0.0, 800.0), 1); run(0.25); shots.append(snap('poke 0.25s'))
c.feel('sad', 0.9); run(1.8); shots.append(snap('sad 0.9'))
cols = 4; rows = (len(shots) + cols - 1) // cols
sheet = Image.new('RGB', (410 * cols, 290 * rows), (255, 255, 255))
for k, im in enumerate(shots): sheet.paste(im, ((k % cols) * 410, (k // cols) * 290))
sheet.save(out); print('saved', out, '| ms/frame update: ', end='')
t = time.perf_counter(); run(1.0); print('%.2f' % ((time.perf_counter() - t) * 1000 / 60))
win.close()
