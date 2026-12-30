import os, sys
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME); os.chdir(GAME)
os.environ['CHARACTER'] = 'yuuka'
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from PIL import Image, ImageOps
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(visible=True); win.switch_to(); ui = win.ui; ui._save = lambda *a, **k: None
for _ in range(3000):
    if not win.model.ctrl.intro: break
    win.on_update(1 / 30)
ui.modal_open = True; ui.section = 'Advanced'
for _ in range(80):
    win.on_update(1 / 30); win.on_draw()
fw, fh = win.get_framebuffer_size()
ImageOps.flip(Image.frombytes('RGBA', (fw, fh), win.ctx.screen.read(components=4))).convert('RGB').save(os.path.join(GAME, 'images', '71a_advanced.png'))
print('saved', flush=True); os._exit(0)
