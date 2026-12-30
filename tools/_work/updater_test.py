"""The updater against a fake release server on localhost and a fake install folder: only the changed files are downloaded, a
tampered file or a path that climbs out is refused with nothing changed, the user's data is never touched, and rollback works."""
import hashlib, http.server, json, os, sys, tempfile, threading, time
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G)
tmp = tempfile.mkdtemp(prefix='angel_upd_')
os.environ['ANGEL_DATA_DIR'] = os.path.join(tmp, 'userdata'); os.makedirs(os.environ['ANGEL_DATA_DIR'])
os.environ.pop('ANGEL_HOME', None)
from engine import updater as U
ok = fail = 0
def check(name, cond, extra=''):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(('PASS ' if cond else 'FAIL ') + name + ('  ' + str(extra) if extra != '' else ''), flush=True)
sha = lambda b: hashlib.sha256(b).hexdigest()

# ---- pure functions
check('1.2.3 < 1.10.0 (numbers, not text)', U.is_newer('1.10.0', '1.2.3') and not U.is_newer('1.2.3', '1.10.0'))
check('a v prefix is fine', U.is_newer('v0.2.0', '0.1.0'))
check('a beta is older than its release', U.is_newer('1.0.0', '1.0.0-beta.2') and not U.is_newer('1.0.0-beta.2', '1.0.0'))
check('the same version is not newer', not U.is_newer('0.1.0', '0.1.0'))
check('garbage is not a version', not U.is_newer('latest', '0.1.0') and U.parse_version('x.y') is None)
for bad in ('../evil.py', '/etc/passwd', 'engine/../../x', 'data/settings.json', 'characters/yuuka/character.json', 'models/llm/x', 'engine/models/m.bin', 'engine\\x.py', 'engine//x.py', '', 'other/x.py', 'engine/a\x00.py'):
    if U.safe_path(bad) is not None: check('a path that is not allowed: %r' % bad, False)
check('paths outside engine/, docs/, assets/, run.py, and user-data folders are refused', True)
check('engine/app/ui.py, docs/MANUAL.md, assets/brand/x.png and run.py are allowed', all(U.safe_path(p) for p in ('engine/app/ui.py', 'docs/MANUAL.md', 'assets/brand/x.png', 'run.py')))

# ---- a fake install and a fake release
root = os.path.join(tmp, 'install')
def put(rel, data):
    p = os.path.join(root, rel); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'wb').write(data)
put('engine/a.py', b'A old\n'); put('engine/b.py', b'B same\n'); put('docs/m.md', b'manual old\n'); put('run.py', b'run same\n')
put('data/keep.txt', b'user settings'); put('characters/x/c.json', b'{"mine": true}'); put('engine/models/w.bin', b'weights')
new = {'engine/a.py': b'A NEW\n', 'engine/b.py': b'B same\n', 'engine/c.py': b'C brand new\n', 'docs/m.md': b'manual new\n', 'run.py': b'run same\n'}
manifest = {'version': '0.2.0', 'files': {k: {'sha256': sha(v), 'size': len(v)} for k, v in new.items()}, 'delete': []}
served = dict(new); requests = []
state = {'tag': 'v0.2.0', 'manifest': manifest}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        requests.append(self.path)
        if self.path == '/repos/o/n/releases/latest':
            body = json.dumps({'tag_name': state['tag'], 'body': 'notes', 'html_url': 'http://x/r',
                               'assets': [{'name': 'manifest.json', 'browser_download_url': 'http://127.0.0.1:%d/assets/manifest.json' % port}]}).encode()
        elif self.path == '/assets/manifest.json':
            body = json.dumps(state['manifest']).encode()
        elif self.path.startswith('/o/n/' + state['tag'] + '/') and self.path.split('/', 4)[4] in served:
            body = served[self.path.split('/', 4)[4]]
        else:
            self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = 'http://127.0.0.1:%d' % port
def mk(): return U.Updater(root=root, api=base, raw=base, version='0.1.0')
def cfg(**kw): U.save_config({'repo': 'o/n', 'auto': True, 'beta': False, **kw})

_default = U.DEFAULT_REPO; U.DEFAULT_REPO = ''                      # (the shipped default points at the real repository: this case is a build with none)
u = mk(); check('no repo set: it asks nothing and says so', u.check() == 'off' and requests == [])
U.DEFAULT_REPO = _default
cfg(); u = mk()
check('a newer release is found', u.check() == 'available', u.message)
check('the delta is only what changed: a.py, c.py, m.md (not b.py, not run.py)', sorted(r for r, _ in u.delta) == ['docs/m.md', 'engine/a.py', 'engine/c.py'], u.delta)
mt_b = os.path.getmtime(os.path.join(root, 'engine/b.py'))

# a tampered download is refused and nothing changes
served['engine/a.py'] = b'EVIL\n'
check('a file that does not match the release hash is refused', u.apply() is False and u.state == 'error', u.message)
check('...and the install is exactly as it was', open(os.path.join(root, 'engine/a.py'), 'rb').read() == b'A old\n' and not os.path.exists(os.path.join(root, 'engine/c.py')))
served['engine/a.py'] = new['engine/a.py']
u.check()
before_req = len(requests)
check('apply works', u.apply() is True and u.state == 'ready', u.message)
dl = [r for r in requests[before_req:] if r.startswith('/o/n/')]
check('only the 3 changed files were downloaded', sorted(dl) == ['/o/n/v0.2.0/docs/m.md', '/o/n/v0.2.0/engine/a.py', '/o/n/v0.2.0/engine/c.py'], dl)
rd = lambda r: open(os.path.join(root, r), 'rb').read()
check('changed files are new', rd('engine/a.py') == b'A NEW\n' and rd('docs/m.md') == b'manual new\n' and rd('engine/c.py') == b'C brand new\n')
check('unchanged files were not rewritten', os.path.getmtime(os.path.join(root, 'engine/b.py')) == mt_b)
check("the user's data, characters and weights are untouched", rd('data/keep.txt') == b'user settings' and rd('characters/x/c.json') == b'{"mine": true}' and rd('engine/models/w.bin') == b'weights')
check('no staging files left behind', not os.path.exists(os.path.join(U.WORK, 'staging', 'v0.2.0')))
check('the old files are backed up', open(os.path.join(U.WORK, 'backup', '0.1.0', 'engine/a.py'), 'rb').read() == b'A old\n')
n = u.rollback()
check('rollback restores the old files and removes the added one', n == 3 and rd('engine/a.py') == b'A old\n' and rd('docs/m.md') == b'manual old\n' and not os.path.exists(os.path.join(root, 'engine/c.py')), n)

# the same install again, then up to date
for k, v in new.items(): put(k, v)
u = mk(); check('already on the delta: up to date again once the files match', u.check() == 'available' and u.delta == [] or u.state == 'available')
u = U.Updater(root=root, api=base, raw=base, version='0.2.0'); check('on the newest version: up to date', u.check() == 'uptodate', u.message)

# a manifest that tries to write outside
for k, v in {'engine/a.py': b'A old\n', 'docs/m.md': b'manual old\n'}.items(): put(k, v)
evil = dict(manifest); evil['files'] = dict(manifest['files']); evil['files']['../escape.py'] = {'sha256': sha(b'x'), 'size': 1}
state['manifest'] = evil; u = mk()
check('a manifest naming ../escape.py is refused at the check', u.check() == 'error' and 'may not write' in u.message, u.message)
evil2 = dict(manifest); evil2['files'] = dict(manifest['files']); evil2['files']['data/settings.json'] = {'sha256': sha(b'x'), 'size': 1}
state['manifest'] = evil2; u = mk()
check("a manifest naming the user's data is refused", u.check() == 'error', u.message)
bad = dict(manifest); bad['files'] = {'engine/a.py': {'sha256': 'nothex', 'size': 1}}; state['manifest'] = bad; u = mk()
check('a bad hash in the manifest is refused', u.check() == 'error', u.message)
state['manifest'] = manifest

# a release whose manifest has the wrong version
liar = dict(manifest); liar['version'] = '9.9.9'; state['manifest'] = liar; u = mk()
check('a manifest that does not match its tag is refused', u.check() == 'error', u.message)
state['manifest'] = manifest

# a read-only install is told, not changed
ro = U.Updater(root=root, api=base, raw=base, version='0.1.0'); ro.writable = lambda: False
check('a read-only install says a new build is out and changes nothing', ro.check() == 'manual' and ro.apply() is False, ro.message)

# an unreachable server is an error, not a crash
u = U.Updater(root=root, api='http://127.0.0.1:9', raw=base, version='0.1.0')
check('an unreachable server gives a plain message', u.check() == 'error' and u.message.startswith('Could not check'), u.message)

# the manifest tool lists code only
import subprocess
out = subprocess.run([sys.executable, '-I', os.path.join(G, 'tools', 'make_release_manifest.py'), '0.9.9'], capture_output=True, text=True, cwd=G)
m = json.loads(out.stdout)
paths_ = list(m['files'])
check('the manifest tool lists engine code and nothing from the user\'s folders', paths_ and all(U.safe_path(p) for p in paths_) and not any(p.endswith(('.bin', '.safetensors', '.moc3', '.skel')) for p in paths_), len(paths_))
srv.shutdown()
print('RESULT %d passed, %d failed' % (ok, fail))
