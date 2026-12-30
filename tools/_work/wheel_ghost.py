"""Real window: does the accent colour wheel stay visible after leaving the Appearance tab / closing Settings?  Draws frame by frame and counts
the wheel's saturated pixels in its rectangle.  usage: wheel_ghost.py out.png"""
import os, sys
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
sys.path.insert(0, os.path.join(G, 'tools', '_work'))
import iso_env; iso_env.isolate()
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import arcade, numpy as np
from PIL import Image
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(); ui = win.ui
ui._save = lambda *_: None
if win.ctrl.intro: win.skip_intro()

def frame(n=1):
    for _ in range(n):
        win.on_update(1 / 60)
    win.on_draw()
    return arcade.get_image().convert('RGB')

def wheel_pixels(im):
    wx, wy, R = ui.sliders.get('accent:wheel', (0, 0, 0))
    if not R: return None
    s = im.size[0] / win.width
    box = (int((wx - R) * s), int(im.size[1] - (wy + R) * s), int((wx + R) * s), int(im.size[1] - (wy - R) * s))
    a = np.asarray(im.crop(box)).astype(int)
    return int(((a.max(2) - a.min(2)) > 60).sum())     # strongly coloured pixels: only the wheel is that colourful there

ui.modal_open = True; ui.section = 'Appearance'
frame(40)
base = wheel_pixels(frame())
print('wheel visible, coloured px:', base)
rect = ui.sliders['accent:wheel']
ui.section = 'General'
seq = []
for i in range(12):
    seq.append((i, wheel_pixels_after := None))
rows = []
for i in range(10):
    im = frame()
    wx, wy, R = rect
    s = im.size[0] / win.width
    box = (int((wx - R) * s), int(im.size[1] - (wy + R) * s), int((wx + R) * s), int(im.size[1] - (wy - R) * s))
    a = np.asarray(im.crop(box)).astype(int)
    rows.append(int(((a.max(2) - a.min(2)) > 60).sum()))
    if i == 0: im.save(sys.argv[0] and os.path.join(G, 'images', '250_wheel_ghost_tabswitch.png'))
print('after switching to General, coloured px per frame:', rows)
ui.section = 'Appearance'; frame(30)
rect = ui.sliders['accent:wheel']
ui.modal_open = False
def count(im):
    wx, wy, R = rect
    s = im.size[0] / win.width
    box = (int((wx - R) * s), int(im.size[1] - (wy + R) * s), int((wx + R) * s), int(im.size[1] - (wy - R) * s))
    a = np.asarray(im.crop(box)).astype(int)
    return int(((a.max(2) - a.min(2)) > 60).sum()), box
for n in (6, 12, 30, 60, 120):
    frame(n if n == 6 else n // 2)
    im = frame()
    c, box = count(im)
    print('frame ~%d after close: coloured px %d  modal_p %.3f' % (n, c, ui.modal_p))
    if n in (12, 120): im.crop(box).save(os.path.join(G, 'images', '250_wheel_after_close_%d.png' % n))
print('modal_open', ui.modal_open, 'modal_p', ui.modal_p, 'section', ui.section)
