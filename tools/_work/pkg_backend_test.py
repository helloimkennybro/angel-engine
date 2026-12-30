import os, sys, json, zipfile, hashlib, time, shutil, threading, stat
os.environ['ANGEL_PKG_ALLOW_LOCAL'] = '1'
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
from engine import pkgmgr as P, paths
W = os.environ.get('WORK', '/tmp/pkg_test'); os.makedirs(W, exist_ok=True)
res = []
def ok(name, cond, extra=''): res.append(cond); print(('PASS ' if cond else 'FAIL ') + name, extra)

def mkzip(path, files, extra=None):
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, data in files.items(): z.writestr(n, data)
        for fn in (extra or []): fn(z)
cj = json.dumps({'id': 'zz_test_pkg', 'extends': 'yuuka', 'variant': 'Test', 'full_name': 'Test Pkg', 'thumbnail': 'thumb.png', 'lines': 'lines.json'})
import io
from PIL import Image
_b = io.BytesIO(); Image.new('RGB', (96, 96), (200, 120, 160)).save(_b, 'PNG'); png = _b.getvalue()      # (a made-up thumbnail: no character art is in the repository)
good = {'zz_test_pkg/character.json': cj, 'zz_test_pkg/thumb.png': png, 'zz_test_pkg/lines.json': '{}', 'zz_test_pkg/LICENSE': 'x'}
mkzip(W + '/good.zip', good)
sha = hashlib.sha256(open(W + '/good.zip', 'rb').read()).hexdigest()
pm = P.PackageManager()

# 1 sideload good
cid = pm.install_zip(W + '/good.zip'); ok('sideload installs', cid == 'zz_test_pkg' and pm.is_installed(cid))
ok('receipt written', os.path.exists('characters/zz_test_pkg/package.json'))
e = next(x for x in pm.entries() if x['id'] == 'zz_test_pkg'); ok('shows in entries with its thumbnail', e['installed'] and e['thumb'] and e['local'])
# 2 remove rules
ok('cannot remove bundled', not pm.can_remove('yuuka', 'zz_test_pkg')[0])
ok('cannot remove the one in use', not pm.can_remove('zz_test_pkg', 'zz_test_pkg')[0])
ok('cannot remove a parent of an outfit', pm.can_remove('yuuka', 'x')[1].startswith('ships'))
pm.uninstall('zz_test_pkg', 'yuuka'); ok('uninstall deletes the folder', not os.path.exists('characters/zz_test_pkg'))
# 3 hostile zips
def bad(name, files, extra=None, want=''):
    p = W + '/' + name + '.zip'; mkzip(p, files, extra)
    try: pm.install_zip(p); ok('rejects ' + name, False)
    except P.PackageError as ex: ok('rejects ' + name, want in str(ex), '(%s)' % str(ex)[:70])
bad('traversal', {'character.json': cj, '../evil.json': '{}'}, want='unsafe')
bad('abspath', {'character.json': cj, '/etc/x.json': '{}'}, want='unsafe')
bad('python', {'character.json': cj, 'run.py': 'print(1)'}, want='not allowed')
bad('dylib', {'character.json': cj, 'lib/x.dylib': 'x'}, want='not allowed')
def link(z):
    zi = zipfile.ZipInfo('thumb.png'); zi.external_attr = (stat.S_IFLNK | 0o777) << 16; z.writestr(zi, '/etc/passwd')
bad('symlink', {'character.json': cj}, [link], want='link')
bad('nocharacter', {'a.json': '{}'}, want='character.json')
bad('missingfile', {'character.json': cj}, want='not in the package')
bad('absreference', {'character.json': json.dumps({'id': 'zz_test_pkg', 'thumbnail': '/etc/hosts'})}, want='unsafe')
bad('needsparent', {'character.json': json.dumps({'id': 'zz_test_pkg', 'extends': 'nobody'})}, want='needs the character')
ok('nothing left behind after the failures', not pm.is_installed('zz_test_pkg') and not os.path.exists(os.path.join(P.STAGE, '_side')))
# 4 catalog install: zip with sha, progress, then bad sha, then resume
pm._bundled.append({'id': 'zz_cat', 'name': 'Cat', 'download': {'zip': {'url': 'file://' + W + '/good_cat.zip', 'sha256': '', 'size': 0}}})
cj2 = json.dumps({'id': 'zz_cat', 'extends': 'yuuka', 'variant': 'Cat', 'thumbnail': 'thumb.png'})
mkzip(W + '/good_cat.zip', {'character.json': cj2, 'thumb.png': png})
data = open(W + '/good_cat.zip', 'rb').read(); shas = hashlib.sha256(data).hexdigest()
ent = pm._bundled[-1]; ent['download']['zip'].update(sha256='0' * 64, size=len(data))
pm.install('zz_cat')
for _ in range(100):
    if pm.job('zz_cat')['state'] in ('error', 'done'): break
    time.sleep(0.05)
j = pm.job('zz_cat'); ok('bad checksum is refused', j['state'] == 'error' and 'checksum' in j['message'], j['message'][:50])
ok('and nothing installed', not pm.is_installed('zz_cat'))
ent['download']['zip'].update(sha256=shas)
pm.install('zz_cat')
for _ in range(100):
    if pm.job('zz_cat')['state'] in ('error', 'done'): break
    time.sleep(0.05)
ok('good checksum installs', pm.job('zz_cat')['state'] == 'done' and pm.is_installed('zz_cat'), pm.job('zz_cat')['message'])
ok('staging cleaned', not os.path.exists(os.path.join(P.STAGE, 'zz_cat')))
pm.uninstall('zz_cat', 'yuuka')
# 5 resume: pre-seed half a download, expect the final file to be right (file:// ignores Range, so it restarts: still must be correct)
os.makedirs(P.DL, exist_ok=True); open(os.path.join(P.DL, 'zz_cat.zip.part'), 'wb').write(data[:len(data) // 2])
pm.install('zz_cat')
for _ in range(100):
    if pm.job('zz_cat')['state'] in ('error', 'done'): break
    time.sleep(0.05)
ok('stale partial file does not corrupt the install', pm.job('zz_cat')['state'] == 'done', pm.job('zz_cat')['message'])
pm.uninstall('zz_cat', 'yuuka')
# 6 http range resume against a real local server
import http.server, socketserver, functools
class H(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_head(self):
        rng = self.headers.get('Range'); path = self.translate_path(self.path); f = open(path, 'rb'); size = os.path.getsize(path)
        if rng and rng.startswith('bytes='):
            s = int(rng[6:].split('-')[0]); self.send_response(206); self.send_header('Content-Range', 'bytes %d-%d/%d' % (s, size - 1, size)); f.seek(s); n = size - s
        else: self.send_response(200); n = size
        self.send_header('Content-Length', str(n)); self.send_header('Content-Type', 'application/zip'); self.end_headers(); return f
srv = socketserver.TCPServer(('127.0.0.1', 0), functools.partial(H, directory=W)); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
ent['download']['zip'].update(url='http://127.0.0.1:%d/good_cat.zip' % port, sha256=shas, size=len(data))
open(os.path.join(P.DL, 'zz_cat.zip.part'), 'wb').write(data[:len(data) // 2])
seen = []; orig = P.fetch
def spy(url, dest, sha=None, size=None, cancel=None, progress=None, timeout=25):
    seen.append(os.path.getsize(dest + '.part') if os.path.exists(dest + '.part') else 0); return orig(url, dest, sha, size, cancel, progress, timeout)
P.fetch = spy; pm.install('zz_cat')
for _ in range(100):
    if pm.job('zz_cat')['state'] in ('error', 'done'): break
    time.sleep(0.05)
ok('http resume picks up from the partial file', pm.job('zz_cat')['state'] == 'done' and seen and seen[0] == len(data) // 2, str(seen))
pm.uninstall('zz_cat', 'yuuka'); P.fetch = orig
# 7 https-only rule + export round trip
os.environ.pop('ANGEL_PKG_ALLOW_LOCAL')
for bad_url in ('http://127.0.0.1:1/x', 'file:///etc/passwd', 'ftp://a/b'):
    try: P._check_url(bad_url); ok('refuses ' + bad_url, False)
    except P.PackageError: ok('refuses ' + bad_url, True)
try: P._check_url('http://example.com/x'); ok('plain http to the internet is refused', False)
except P.PackageError: ok('plain http to the internet is refused', True)
info = pm.export('yuuka_pajama', W + '/pj_export.zip'); ok('export gives sha and size', len(info['sha256']) == 64 and info['size'] > 1000)
names = zipfile.ZipFile(W + '/pj_export.zip').namelist(); ok('export has no receipts or code', 'character.json' in names and not any(n.endswith('.py') for n in names))
srv.shutdown()
print('%d/%d passed' % (sum(res), len(res)))
shutil.rmtree(P.STAGE, ignore_errors=True)
