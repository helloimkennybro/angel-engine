"""Library in the real window, isolated folders: a character whose files come out of a shop's archive (BOOTH ...) opens the manual panel on Download
(link + file picker + rescan), a wrong file is refused with a message, the right zip unpacks and closes the panel. Also: the catalog poller
finds a new package and the UI says so. Run via run1.sh only."""
import hashlib, http.server, json, os, shutil, sys, tempfile, threading, time, zipfile
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
sys.path.insert(0, os.path.join(GAME, 'tools', '_work'))
import iso_env; data, chars = iso_env.isolate('yuuka', characters=True)
os.environ['ANGEL_PKG_ALLOW_LOCAL'] = '1'
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
CID = 'zz_manual'
PAYLOAD = b'rig-bytes-' * 50
W = tempfile.mkdtemp(prefix='angel_manual_test_')
good = os.path.join(W, 'good.zip'); bad = os.path.join(W, 'bad.zip')
with zipfile.ZipFile(good, 'w') as z: z.writestr('pack/model.moc3', PAYLOAD)
with zipfile.ZipFile(bad, 'w') as z: z.writestr('pack/other.moc3', b'nope')
manifest = {'license': 'Test.', 'note': 'test', 'groups': {'rig': 'The rig'},
            'manual': {'name': 'TestShop (free, own account)', 'page': 'https://example.com/item/1', 'archive': 'testpack.zip', 'note': 'Credit: tester'},
            'files': [{'path': 'rig/model.moc3', 'from': 'pack/model.moc3', 'sha256': hashlib.sha256(PAYLOAD).hexdigest(), 'size': len(PAYLOAD), 'group': 'rig'}]}
os.makedirs(os.path.join(chars, CID))
json.dump({'id': CID, 'extends': 'yuuka', 'variant': 'Manual test', 'full_name': 'Manual Test', 'assets': manifest},
          open(os.path.join(chars, CID, 'character.json'), 'w'))
# a catalog served locally, to see the poller notice a package that appears later
packages = [{'id': 'zz_first', 'name': 'First'}]
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        body = json.dumps({'packages': packages}).encode()
        self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
import pyglet, arcade
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
from engine import paths
win = Viewer(visible=True); win.FPS = 30
ui = win.ui; ui._save = lambda _n, _d: None
ui.pkgs.set_catalog_url('http://127.0.0.1:%d/catalog.json' % srv.server_address[1])
ui.pkgs.POLL_S = 1.0
res = []
def ok(name, cond, extra=''): res.append(bool(cond)); print(('PASS ' if cond else 'FAIL ') + name, extra, flush=True)
st = {'i': 0}
def shot(name): arcade.get_image().convert('RGB').save('images/' + name + '.png')
toasts = []
orig_toast = ui.toast; ui.toast = lambda *a, **k: (toasts.append(a[0]), orig_toast(*a, **k))[1]
def step(_dt):
    i = st['i']; st['i'] += 1
    if i == 0:
        ui.modal_open, ui.section = True, 'Library'
    elif i == 8:
        ui.lib_search.set('manual'); ui._lib_click('assets:' + CID)
    elif i == 14:
        ok('Download on an archive-based character opens the manual panel', ui.lib_manual == CID, ui.lib_manual)
        shot('290_manual_panel')
        ui._lib_click('manual:rescan')
    elif i == 16:
        ok('"Look in Downloads" with nothing there says so', 'testpack.zip' in ui.lib_manual_msg, ui.lib_manual_msg)
        ui._manual_picked(bad)
    elif i == 18:
        ok('a wrong zip is refused, the panel stays', ui.lib_manual == CID and ui.lib_manual_msg, ui.lib_manual_msg)
        shot('291_manual_panel_wrong_file')
        ui._manual_picked(good)
    elif i == 22:
        ok('the right zip unpacks the file, checked by its hash', open(os.path.join(chars, CID, 'rig', 'model.moc3'), 'rb').read() == PAYLOAD)
        ok('and the panel closes', ui.lib_manual is None)
        packages.append({'id': 'zz_second', 'name': 'Second One'})     # appears in the repo while the app runs
    elif i == 50:
        ok('the poller noticed the new package and the UI told the user', any('Second One' in t for t in toasts), toasts[-2:])
        ui.lib_search.set(''); ui.lib_filter = 'all'; ui.lib_cache = (None, [])
        ok('the Library lists it', any(e['id'] == 'zz_second' for e in ui._lib_items()))
        ok('and the first one (there from the start) was not announced', not any('First' in t for t in toasts))
        print('%d/%d passed' % (sum(res), len(res)), flush=True)
        shutil.rmtree(W, ignore_errors=True)
        pyglet.app.exit()
pyglet.clock.schedule_interval(step, 0.1)
pyglet.clock.schedule_once(lambda _d: (print('timeout'), pyglet.app.exit()), 60)
pyglet.app.run()
sys.exit(0 if all(res) and len(res) == 8 else 1)
