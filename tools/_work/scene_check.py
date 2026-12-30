"""Scene settings check: a user's own picture replaces the room, and a user's song replaces the music. Offscreen of
the real app (no voice), images/<prefix>_bg.png. Run via run1.sh only."""
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
PREFIX = sys.argv[1] if len(sys.argv) > 1 else '63a_scene'
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from PIL import Image
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine import pack
from engine.app.main import Viewer

win = Viewer(visible=True)
ui = win.ui
ui._save = lambda _n, _d: None
win.model.state.set(0, pack.current().get('animations')['idle'], loop=True, mix=0)
win.model.ctrl.end_intro()
ok = []


def check(name, cond):
    ok.append(bool(cond))
    print(('PASS ' if cond else 'FAIL ') + name, flush=True)


def settle(n=30):
    win.switch_to()
    for _ in range(n):
        win.on_update(1 / 60)
    for _ in range(3):
        win.on_draw()


settle(40)
pic = os.path.join(GAME, 'images', '53a_ref_apple_hero.jpg')
ui.set('bg_image', pic)
check('the picture is loaded', win.bg_tex is not None and win.model.custom_bg)
settle(30)
w, h = win.get_framebuffer_size()
Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4)).transpose(Image.Transpose.FLIP_TOP_BOTTOM) \
    .convert('RGB').save(os.path.join(GAME, 'images', f'{PREFIX}_bg.png'))
ui.set('background', False)
check('Show background off hides picture and room', win.model.show_bg is False)
ui.set('background', True)
ui.set('bg_image', '')
check('Use room restores her room', win.bg_tex is None and not win.model.custom_bg)
song = os.path.join(GAME, 'characters', 'yuuka', 'music')
songs = [os.path.join(song, f) for f in os.listdir(song)] if os.path.isdir(song) else []
if songs and win.audio:
    ui.set('music_file', songs[0])
    check('a chosen song loads', win.audio.music.source is not None)
    ui.set('music_file', '')
    check('Use default reloads her track', win.audio.music.source is not None)
else:
    print('SKIP music (no audio file found in characters/yuuka/music)')
ui.set('bg_image', '/nonexistent/file.png')
check('a missing file is ignored without crashing', win.bg_tex is None)
print('RESULT', sum(ok), '/', len(ok), flush=True)
os._exit(0)
