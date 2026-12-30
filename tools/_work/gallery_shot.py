"""Real-window screenshots of Settings > Library and Settings > Model (cards), with made-up catalog entries so every card state shows
(installed, in use, available, downloading, error, no picture). Run via run1.sh only.

    run1.sh python3 tools/_work/gallery_shot.py <prefix>   ->  images/<prefix>_library|library_filtered|model.png
"""
import os
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
PREFIX = sys.argv[1] if len(sys.argv) > 1 else '140_gallery'
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from PIL import Image
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer

win = Viewer(visible=True)
win.FPS = 30
win.ui._save = lambda _n, _d: None
ui = win.ui
pm = ui.pkgs
pm.refresh_catalog = lambda: None
pic = os.path.join(GAME, 'characters', 'yuuka_pajama', 'thumb.png')
dl = {'zip': {'url': 'https://example.invalid/x.zip', 'size': 40_000_000}}
pm._bundled += [
    {'id': 'mika_nagisa', 'name': 'Misono Mika', 'variant': 'Uniform', 'author': 'Community', 'summary': 'A made-up entry.', 'preview': pic, 'download': dl},
    {'id': 'sora_demo', 'name': 'Sora', 'variant': 'Casual', 'author': 'Someone', 'summary': 'No picture, so a generated cover.', 'download': dl},
    {'id': 'hina_demo', 'name': 'Sorasaki Hina', 'variant': 'Summer', 'author': 'Community', 'summary': 'Downloading.', 'download': {'zip': {'url': 'https://example.invalid/y.zip', 'size': 120_000_000}}},
    {'id': 'iori_demo', 'name': 'Shiromi Iori', 'variant': 'Normal', 'author': 'Community', 'summary': 'Failed.', 'download': dl},
]
pm.jobs['hina_demo'] = {'state': 'downloading', 'done': 52_000_000, 'total': 120_000_000, 'message': 'Downloading'}
pm.jobs['iori_demo'] = {'state': 'error', 'done': 0, 'total': 0, 'message': 'checksum does not match: the file is damaged'}
pm.version += 1


def shot(name):
    win.switch_to()
    win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(os.path.join(GAME, 'images', f'{PREFIX}_{name}.png'))
    print('saved', name, flush=True)


def go(section):
    ui.modal_open, ui.section = True, section


state = {'t': None}


def watch(_dt):
    if state['t'] is None and not win.ctrl.intro:
        state['t'] = time.monotonic()
        S = pyglet.clock.schedule_once
        S(lambda _d: go('Library'), 0.5)
        S(lambda _d: shot('library'), 2.0)
        S(lambda _d: setattr(ui, 'lib_scroll', 9999.0), 2.05)
        S(lambda _d: shot('library_scrolled'), 2.6)
        S(lambda _d: setattr(ui, 'lib_scroll', 0.0), 2.7)
        S(lambda _d: (setattr(ui, 'lib_filter', 'available')), 2.2)
        S(lambda _d: shot('library_available'), 3.4)
        S(lambda _d: (setattr(ui, 'lib_filter', 'all'), go('Model')), 3.6)
        S(lambda _d: shot('model'), 5.4)
        S(lambda _d: pyglet.app.exit(), 5.8)


pyglet.clock.schedule_interval(watch, 0.25)
pyglet.clock.schedule_once(lambda _d: (print("timeout"), pyglet.app.exit()), 120)
pyglet.app.run()
