"""Real window, isolated data: Settings > About and Settings > Advanced (Eco mode) with a pretend 'update available'. usage: about_shot.py <prefix>"""
import os, sys
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
sys.path.insert(0, os.path.join(G, 'tools', '_work'))
import iso_env; iso_env.isolate('yuuka', characters=False)
os.environ['ANGEL_ECO'] = ''
prefix = sys.argv[1] if len(sys.argv) > 1 else '300_about'
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import arcade
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import main as M
win = M.Viewer(); win.ui._save = lambda *_: None
if win.ctrl.intro: win.skip_intro()
ui = win.ui
def frames(n):
    for _ in range(n): win.on_update(1 / 60); win.on_draw()
frames(40)
ui.updater._update_first = 1e12           # (no network from this script)
u = ui.updater
u.state, u.message = 'available', 'Angel Engine 0.2.0 is out: 7 changed file(s), 0.4 MB to download.'
u.latest = {'version': '0.2.0', 'tag': 'v0.2.0', 'notes': 'Better head tracking, a new default brain, eco mode.', 'manifest': {}, 'page': 'https://example.invalid/'}
for sect, name in (('About', 'about'), ('Advanced', 'advanced')):
    ui.section = sect; ui.modal_open = True
    frames(70)
    arcade.get_image().save(os.path.join(G, 'images', '%s_%s.png' % (prefix, name)))
    print('saved', name, flush=True)
