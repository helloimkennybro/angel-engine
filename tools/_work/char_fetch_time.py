"""How long each of her files takes to arrive (a real download into an empty folder, at most 60 s).    python3 tools/_work/char_fetch_time.py [character]"""
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.parse

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
from engine.pkgmgr import assets

cid = sys.argv[1] if len(sys.argv) > 1 else 'yuuka'
manifest = assets.load(os.path.join(GAME, 'characters', cid))
size, host = {e['path']: e['size'] for e in manifest['files']}, {e['path']: urllib.parse.urlparse((e['urls'] or [''])[0]).netloc for e in manifest['files']}
tmp, real, took = tempfile.mkdtemp(prefix='angel_fetch_'), assets._one, []


def timed(root, e, *a, **k):
    t = time.time()
    try:
        return real(root, e, *a, **k)
    finally:
        took.append((time.time() - t, t - t0, e['path']))


assets._one, stop, t0 = timed, threading.Event(), time.time()
timer = threading.Timer(60, stop.set)
timer.daemon = True
timer.start()
raw = {'files': [dict(path=e['path'], url=e['urls'], size=e['size'], group=e['group'], **e['hashes']) for e in manifest['files']]}
rep = assets.fetch(tmp, workers=3, cancel=stop, manifest=manifest)
print('%s: %d files in %.1f s, failed %s, cancelled %s' % (cid, len(rep['ok']), time.time() - t0, rep['failed'][:3], rep['cancelled']))
for d, at, p in sorted(took, reverse=True)[:8]:
    print('  %5.1f s (from %4.1f) %8.0f KB  %-28s %s' % (d, at, size[p] / 1024, host[p], p))
shutil.rmtree(tmp, ignore_errors=True)
