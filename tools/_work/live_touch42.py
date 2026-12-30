"""Real window, no voice, muted: does touch work after the opening? Head hold + stroke, chest pokes, chest spam."""
import os, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME); os.chdir(GAME)
os.environ['CHARACTER'] = sys.argv[1] if len(sys.argv) > 1 else 'yuuka'
import numpy as np, arcade, pyglet
from PIL import Image, ImageDraw, ImageOps
from engine.app import audio as AU
AU.Audio.VOICE_VOLUME = 0.0
sys.argv[1:] = ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
win = M.Viewer()
c, m, T = win.ctrl, win.model, win.touch
if win.ui:
    win.ui._save = lambda *a, **k: None
log, t0 = [], time.perf_counter()
def wrap(obj, name):
    f = getattr(obj, name)
    def w(*a, **k):
        log.append((round(time.perf_counter() - t0, 2), name, a[:1])); return f(*a, **k)
    setattr(obj, name, w)
for n in ('react', 'pat_hand', 'pat_stroke', 'pat_release'):
    if hasattr(c, n): wrap(c, n)
for n in ('press', 'release'):
    wrap(T, n)
st = {'intro_end': None, 'head': None, 'chest': None, 'start': None, 'down': False, 'capture': False}
L = arcade.MOUSE_BUTTON_LEFT
def find(region):
    w, h = win.get_size()
    pts = [(x, y) for x in range(0, w, 10) for y in range(0, h, 10) if m.touch_region(*win.to_skeleton(x, y)) == region]
    if not pts:
        return None
    if region != 'chest':
        return tuple(np.mean(pts, 0).astype(int))

    jiggle = m.jiggle
    def margin(point):
        x, y = jiggle.bone.world_to_local(*win.to_skeleton(*point))
        return max(1.0 - min(np.hypot(x - c[0], y - c[1]) / (jiggle.RADIUS * jiggle.HIT),
                             np.hypot(x - r[0], y - r[1]) / (jiggle.ROOT_RADIUS * jiggle.HIT))
                   for c, r in zip(jiggle.CENTERS, jiggle.ROOTS))
    return max(pts, key=margin)

def save_touch_regions():
    fw, fh = win.get_framebuffer_size()
    image = ImageOps.flip(Image.frombytes('RGBA', (fw, fh), win.ctx.screen.read(components=4)))
    draw = ImageDraw.Draw(image)
    sx, sy, ox, oy = win.frame_view()
    def pixel(x, y):
        wx, wy = x * sx + ox, y * sy + oy
        return ((wx + 1) * fw / 2, fh - (wy + 1) * fh / 2)
    def outline(bone, center, radius, color):
        points = [pixel(*bone.local_to_world(center[0] + radius * np.cos(a),
                                             center[1] + radius * np.sin(a)))
                  for a in np.linspace(0, 2 * np.pi, 65)]
        draw.line(points, fill=color, width=max(2, fw // win.get_size()[0]))

    for i, (center, root) in enumerate(zip(m.jiggle.CENTERS, m.jiggle.ROOTS)):
        color = (255, 40, 40, 255) if i == 0 else (40, 100, 255, 255)
        outline(m.jiggle.bone, center, m.jiggle.RADIUS * m.jiggle.HIT, color)
        outline(m.jiggle.bone, root, m.jiggle.ROOT_RADIUS * m.jiggle.HIT, color)
    head = [pixel(*m.head.local_to_world(*p)) for p in m.pat_area]
    draw.line(head + [head[0]], fill=(255, 220, 0, 255), width=max(2, fw // win.get_size()[0]))
    path = os.path.join(GAME, 'images', '32a_touch_regions_42.png')
    image.save(path)
    print('touch-region overlay:', path, flush=True)
def press(x, y):
    if not st['down']: st['down'] = True; win.on_mouse_press(x, y, L, 0)
def release(x, y):
    if st['down']: st['down'] = False; win.on_mouse_release(x, y, L, 0)
orig = win.on_update
def upd(dt):
    orig(dt)
    now = time.perf_counter() - t0
    if st['intro_end'] is None:
        if not c.intro:
            st['intro_end'] = now; st['head'] = find('head'); st['chest'] = find('chest'); st['start'] = now + 1.0
            st['capture'] = True
            print('intro ended at %.1f s | head at %s | chest at %s' % (now, st['head'], st['chest']), flush=True)
            for k in ('head', 'chest'):
                if st[k]:
                    target = win.ui.target(*st[k]) if win.ui else (None, None)
                    if target[0] is not None:
                        raise AssertionError(f'{k} touch point is covered by UI target {target[0]!r}')
                    print(' ', k, 'region there:', m.touch_region(*win.to_skeleton(*st[k])),
                          '| UI target:', target[0], flush=True)
        elif now > 30:
            print('INTRO NEVER ENDED (30 s)'); pyglet.app.exit()
        return
    el = now - st['start']
    if el < 0: return
    hx, hy = st['head'] or (0, 0); cx, cy = st['chest'] or (0, 0)
    if el < 3 and st['head']:                       # hold on her head, stroking
        press(hx, hy); win.on_mouse_drag(hx + int(30 * np.sin(el * 6)), hy, 0, 0, L, 0)
    elif el < 4: release(hx, hy)
    elif el < 7 and st['chest']:                    # pokes 1/s
        (press(cx, cy) if (el % 1.0) < 0.12 else release(cx, cy))
    elif el < 8: release(cx, cy)
    elif el < 10 and st['chest']:                   # spam 7/s
        (press(cx, cy) if ((el * 7) % 1.0) < 0.4 else release(cx, cy))
    elif el < 13: release(cx, cy)
    else:
        pyglet.app.exit()
win.on_update = upd
orig_draw = win.on_draw
def draw():
    orig_draw()
    if st['capture']:
        st['capture'] = False
        save_touch_regions()
win.on_draw = draw
arcade.run()
print('events:', len(log)); [print(' ', e) for e in log[:40]]
print('spamming seen:', any(name == 'react' and args and args[0] == 'spam' for _, name, args in log))
