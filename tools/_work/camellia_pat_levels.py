"""Real window, Camellia (isolated data): the face while she is patted at level 0 / 1 / 2 (heat), and a spam, to see whether the escalation shows.
Usage: camellia_pat_levels.py out.png"""
import json, os, sys, tempfile
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
tmp = tempfile.mkdtemp(prefix='pat_levels_'); os.makedirs(os.path.join(tmp, 'data'))
json.dump({'character': 'camellia'}, open(os.path.join(tmp, 'data', 'settings.json'), 'w'))
os.environ.update(ANGEL_DATA_DIR=os.path.join(tmp, 'data'), CHARACTER='camellia'); sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None
import arcade
from PIL import Image, ImageDraw
out = sys.argv[1]
win = M.Viewer(visible=True)
if win.ui is not None: win.ui._save = lambda _n, _d: None
m, c = win.model, win.ctrl
def run(sec):
    for _ in range(int(sec * 60)): win.on_update(1 / 60)
def snap(label):
    win._sync_viewport(); win.on_draw()
    im = arcade.get_image().convert('RGB'); w, h = im.size; im = im.crop((int(w * .3), int(h * .02), int(w * .7), int(h * .62))).resize((360, 420))
    ImageDraw.Draw(im).text((6, 5), label, fill=(200, 0, 0)); return im
shots = []; run(1.5); shots.append(snap('idle'))
for lvl in (0, 1, 2):
    c.react('pat'); c.pat_mood(lvl); run(1.6); shots.append(snap('patting level %d' % lvl))
    print('level', lvl, 'emotions', {k[0]: round(v[3], 2) for k, v in c.emotions.items() if v[3] > 0.02})
    c.react_end('pat'); run(2.5)
c.react('spam', level=2); run(1.2); print('spam', c.spamming, round(m._spam_w, 2), {k: round(v, 2) for k, v in m.expressions.weight.items() if v > 0.01}); shots.append(snap('spam')); c.react_end('spam')
sh = Image.new('RGB', (360 * 5, 420), (255, 255, 255))
for k, im in enumerate(shots): sh.paste(im, (k * 360, 0))
sh.save(out); print('saved', out); win.close()
