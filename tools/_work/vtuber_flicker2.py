"""Real window, Camellia, MOVING: the cursor sweeps around her for 5 s (head, eyes, body, hair and blinks all move). A flicker is a pixel that jumps
and jumps back (A -> B -> A) within two frames, which real motion never does. Saves the hot-spot heat map and a crop of the worst frame triple.
Run via run1.sh:  python3 -I tools/_work/vtuber_flicker2.py out.png [seconds]"""
import json, math, os, sys, tempfile
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
tmp = tempfile.mkdtemp(prefix='angel_flk_'); os.environ['ANGEL_DATA_DIR'] = tmp
json.dump({'character': os.environ.get('CHAR', 'camellia'), 'skip_intro': True}, open(os.path.join(tmp, 'settings.json'), 'w'))
sys.argv = [sys.argv[0], '--no-voice', '--no-llm-autoload'] + sys.argv[1:]
out = next(a for a in sys.argv[3:] if a.endswith('.png')); secs = float(next((a for a in sys.argv[3:] if not a.endswith('.png')), 5))
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import main as M
import arcade, numpy as np
from PIL import Image
win = M.Viewer(visible=True)
win.ui._save = lambda _n, _d: None
if win.ctrl.intro: win.skip_intro()
for _ in range(90): win.on_update(1 / 60)
W, H = win.get_size()
frames = []
n = int(secs * 60)
for i in range(n):
    t = i / 60
    u = i / max(n - 1, 1)                                   # ONE way across (a back-and-forth sweep makes edges return over a pixel: not a flicker)
    win.on_mouse_motion(int(W * (0.15 + 0.7 * u)), int(H * (0.5 - 0.15 * u)), 0, 0)
    win.on_update(1 / 60); win._sync_viewport() if hasattr(win, '_sync_viewport') else None; win.on_draw()
    frames.append(np.asarray(arcade.get_image().convert('L'), dtype=np.int16))
f = np.stack(frames)
a, b, c = f[:-2], f[1:-1], f[2:]
pop = (np.abs(b - a) > 36) & (np.abs(c - b) > 36) & (np.abs(c - a) < 14)          # up and back down
count = pop.sum(0)
print('frames', len(f), '| pixels that popped and popped back at least once:', int((count >= 1).sum()), '| at least 3 times:', int((count >= 3).sum()))
per_frame = pop.reshape(len(pop), -1).sum(1)
print('worst frames (index: pixels):', sorted(enumerate(per_frame.tolist()), key=lambda kv: -kv[1])[:6])
Image.fromarray(np.clip(count * 60, 0, 255).astype(np.uint8)).save(out)
ys, xs = np.nonzero(count >= 2)
cells = {}
for x, y in zip(xs, ys): cells[(x // 100 * 100, y // 100 * 100)] = cells.get((x // 100 * 100, y // 100 * 100), 0) + 1
print('hot 100px cells (x0, y0 [from the top]): pixels', sorted(cells.items(), key=lambda kv: -kv[1])[:10])
if per_frame.max() > 0:
    k = int(per_frame.argmax()); Image.fromarray(np.hstack([f[k], f[k + 1], f[k + 2]]).astype(np.uint8)).save(out.replace('.png', '_worst.png'))
k = int(per_frame.argmax()); ys, xs = np.nonzero(pop[k])
if len(xs): print('worst frame %d: %d pixels in x %d..%d, y %d..%d (framebuffer pixels from the top)' % (k, len(xs), xs.min(), xs.max(), ys.min(), ys.max()))
if len(xs):
    crop = lambda im: Image.fromarray(im[560:1440, 900:1700].astype(np.uint8)).resize((400, 440))
    sheet = Image.new('L', (400 * 4, 440)); [sheet.paste(crop(f[k + d]), (400 * d, 0)) for d in range(4)]; sheet.save(out.replace('.png', '_seq.png'))
print('saved', out)
win.close()
