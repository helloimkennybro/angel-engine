"""Save one full frame of her at the current ANGEL_MSAA, to images/70_msaa_<n>.png (run via run1.sh)."""
import os, sys
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME); os.chdir(GAME)
os.environ['CHARACTER'] = 'yuuka'
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from PIL import Image, ImageOps
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(visible=True); win.switch_to()
for _ in range(3000):
    if not win.model.ctrl.intro: break
    win.on_update(1 / 30)
for _ in range(90):
    win.on_update(1 / 30); win.on_draw()
fw, fh = win.get_framebuffer_size()
img = ImageOps.flip(Image.frombytes('RGBA', (fw, fh), win.ctx.screen.read(components=4))).convert('RGB')
img.save(os.path.join(GAME, 'images', '70_msaa_%s.png' % os.environ.get('ANGEL_MSAA', '4')))
print('saved', img.size, flush=True)
os._exit(0)
