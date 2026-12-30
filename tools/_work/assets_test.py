"""Asset downloader tests against a local web server (no real network). Run: python3 tools/_work/assets_test.py"""
import hashlib
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import urllib.request

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.environ['ANGEL_PKG_ALLOW_LOCAL'] = '1'
from engine.pkgmgr import PackageError, assets      # noqa: E402

DATA = {n: os.urandom(40000 + 1000 * i) for i, n in enumerate(['a.ogg', 'b.ogg', 'c.png', 'd.skel', 'e.atlas', 'f.mp3', 'g.json'])}
HITS, RANGES, FLAKY = [], [], {'cut': True}


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, start=0):
        rng = self.headers.get('Range')
        if rng:
            RANGES.append(rng)
            start = int(rng.split('=')[1].split('-')[0])
            self.send_response(206)
            self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, len(body) - 1, len(body)))
            body = body[start:]
        else:
            self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        return body

    def do_GET(self):
        HITS.append(self.path)
        p = self.path
        if p.startswith('/ok/'):
            self.wfile.write(self._send(DATA[p[4:]]))
        elif p.startswith('/flaky/'):
            body = DATA[p[7:]]
            if FLAKY['cut'] and not self.headers.get('Range'):
                FLAKY['cut'] = False
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body[:len(body) // 3])
                self.wfile.flush()
                self.connection.close()                  # the connection drops a third of the way
                return
            self.wfile.write(self._send(body))
        elif p.startswith('/redir/'):
            self.send_response(302)
            self.send_header('Location', '/ok/' + p[7:])
            self.end_headers()
        elif p.startswith('/bad/'):
            self.wfile.write(self._send(b'x' * len(DATA[p[5:]])))
        elif p.startswith('/manifest.json'):
            body = json.dumps({'base_url': '/ok/', 'files': [{'path': 'voices/a.ogg', 'url': 'a.ogg', 'sha256': sha(DATA['a.ogg'])}]}).encode()
            self.wfile.write(self._send(body))
        else:
            self.send_response(404)
            self.send_header('Content-Length', '0')
            self.end_headers()


def sha(b, algo='sha256'):
    return hashlib.new(algo, b).hexdigest()


srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
U = 'http://127.0.0.1:%d' % srv.server_address[1]
fails, passes = 0, 0


def check(ok, msg):
    global fails, passes
    ok = bool(ok)
    passes += ok
    fails += (not ok)
    print(('PASS ' if ok else 'FAIL ') + msg)


def char(files, extra=None, base=None):
    d = tempfile.mkdtemp(prefix='assets_')
    m = {'files': files}
    if base:
        m['base_url'] = base
    m.update(extra or {})
    json.dump({'id': 't', 'assets': m}, open(os.path.join(d, 'character.json'), 'w'))
    return d


def entry(name, folder='voices', base=U + '/ok/', **kw):
    e = {'path': '%s/%s' % (folder, name), 'url': base + name, 'size': len(DATA[name]), 'sha256': sha(DATA[name])}
    e.update(kw)
    return e


try:
    # 1 fresh download, then 2 a rerun that skips everything without touching the network
    d = char([entry(n) for n in DATA])
    st = assets.status(d)
    check(st['missing'] == 7 and st['bytes'] == sum(map(len, DATA.values())) and st['hosts'] == ['127.0.0.1:%d' % srv.server_address[1]],
          'status before: 7 missing, byte total, host listed')
    rep = assets.fetch(d)
    check(len(rep['ok']) == 7 and not rep['failed'] and all(open(os.path.join(d, 'voices', n), 'rb').read() == DATA[n] for n in DATA),
          'fresh download: 7 files, every byte right')
    check(not [f for f in os.listdir(os.path.join(d, 'voices')) if f.endswith('.part')], 'no .part files left behind')
    n_hits = len(HITS)
    rep = assets.fetch(d)
    check(rep['skipped'] == 7 and not rep['ok'] and len(HITS) == n_hits, 'rerun: 7 skipped, the network not touched')
    # 3 a damaged file is replaced
    open(os.path.join(d, 'voices', 'a.ogg'), 'ab').write(b'junk')
    check(assets.status(d)['missing'] == 1, 'a damaged file counts as missing')
    rep = assets.fetch(d)
    check(rep['ok'] == ['voices/a.ogg'] and open(os.path.join(d, 'voices', 'a.ogg'), 'rb').read() == DATA['a.ogg'], 'damaged file downloaded again')
    shutil.rmtree(d)

    # 4 a cut connection resumes with a Range request
    FLAKY['cut'] = True
    RANGES.clear()
    d = char([entry('b.ogg', base=U + '/flaky/')])
    rep = assets.fetch(d)
    check(rep['ok'] == ['voices/b.ogg'] and open(os.path.join(d, 'voices', 'b.ogg'), 'rb').read() == DATA['b.ogg'] and RANGES,
          'cut connection: resumed with Range and finished correct (%s)' % (RANGES[:1],))
    shutil.rmtree(d)

    # 5 mirrors: the first link is dead, the second works
    e = entry('c.png')
    e.pop('url')
    e['urls'] = [U + '/nope/c.png', U + '/redir/c.png']
    d = char([e])
    rep = assets.fetch(d)
    check(rep['ok'] == ['voices/c.png'], 'mirror fallback (404 then a redirect that works)')
    shutil.rmtree(d)

    # 6 checksum mismatch: nothing kept, reported, the other file still downloads
    d = char([entry('d.skel', base=U + '/bad/'), entry('e.atlas')])
    rep = assets.fetch(d)
    check([p for p, _ in rep['failed']] == ['voices/d.skel'] and rep['ok'] == ['voices/e.atlas']
          and not os.path.exists(os.path.join(d, 'voices', 'd.skel')) and not os.path.exists(os.path.join(d, 'voices', 'd.skel.part')),
          'wrong content refused and not kept; the other file still downloaded (%s)' % (rep['failed'][:1],))
    shutil.rmtree(d)

    # 7 sha1 only (wikis publish sha1), no size
    e = {'path': 'voices/f.mp3', 'url': U + '/ok/f.mp3', 'sha1': sha(DATA['f.mp3'], 'sha1')}
    d = char([e])
    rep = assets.fetch(d)
    check(rep['ok'] == ['voices/f.mp3'], 'sha1-only entry verified and accepted')
    e['sha1'] = '0' * 40
    shutil.rmtree(d)
    d = char([e])
    rep = assets.fetch(d)
    check(len(rep['failed']) == 1 and not os.path.exists(os.path.join(d, 'voices', 'f.mp3')), 'wrong sha1 refused')
    shutil.rmtree(d)

    # 8 a manifest on a CDN with a relative base_url and relative file links
    d = tempfile.mkdtemp(prefix='assets_')
    json.dump({'id': 't', 'assets': U + '/manifest.json'}, open(os.path.join(d, 'character.json'), 'w'))
    rep = assets.fetch(d)
    check(rep['ok'] == ['voices/a.ogg'], 'manifest fetched from a link; relative base_url and file links resolved')
    shutil.rmtree(d)

    # 9 unsafe manifests are refused outright
    for bad, why in [({'path': '../x.ogg', 'url': U + '/ok/a.ogg'}, 'path climbs out'),
                     ({'path': '/etc/x.ogg', 'url': U + '/ok/a.ogg'}, 'absolute path'),
                     ({'path': 'voices/run.py', 'url': U + '/ok/a.ogg'}, 'code file type'),
                     ({'path': 'voices/x', 'url': U + '/ok/a.ogg'}, 'no file type'),
                     ({'path': 'voices/x.ogg', 'url': U + '/ok/a.ogg', 'sha256': 'zz'}, 'bad checksum')]:
        d = char([bad])
        try:
            assets.status(d)
            check(False, 'refused: ' + why)
        except PackageError:
            check(True, 'refused: ' + why)
        shutil.rmtree(d)
    d = char([entry('a.ogg'), entry('a.ogg')])
    try:
        assets.status(d)
        check(False, 'refused: a file listed twice')
    except PackageError:
        check(True, 'refused: a file listed twice')
    shutil.rmtree(d)

    # 10 a file with no link is reported and does not stop the rest
    d = char([entry('a.ogg'), {'path': 'rig/x.skel', 'sha256': '0' * 64, 'size': 5}])
    st = assets.status(d)
    rep = assets.fetch(d)
    check(st['nolink'] == 1 and rep['nolink'] == ['rig/x.skel'] and rep['ok'] == ['voices/a.ogg'], 'no-link file reported; the others downloaded')
    check(assets.status(d)['nolink'] == 1 and assets.status(d)['missing'] == 0, 'status after: only the no-link file remains')
    shutil.rmtree(d)

    # 11 plain http / other schemes refused when local testing is not switched on; redirects too
    os.environ.pop('ANGEL_PKG_ALLOW_LOCAL')
    for url in ('http://example.com/a.ogg', 'ftp://example.com/a.ogg', 'file:///etc/passwd'):
        d = char([{'path': 'voices/a.ogg', 'url': url}])
        try:
            assets.status(d)
            check(False, 'refused without local mode: ' + url)
        except PackageError:
            check(True, 'refused without local mode: ' + url)
        shutil.rmtree(d)
    try:
        assets._SafeRedirect().redirect_request(urllib.request.Request('https://cdn.example/a'), None, 302, 'Found', {}, 'http://evil.example/a')
        check(False, 'a redirect to plain http is refused')
    except PackageError:
        check(True, 'a redirect to plain http is refused')
    os.environ['ANGEL_PKG_ALLOW_LOCAL'] = '1'

    # 12 a symlinked folder cannot lead outside
    d = char([entry('a.ogg')])
    outside = tempfile.mkdtemp(prefix='outside_')
    os.symlink(outside, os.path.join(d, 'voices'))
    rep = assets.fetch(d)
    check(len(rep['failed']) == 1 and not os.listdir(outside), 'a symlinked folder is not followed out of the character')
    shutil.rmtree(d)
    shutil.rmtree(outside)

    # 13 cancel keeps the partial and reports it
    d = char([entry(n) for n in DATA])
    ev = threading.Event()
    ev.set()
    rep = assets.fetch(d, cancel=ev)
    check(rep['cancelled'] and not rep['ok'], 'cancel stops the download')
    shutil.rmtree(d)

    # 14 groups, and a size mismatch
    d = char([entry('a.ogg', group='voice'), entry('c.png', folder='rig', group='rig')])
    rep = assets.fetch(d, groups={'rig'})
    check(rep['ok'] == ['rig/c.png'] and not os.path.exists(os.path.join(d, 'voices', 'a.ogg')), 'only the chosen group is downloaded')
    shutil.rmtree(d)
    e = entry('a.ogg')
    e['size'] += 5
    e.pop('sha256')
    d = char([e])
    rep = assets.fetch(d)
    check(len(rep['failed']) == 1 and not os.path.exists(os.path.join(d, 'voices', 'a.ogg')), 'wrong size refused')
    shutil.rmtree(d)

    # 15 a character that names no assets
    d = tempfile.mkdtemp(prefix='assets_')
    json.dump({'id': 't'}, open(os.path.join(d, 'character.json'), 'w'))
    check(assets.status(d) is None and assets.fetch(d)['ok'] == [], 'a character with no "assets" is left alone')
    shutil.rmtree(d)
finally:
    srv.shutdown()
print('\n%d passed, %d failed' % (passes, fails))
sys.exit(1 if fails else 0)
