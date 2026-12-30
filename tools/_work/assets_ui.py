"""Library + asset downloader in the real window: a json-only character shows "Download", cannot be used or picked until its files
are here, downloads them from a (local test) server on the button, then behaves like any character. Run via run1.sh only."""
import hashlib, http.server, json, os, shutil, sys, threading, time, zipfile
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
sys.path.insert(0, os.path.join(GAME, 'tools', '_work'))
import iso_env; iso_env.isolate(characters=False)   # a throw-away data folder with her pinned: the test must not depend on the user's chosen character
os.environ['ANGEL_PKG_ALLOW_LOCAL'] = '1'
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import pyglet, arcade
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
from engine import pack, paths
from PIL import Image

PNG = open('characters/yuuka_pajama/thumb.png', 'rb').read()
TXT = b'{"lines": []}'


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        body = PNG if self.path.endswith('.png') else TXT
        time.sleep(1.6)                                           # slow enough for the progress bar to be seen
        self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)


srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
U = 'http://127.0.0.1:%d' % srv.server_address[1]
CID = 'zz_assets'
W = os.environ.get('WORK') or os.path.join(__import__('tempfile').gettempdir(), 'angel_assets_ui'); os.makedirs(W, exist_ok=True)
manifest = {'license': 'Test art belongs to the test.', 'files': [
    {'path': 'thumb.png', 'url': U + '/thumb.png', 'sha256': hashlib.sha256(PNG).hexdigest(), 'size': len(PNG), 'group': 'art'},
    {'path': 'extra/data.json', 'url': U + '/data.json', 'sha256': hashlib.sha256(TXT).hexdigest(), 'size': len(TXT), 'group': 'art'}]}
cj = json.dumps({'id': CID, 'extends': 'yuuka', 'variant': 'Assets test', 'full_name': 'Assets Test', 'thumbnail': 'thumb.png', 'assets': manifest})
with zipfile.ZipFile(W + '/assets.zip', 'w') as z:
    z.writestr('character.json', cj)

win = Viewer(visible=True); win.FPS = 30
ui = win.ui; ui._save = lambda _n, _d: None
res = []
def ok(name, cond, extra=''): res.append(bool(cond)); print(('PASS ' if cond else 'FAIL ') + name, extra, flush=True)
st = {'i': 0}
def card():
    return next((e for e in ui._lib_items() if e['id'] == CID), None)
def shot(name):
    arcade.get_image().convert('RGB').save('images/' + name + '.png')

def step(_dt):
    i = st['i']; st['i'] += 1
    if i == 0:
        ui.modal_open, ui.section = True, 'Library'
    elif i == 6:
        ui._lib_add_done(W + '/assets.zip')
    elif i == 10:
        e = card()
        ok('a json-only package installs', e is not None and e['installed'])
        ok('its card knows it still needs 2 files', e and e['assets'] and e['assets']['missing'] == 2 and e['assets']['bytes'] == len(PNG) + len(TXT), str(e and e['assets']))
        ok('the outfit picker does not offer her yet', CID not in [c for c, _, _ in ui.outfits()])
        ui._lib_click('use:' + CID)
    elif i == 12:
        ok('Use is refused until the files are here', pack.current().id != CID)
        ui.lib_search.set('assets')
    elif i == 16:
        shot('170_lib_needs_files')
        ui._lib_click('assets:' + CID)
    elif i == 22:
        j = ui.pkgs.job(CID) or {}
        ok('Download starts a job with progress', j.get('state') == 'downloading', str(j))
        shot('171_lib_downloading')
    elif i == 60:
        j = ui.pkgs.job(CID) or {}
        e = card()
        ok('the job finished', j.get('state') == 'done', str(j))
        ok('both files are there and correct', open(paths.CHARACTERS + '/' + CID + '/thumb.png', 'rb').read() == PNG
           and open(paths.CHARACTERS + '/' + CID + '/extra/data.json', 'rb').read() == TXT)
        ok('the card no longer asks for files', e and not e['assets'], str(e and e['assets']))
        ui._outfits_list = None
        ok('and the outfit picker offers her now', CID in [c for c, _, _ in ui.outfits()])
        shot('172_lib_files_ready')
        ui._lib_click('use:' + CID)
    elif i == 90:
        ok('Use works now', pack.current().id == CID, pack.current().id)
        ui._lib_click('use:yuuka')
    elif i == 120:
        ok('switched back', pack.current().id == 'yuuka')
        ui._lib_click('remove:' + CID); ui._lib_click('remove:' + CID)
    elif i == 124:
        ok('removed (its downloaded files with it)', not os.path.exists(paths.CHARACTERS + '/' + CID))
        print('%d/%d passed' % (sum(res), len(res)), flush=True)
        shutil.rmtree(paths.CHARACTERS + '/' + CID, ignore_errors=True)
        pyglet.app.exit()
pyglet.clock.schedule_interval(step, 0.1)
pyglet.clock.schedule_once(lambda _d: (print('timeout'), shutil.rmtree(paths.CHARACTERS + '/' + CID, ignore_errors=True), pyglet.app.exit()), 60)
pyglet.app.run()
