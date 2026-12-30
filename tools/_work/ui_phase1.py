"""Phase 1 UI shots (real window, no voice, no brain): main with chat off, settings Scene / Character / Manual /
Appearance, and the glass speech card. images/<prefix>_<name>.png. Run via run1.sh only."""
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
PREFIX = sys.argv[1] if len(sys.argv) > 1 else '62a_p1'
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from PIL import Image
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine import pack
from engine.app.main import Viewer

win = Viewer(visible=True)
win.FPS = 30
ui = win.ui
ui._save = lambda _n, _d: None
win.model.state.set(0, pack.current().get('animations')['idle'], loop=True, mix=0)
win.model.ctrl.end_intro()


def settle(n=40):
    win.switch_to()
    for _ in range(n):
        win.on_update(1 / 60)
    for _ in range(3):
        win.on_draw()


def shot(name):
    settle(6)
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(os.path.join(GAME, 'images', f'{PREFIX}_{name}.png'))
    print('saved', name)


settle(60)
shot('main_chat_off')
ui.modal_open = True
for sec in ('Scene', 'Character', 'Manual', 'Appearance'):
    ui.section = sec
    settle(70)                                         # the section cross-fades in
    shot('settings_' + sec)
ui.modal_open = False
settle(60)
import time
ui.card_text = '先生、お疲れさまです。少し休憩しませんか?'
ui.card_english = 'Good work today, Sensei. Shall we take a short break?'
ui.card_until = time.perf_counter() + 60
settle(80)
shot('card')
os._exit(0)
