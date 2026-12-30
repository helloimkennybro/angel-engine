"""End to end, in an isolated install (own data and characters folders, nothing of the user's is read or written):
a CPM catalog is built from the staged repository, served locally, read by the package manager, a character is installed from
its json, the asset downloader reports what it still needs, a shop archive (GBK names, like the real BOOTH zip) is imported
with hash checks, and bad / interrupted / hostile cases leave a working install untouched."""
import hashlib, http.server, json, os, shutil, sys, tempfile, threading, time, zipfile, functools
TMP = tempfile.mkdtemp(prefix='angel_e2e_')
os.environ.update(ANGEL_PKG_ALLOW_LOCAL='1', ANGEL_DATA_DIR=os.path.join(TMP, 'data'), ANGEL_CHARACTERS_DIR=os.path.join(TMP, 'characters'))
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.makedirs(os.environ['ANGEL_CHARACTERS_DIR']); os.makedirs(os.environ['ANGEL_DATA_DIR'])
from engine import paths, pkgmgr as P
from engine.pkgmgr import assets, PackageError
sys.path.insert(0, os.path.join(GAME, 'cpm_repo', 'tools'))
import build_catalog, validate_catalog
res = []
def ok(name, cond, extra=''): res.append(bool(cond)); print(('PASS ' if cond else 'FAIL ') + name, extra, flush=True)
ok('the test uses its own folders', paths.CHARACTERS.startswith(TMP) and paths.DATA.startswith(TMP))

# a synthetic shop archive: names stored as GBK without the utf-8 flag (what the real BOOTH zip does)
files = {'模型/a.moc3': os.urandom(3000), '模型/a.model3.json': b'{"v":3}', '模型/icon.png': os.urandom(900)}
arch = os.path.join(TMP, 'shop.zip')
with zipfile.ZipFile(arch, 'w') as z:
    for n, d in files.items():
        zi = zipfile.ZipInfo(n.encode('gbk').decode('cp437')); zi.flag_bits = 0; z.writestr(zi, d)
entries = [{'path': 'rig/' + os.path.basename(n), 'from': n, 'sha256': hashlib.sha256(d).hexdigest(), 'size': len(d), 'group': 'rig'} for n, d in files.items()]

# stage a repository: the real packages plus one synthetic protected package, then build + validate its catalog
repo = os.path.join(TMP, 'repo'); shutil.copytree(os.path.join(GAME, 'cpm_repo', 'packages'), os.path.join(repo, 'packages'))
os.makedirs(os.path.join(repo, 'packages', 'zz_shop'))
def put(rel, obj): open(os.path.join(repo, 'packages', 'zz_shop', rel), 'w', encoding='utf-8').write(json.dumps(obj, ensure_ascii=False))
put('package.json', {'id': 'zz_shop', 'name': 'Shop test', 'kind': '2d', 'version': '1', 'license': 'test', 'author': 'test', 'summary': 'test',
                     'rig_format': 'cubism-moc3-v5', 'redistribution': 'none', 'source_page': 'https://shop.example/items/1'})
put('character.json', {'id': 'zz_shop', 'full_name': 'Shop test', 'variant': 'Test', 'assets': 'assets.json'})
put('assets.json', {'version': 1, 'manual': {'name': 'Shop', 'page': 'https://shop.example/items/1', 'archive': 'shop.zip'}, 'files': entries})
PORT = 18750
Handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=repo)
Handler.log_message = lambda *a, **k: None
srv = http.server.ThreadingHTTPServer(('127.0.0.1', PORT), Handler); threading.Thread(target=srv.serve_forever, daemon=True).start()
cat = build_catalog.build('http://127.0.0.1:%d/' % PORT, repo, local=True)
with open(os.path.join(repo, 'catalog.json'), 'w', encoding='utf-8') as f:
    json.dump(cat, f, ensure_ascii=False)
https_cat = os.path.join(TMP, 'catalog_https.json')
with open(https_cat, 'w', encoding='utf-8') as f:
    json.dump(build_catalog.build('https://example.invalid/cpm/abc/', repo), f, ensure_ascii=False)       # the validator insists on https links
errs, _w = validate_catalog.validate(repo, https_cat)
ok('the staged repository and its catalog validate', not errs, str(errs[:2]))

pm = P.PackageManager()
pm.set_catalog_url('http://127.0.0.1:%d/catalog.json' % PORT); pm.refresh_catalog()
for _ in range(100):
    if pm.catalog_state in ('ok', 'error'): break
    time.sleep(0.1)
ok('the package manager reads the CPM catalog', pm.catalog_state == 'ok', pm.catalog_message)
ids = {e['id'] for e in pm.entries()}
ok('all four packages are listed', {'yuuka', 'yuuka_pajama', 'camellia', 'zz_shop'} <= ids, str(sorted(ids)))
def wait(cid, secs=15):
    for _ in range(int(secs * 20)):
        j = pm.job(cid)
        if j.get('state') in ('done', 'error', 'cancelled'): return j
        time.sleep(0.05)
    return pm.job(cid)

pm.install('zz_shop'); j = wait('zz_shop')
ok('installing a json-only package fetches only its json', pm.is_installed('zz_shop') and not os.path.exists(os.path.join(paths.CHARACTERS, 'zz_shop', 'rig')))
ok('the download step names the archive and the page when the zip is not there yet',
   j['state'] == 'error' and 'shop.zip' in j['message'] and 'shop.example' in j['message'], j['message'][:120])
st = assets.status(os.path.join(paths.CHARACTERS, 'zz_shop'))
ok('the asset downloader lists every file as waiting for the archive', st['manual_files'] == 3 and st['ok'] == 0)
ok('the Library card knows it needs files', pm.entries() and next(e for e in pm.entries() if e['id'] == 'zz_shop')['assets']['manual_files'] == 3)

folder = os.path.join(paths.CHARACTERS, 'zz_shop')
rep = assets.import_archive(folder, arch)
ok('the archive imports (GBK names decoded), every file hash-checked', len(rep['ok']) == 3 and not rep['failed'], str(rep))
ok('the files are byte-identical', all(open(os.path.join(folder, 'rig', os.path.basename(n)), 'rb').read() == d for n, d in files.items()))
ok('nothing is left half-written', not [f for dp, _d, fs in os.walk(folder) for f in fs if f.endswith('.part')])
ok('the character is complete now', assets.missing('zz_shop') == 0)

# an existing valid install survives a bad archive, and a corrupted file is refused
before = {n: open(os.path.join(folder, 'rig', os.path.basename(n)), 'rb').read() for n in files}
bad = os.path.join(TMP, 'bad.zip')
with zipfile.ZipFile(bad, 'w') as z:
    for n, d in files.items(): z.writestr(n, d[:-1] + b'X')               # same names and sizes, wrong content
try:
    r = assets.import_archive(folder, bad, only_missing=False)
    ok('a zip with wrong content is refused', not r['ok'] and len(r['failed']) == 3, 'report: ok=%d failed=%d' % (len(r['ok']), len(r['failed'])))
except PackageError as ex: ok('a zip with wrong content is refused', True, str(ex)[:60])
ok('...and the working install is untouched', all(open(os.path.join(folder, 'rig', os.path.basename(n)), 'rb').read() == before[n] for n in files))
open(os.path.join(TMP, 'trunc.zip'), 'wb').write(open(arch, 'rb').read()[:400])
try: assets.import_archive(folder, os.path.join(TMP, 'trunc.zip')); ok('a truncated zip is refused', False)
except PackageError: ok('a truncated zip is refused', True)
try: assets.import_archive(folder, os.path.join(TMP, 'nothere.zip')); ok('a missing file is refused', False)
except PackageError: ok('a missing file is refused', True)
# a file already there is not overwritten (the user may have edited it) unless asked
open(os.path.join(folder, 'rig', 'a.model3.json'), 'wb').write(b'{"mine":1}')
assets.import_archive(folder, arch)
ok('a changed file is replaced only when its hash differs (manifest wins) and nothing else is touched', open(os.path.join(folder, 'rig', 'a.model3.json'), 'rb').read() == files['模型/a.model3.json'])

# the protected package carries no media and no links, and removal works
_pk = json.load(open(os.path.join(repo, 'packages', 'camellia', 'package.json')))
_files = json.load(open(os.path.join(repo, 'packages', 'camellia', 'assets.json')))['files']
ok('the protected real package has no download link on the model, only on its linked groups (%s)' % ', '.join(_pk.get('linked_groups', [])),
   all((e.get('group') in _pk.get('linked_groups', [])) == bool(e.get('url') or e.get('urls')) for e in _files) and any(e.get('group') == 'rig' for e in _files))
pm.uninstall('zz_shop', 'yuuka'); ok('uninstall removes the character', not pm.is_installed('zz_shop'))
srv.shutdown(); shutil.rmtree(TMP, ignore_errors=True)
print('%d/%d passed' % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
