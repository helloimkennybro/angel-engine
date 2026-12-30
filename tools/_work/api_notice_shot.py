"""Real window: Settings > Model with a cloud provider selected vs a local server; screenshots + the exact notice text. Isolated data. Run via run1.sh."""
import os, sys, tempfile
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
os.environ['ANGEL_DATA_DIR'] = tempfile.mkdtemp(prefix='angel_api_notice_')
sys.path.insert(0, GAME); os.chdir(GAME)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import ui as _u
_u.AssistantUI._save = lambda self, *a, **k: None
from engine.app.main import Viewer
import arcade
win = Viewer(visible=True); win.switch_to()
for _ in range(3000):
    if not win.model.ctrl.intro: break
    win.on_update(1 / 30)
ui = win.ui
def frames(n=20):
    for _ in range(n): win.on_update(1 / 30); win.on_draw()
def shot(tag):
    frames(8); arcade.get_image().convert('RGB').save(os.path.join(GAME, 'images', '73_api_%s.png' % tag)); print('saved', tag, flush=True)
ui.drawer_open, ui.modal_open, ui.section = False, True, 'Model'
win.llm.update_config(provider='api', api_provider='openai', api_base='https://api.openai.com/v1')
frames(30); shot('cloud')
win.llm.update_config(provider='api', api_provider='lmstudio', api_base='http://localhost:1234/v1')
frames(30); shot('local_server')
