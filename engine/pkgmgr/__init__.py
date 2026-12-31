"""Character package manager: find, install, update and remove characters (a folder under characters/<id>/).

A *package* is a character pack (see engine/pack.py) shipped as one zip, or as a list of files with links (so the heavy
files can live on a CDN). It is DATA only: the installer extracts a fixed list of data file types (json, images, audio,
Spine rig files ...) and refuses everything else (no .py, no shell scripts, no libraries), so installing a package can
never run code. See docs/PACKAGES.md for the format.

Catalog entry (engine/pkgmgr/catalog.json, and any catalog the user adds by URL):
    {"id": "yuuka", "name": "Hayase Yuuka", "variant": "Normal", "kind": "2d", "version": "1.0", "summary": "...",
     "author": "...", "license": "...", "credit": "...", "tags": [...], "preview": "https://.../preview.png",
     "bundled": true,                                   # ships with the app: cannot be removed
     "download": {"zip": {"url": "https://.../x.zip", "sha256": "...", "size": 1234}}
              or {"files": [{"path": "rig/a.skel", "url": "https://...", "sha256": "...", "size": 1}, ...]}}

Nothing touches the network until the user opens Library (the bundled catalog works offline) or sets a catalog URL.
Every download resumes where it stopped, is checked against its sha256 (when the catalog gives one), is unpacked into a
staging folder, validated, and only then moved into characters/. A failed install leaves characters/ untouched."""
import hashlib
import json
import os
import re
import shutil
import ssl
import threading
import time
import urllib.parse
import urllib.request
import zipfile

from engine import paths

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(paths.DATA, 'packages')
DL, STAGE, PREVIEWS = (os.path.join(STORE, n) for n in ('_dl', '_staging', '_previews'))
CONFIG = os.path.join(STORE, 'config.json')
REMOTE_CATALOG = os.path.join(STORE, 'catalog_remote.json')

ID_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{1,40}$')
DATA_EXT = {'.json', '.moc3', '.txt', '.md', '.csv', '.png', '.jpg', '.jpeg', '.webp', '.ogg', '.mp3', '.wav', '.flac', '.m4a',
            '.atlas', '.skel', '.safetensors'}
PLAIN_NAMES = {'license', 'credits', 'readme', 'notice', 'authors'}
MAX_TOTAL = 2 << 30                    # 2 GiB unpacked
MAX_FILES = 5000
MAX_RATIO = 250                        # a file this many times bigger than its compressed size is a zip bomb
MAX_PREVIEW = 3 << 20
CHUNK = 1 << 17
UA = 'AngelEngine-PackageManager/1'


DEFAULT_CATALOG = 'https://raw.githubusercontent.com/helloimkennybro/cpm/main/catalog.json'      # the project's own CPM repository

class PackageError(Exception):
    pass


class Cancelled(PackageError):
    pass


# ------------------------------------------------------------------------------------------------------ small helpers

def _ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _local_ok():
    return os.environ.get('ANGEL_PKG_ALLOW_LOCAL') == '1'


def _check_url(url):
    u = urllib.parse.urlparse(url or '')
    if u.scheme == 'https':
        return url
    if u.scheme in ('http', 'file') and _local_ok():            # only for tests / local mirrors (ANGEL_PKG_ALLOW_LOCAL=1)
        return url
    raise PackageError('only https links are allowed: %s' % (url or '(empty)'))


def _read_json(path, default=None):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def clean_rel(name):
    """A package-relative file path made safe, or PackageError. Only data file types; no climbing out, no absolute paths."""
    n = (name or '').replace('\\', '/')
    if not n or n.startswith('/') or re.match(r'^[A-Za-z]:', n):
        raise PackageError('unsafe path in package: %r' % name)
    parts = [p for p in n.split('/') if p not in ('', '.')]
    if not parts or any(p == '..' for p in parts):
        raise PackageError('unsafe path in package: %r' % name)
    base = parts[-1]
    ext = os.path.splitext(base)[1].lower()
    if ext not in DATA_EXT and base.lower() not in PLAIN_NAMES:
        raise PackageError('"%s": %s files are not allowed in a package (data files only)' % (name, ext or 'extensionless'))
    return '/'.join(parts)


def fmt_size(n):
    n = float(n or 0)
    for u in ('B', 'KB', 'MB', 'GB'):
        if n < 1000 or u == 'GB':
            return ('%.0f %s' % (n, u)) if u in ('B', 'KB') or n >= 100 else ('%.1f %s' % (n, u))
        n /= 1000.0


# --------------------------------------------------------------------------------------------------------- downloading

def fetch(url, dest, sha256=None, size=None, cancel=None, progress=None, timeout=25):
    """Download url to dest, resuming a partial dest.part. progress(done, total) is called as bytes arrive."""
    _check_url(url)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + '.part'
    have = os.path.getsize(part) if os.path.exists(part) else 0
    for attempt in range(2):
        req = urllib.request.Request(url, headers={'User-Agent': UA})
        if have:
            req.add_header('Range', 'bytes=%d-' % have)
        try:
            resp = urllib.request.urlopen(req, timeout=timeout, context=_ctx())
        except urllib.error.HTTPError as e:
            if e.code == 416 and have:                     # the partial file is already everything
                resp = None
            else:
                raise PackageError('download failed (%s): %s' % (e.code, url))
        except (urllib.error.URLError, OSError) as e:
            raise PackageError('download failed: %s' % getattr(e, 'reason', e))
        if resp is None:
            break
        status = getattr(resp, 'status', 200)
        if have and status != 206:                         # the server ignored the range: start over
            have = 0
            open(part, 'wb').close()
        total = (int(resp.headers.get('Content-Length') or 0) + have) or size or 0
        mode = 'ab' if have else 'wb'
        try:
            with open(part, mode) as f:
                done = have
                while True:
                    if cancel is not None and cancel.is_set():
                        raise Cancelled('cancelled; what was downloaded is kept for next time')
                    buf = resp.read(CHUNK)
                    if not buf:
                        break
                    f.write(buf)
                    done += len(buf)
                    if progress:
                        progress(done, total)
        finally:
            resp.close()
        break
    if size and os.path.getsize(part) != size and not sha256:
        raise PackageError('download is the wrong size (%d, expected %d)' % (os.path.getsize(part), size))
    if sha256 and _sha256(part).lower() != sha256.lower():
        os.remove(part)
        raise PackageError('checksum does not match: the file is damaged or was changed')
    os.replace(part, dest)
    return dest


def _extract_zip(zpath, dest, cancel=None):
    """Unpack only data files, safely, into dest. A single top-level folder in the zip is stripped."""
    try:
        zf = zipfile.ZipFile(zpath)
    except zipfile.BadZipFile:
        raise PackageError('not a valid zip file')
    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()
                 and not i.filename.startswith('__MACOSX/') and os.path.basename(i.filename) != '.DS_Store']
        if not infos:
            raise PackageError('the package is empty')
        if len(infos) > MAX_FILES:
            raise PackageError('too many files in the package')
        names = [i.filename.replace('\\', '/') for i in infos]
        tops = {n.split('/')[0] for n in names}
        strip = len(tops) == 1 and all('/' in n for n in names)
        total = 0
        for info, n in zip(infos, names):
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise PackageError('"%s" is a link; packages cannot contain links' % n)
            if info.file_size > MAX_RATIO * max(info.compress_size, 1) and info.file_size > (10 << 20):
                raise PackageError('"%s" looks like a zip bomb' % n)
            total += info.file_size
        if total > MAX_TOTAL:
            raise PackageError('the package is larger than %s unpacked' % fmt_size(MAX_TOTAL))
        for info, n in zip(infos, names):
            rel = clean_rel(n.split('/', 1)[1] if strip else n)
            out = os.path.join(dest, *rel.split('/'))
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with zf.open(info) as src, open(out, 'wb') as dst:
                while True:
                    if cancel is not None and cancel.is_set():
                        raise Cancelled('cancelled')
                    buf = src.read(CHUNK)
                    if not buf:
                        break
                    dst.write(buf)


def validate(folder, cid):
    """The staged package is a character the engine can load; its file references stay inside it. Returns character.json."""
    cj = os.path.join(folder, 'character.json')
    cfg = _read_json(cj)
    if not isinstance(cfg, dict):
        raise PackageError('the package has no valid character.json')
    try:                                                                # files the asset downloader will fetch need not be here yet
        from . import assets
        promised = {e['path'] for e in (assets.load(folder) or {}).get('files', [])}
    except PackageError:
        promised = set()
    for k in ('rig', 'lines', 'music', 'voice', 'thumbnail'):          # the sections whose strings are file paths
        v = cfg.get(k)
        refs = [v] if isinstance(v, str) else [x for n, x in v.items() if isinstance(x, str) and not n.startswith('_')
                                               and n != 'format'] if isinstance(v, dict) else []
        for ref in refs:
            if k in ('rig', 'voice') and not os.path.splitext(ref)[1]:          # a folder: same path-safety checks as a file
                clean_rel(ref.rstrip('/') + '/x.json')
                continue
            clean_rel(ref)
            if k == 'thumbnail' or ref.rsplit('/', 1)[-1] == 'ref_latents.safetensors':
                continue                                                # derived, and rebuilt when missing (a generated cover / runtime/ref_latents.py)
            if ref not in promised and not os.path.exists(os.path.join(folder, *ref.split('/'))):
                raise PackageError('character.json names "%s", which is not in the package' % ref)
    parent = cfg.get('extends')
    if parent and not os.path.exists(os.path.join(paths.CHARACTERS, parent, 'character.json')):
        raise PackageError('this outfit needs the character "%s" installed first' % parent)
    return cfg


# ----------------------------------------------------------------------------------------------------------- the manager

KNOWN_CATEGORIES = {'blue archive': 'Blue Archive', 'blue-archive': 'Blue Archive', 'wuthering waves': 'Wuthering Waves',
                    'wuthering-waves': 'Wuthering Waves', 'original': 'Original'}


def category_of(e):
    """A package's category for the Library's list: its own "category" (a short name: the game or series she is from, or
    "Original"), else one guessed from its tags (packages made before 1.2), else 'Other'."""
    c = e.get('category')
    if isinstance(c, str) and c.strip():
        return ' '.join(c.split())[:32]
    for t in e.get('tags') or []:
        if isinstance(t, str) and t.strip().lower() in KNOWN_CATEGORIES:
            return KNOWN_CATEGORIES[t.strip().lower()]
    return 'Other'


class PackageManager:
    def __init__(self):
        os.makedirs(STORE, exist_ok=True)
        self.lock = threading.Lock()
        self.jobs = {}                       # id -> {state: downloading|installing|done|error|cancelled, done, total, message}
        self.cancels = {}
        self.remote = _read_json(REMOTE_CATALOG, {}).get('packages', [])
        self.catalog_state = 'idle'          # idle | loading | ok | error
        self.catalog_message = ''
        self._bundled = _read_json(os.path.join(HERE, 'catalog.json'), {}).get('packages', [])
        self.version = 0                     # bumped whenever the installed set or the catalog changes (the UI re-lists)
        self.new_ids = []                    # [(id, name)] the catalog has listed since the app started (the UI says so once: take_new)
        self._poller = None
        self._stop = threading.Event()

    # -- settings
    @property
    def catalog_url(self):
        return (_read_json(CONFIG, {}) or {}).get('catalog_url', DEFAULT_CATALOG)    # (a user who clears it gets the built-in list only)

    def set_catalog_url(self, url):
        cfg = _read_json(CONFIG, {}) or {}
        cfg['catalog_url'] = (url or '').strip()
        _write_json(CONFIG, cfg)

    # -- the list
    def installed_ids(self):
        out = []
        if os.path.isdir(paths.CHARACTERS):
            for cid in sorted(os.listdir(paths.CHARACTERS)):
                if os.path.exists(os.path.join(paths.CHARACTERS, cid, 'character.json')):
                    out.append(cid)
        return out

    def is_installed(self, cid):
        return os.path.exists(os.path.join(paths.CHARACTERS, cid, 'character.json'))

    def entries(self):
        """Catalog entries (bundled, then remote), then installed characters no catalog knows, each normalised."""
        seen, out = set(), []
        for e in list(self._bundled) + list(self.remote):
            if not isinstance(e, dict) or not ID_RE.match(str(e.get('id', ''))) or e['id'] in seen:
                continue
            seen.add(e['id'])
            out.append(self._norm(e))
        for cid in self.installed_ids():
            if cid in seen:
                continue
            cfg = _read_json(os.path.join(paths.CHARACTERS, cid, 'character.json'), {}) or {}
            rec = _read_json(os.path.join(paths.CHARACTERS, cid, 'package.json'), {}) or {}
            out.append(self._norm({'id': cid, 'name': cfg.get('full_name') or cfg.get('name') or cid,
                                   'variant': cfg.get('variant', ''), 'summary': 'Installed on this computer.',
                                   'author': rec.get('author', ''), 'kind': rec.get('kind', '2d'), 'local': True,
                                   'category': rec.get('category') or cfg.get('category') or '', 'tags': rec.get('tags') if isinstance(rec.get('tags'), list) else []}))
        return out

    def _norm(self, e):
        cid = e['id']
        installed = self.is_installed(cid)
        rec = _read_json(os.path.join(paths.CHARACTERS, cid, 'package.json'), {}) or {}
        d = dict(e)
        d.setdefault('name', cid); d.setdefault('variant', ''); d.setdefault('summary', '')
        d.setdefault('author', ''); d.setdefault('license', ''); d.setdefault('kind', '2d'); d.setdefault('tags', [])
        d['category'] = category_of(d)
        d['installed'] = installed
        d['installed_version'] = rec.get('version', '') if installed else ''
        d['update'] = bool(installed and not d.get('bundled') and d.get('version') and rec.get('version')
                           and str(d['version']) != str(rec['version']))
        d['size'] = self._size(d)
        d['thumb'] = self._thumb(d, installed)
        d['assets'] = None
        if installed:
            from . import assets
            d['assets'] = assets.info(cid)               # None, or what its json says is still to be downloaded
        return d

    @staticmethod
    def _size(e):
        dl = e.get('download') or {}
        if 'zip' in dl:
            return int((dl['zip'] or {}).get('size') or 0)
        return sum(int(f.get('size') or 0) for f in dl.get('files', []) if isinstance(f, dict))

    def _thumb(self, e, installed):
        """Where the card's picture is on disk (installed character's own thumbnail, else the cached preview), or None."""
        if installed:
            cfg = _read_json(os.path.join(paths.CHARACTERS, e['id'], 'character.json'), {}) or {}
            t = cfg.get('thumbnail')
            if not t and cfg.get('extends'):
                pcfg = _read_json(os.path.join(paths.CHARACTERS, cfg['extends'], 'character.json'), {}) or {}
                t = pcfg.get('thumbnail'); base = cfg['extends']
            else:
                base = e['id']
            if t and os.path.exists(os.path.join(paths.CHARACTERS, base, t)):
                return os.path.join(paths.CHARACTERS, base, t)
        p = self.preview_file(e)
        return p if p and os.path.exists(p) else None

    def categories(self):
        """The categories of every known character, the biggest first (ties by name); 'Other' last."""
        count = {}
        for e in self.entries():
            count[e['category']] = count.get(e['category'], 0) + 1
        return sorted(count, key=lambda c: (c == 'Other', -count[c], c.lower()))

    def search(self, query='', flt='all', category=''):
        q = (query or '').lower().split()
        out = []
        for e in self.entries():
            if flt == 'installed' and not e['installed']:
                continue
            if flt == 'available' and e['installed']:
                continue
            if category and e['category'] != category:
                continue
            hay = ' '.join([e['name'], e['variant'], e['summary'], e['author'], e['kind'], e['category'], ' '.join(e['tags'])]).lower()
            if all(t in hay for t in q):
                out.append(e)
        return out

    # -- catalog + previews
    def _refresh_now(self):
        """Fetch the catalog on THIS thread: (ok, message). A failed fetch keeps the list the last good one."""
        url = self.catalog_url
        if not url:
            return False, 'no catalog address'
        try:
            part = os.path.join(STORE, 'catalog.tmp')
            fetch(url, part, timeout=20)
            data = _read_json(part)
            os.remove(part)
            if not isinstance(data, dict) or not isinstance(data.get('packages'), list):
                raise PackageError('that is not a package catalog')
            _write_json(REMOTE_CATALOG, data)
            self.remote = data['packages']
            return True, '%d packages' % len(self.remote)
        except PackageError as e:
            return False, str(e)
        except Exception as e:                           # (a timeout, a dropped connection: never a crash)
            return False, 'could not reach the catalog (%s)' % str(e)[:60]

    def refresh_catalog(self):
        url = self.catalog_url
        if not url:
            self.catalog_state, self.catalog_message = 'ok', 'Using the built-in list.'
            return
        self.catalog_state, self.catalog_message = 'loading', 'Fetching the catalog...'

        def work():
            ok, msg = self._refresh_now()
            self.catalog_state, self.catalog_message = ('ok' if ok else 'error'), msg
            self.version += 1
        threading.Thread(target=work, daemon=True).start()

    POLL_S = 600                                         # how often the repo is asked for new characters (seconds)

    def start_polling(self, interval=None):
        """Keep asking the catalog address for new character packages, once at start and then every POLL_S seconds, quietly in the background.
        New ids go to self.new_ids (the UI shows one notice for them) and the Library list is rebuilt. No address set: nothing is asked."""
        if self._poller is not None and self._poller.is_alive():
            return
        every = float(interval or self.POLL_S)

        def loop():
            known = {str(e.get('id')) for e in list(self._bundled) + list(self.remote) if isinstance(e, dict)} | set(self.installed_ids())
            first = True
            while not self._stop.is_set():
                if self.catalog_url:
                    ok, msg = self._refresh_now()
                    self.catalog_state, self.catalog_message = ('ok' if ok else 'error'), msg
                    if ok:
                        fresh = [(str(e.get('id')), str(e.get('name') or e.get('id'))) for e in self.remote
                                 if isinstance(e, dict) and ID_RE.match(str(e.get('id', ''))) and str(e.get('id')) not in known]
                        for cid, name in fresh:
                            known.add(cid)
                        if fresh and not first:
                            self.new_ids.extend(fresh)
                        self.version += 1
                    first = False
                self._stop.wait(every if self.catalog_url else 30.0)      # (no address yet: look again soon, in case one is set)
        self._poller = threading.Thread(target=loop, name='cpm-poll', daemon=True)
        self._poller.start()

    def take_new(self):
        out, self.new_ids = self.new_ids, []
        return out

    def stop_polling(self):
        self._stop.set()

    def preview_file(self, e):
        pv = e.get('preview') or ''
        if not pv:
            return None
        if not pv.startswith(('http://', 'https://', 'file://')):          # a path inside the app folder
            p = pv if os.path.isabs(pv) else os.path.join(paths.GAME, pv)
            return p if os.path.exists(p) else None
        key = hashlib.sha1(pv.encode()).hexdigest()[:16]
        dest = os.path.join(PREVIEWS, e['id'] + '_' + key + '.png')
        if os.path.exists(dest):
            return dest
        self._fetch_preview(e['id'], pv, dest)
        return None

    def _fetch_preview(self, cid, url, dest):
        tag = ('pv', cid)
        if tag in self.jobs:
            return
        self.jobs[tag] = {'state': 'downloading'}

        def work():
            try:
                tmp = dest + '.dl'
                fetch(url, tmp, timeout=15)
                if os.path.getsize(tmp) > MAX_PREVIEW:
                    raise PackageError('preview too large')
                from PIL import Image
                im = Image.open(tmp); im.load()
                im = im.convert('RGBA'); im.thumbnail((640, 640))
                im.save(dest, 'PNG'); os.remove(tmp)
                self.version += 1
            except Exception:
                pass
            finally:
                self.jobs.pop(tag, None)
        threading.Thread(target=work, daemon=True).start()

    # -- install / update
    def job(self, cid):
        return self.jobs.get(cid)

    def busy(self):
        return any(isinstance(k, str) and v.get('state') in ('downloading', 'installing') for k, v in self.jobs.items())

    def install(self, cid):
        entry = next((e for e in self.entries() if e['id'] == cid), None)
        if entry is None or not entry.get('download'):
            self.jobs[cid] = {'state': 'error', 'done': 0, 'total': 0, 'message': 'no download is listed for this package'}
            return
        if self.busy():
            return
        ev = threading.Event()
        self.cancels[cid] = ev
        self.jobs[cid] = {'state': 'downloading', 'done': 0, 'total': entry['size'], 'message': 'Starting...'}

        def work():
            try:
                self._install(entry, ev)
                self._get_assets(cid, ev)
                self.jobs[cid] = {'state': 'done', 'done': 1, 'total': 1, 'message': 'Installed'}
            except Cancelled as e:
                self.jobs[cid] = {'state': 'cancelled', 'done': 0, 'total': 0, 'message': str(e)}
            except PackageError as e:
                self.jobs[cid] = {'state': 'error', 'done': 0, 'total': 0, 'message': str(e)}
            except Exception as e:                                       # never leave a card stuck on "downloading"
                self.jobs[cid] = {'state': 'error', 'done': 0, 'total': 0, 'message': 'unexpected: %s' % e}
            finally:
                shutil.rmtree(os.path.join(STAGE, cid), ignore_errors=True)
                self.version += 1
        threading.Thread(target=work, daemon=True).start()

    def _get_assets(self, cid, ev):
        """Download the files the character's json lists (art, rig, voice, music); PackageError when some could not come."""
        from . import assets
        folder = os.path.join(paths.CHARACTERS, cid)
        st = assets.status(folder)
        if st and st['manual_files']:                       # files that come out of an archive the user gets from the shop
            arch = assets.find_archive(st['manual'])
            if arch:
                try:
                    rep = assets.import_archive(folder, arch)
                    if rep['failed']:
                        raise PackageError('%d files in %s did not match (%s)' % (len(rep['failed']), os.path.basename(arch), rep['failed'][0][1]))
                except PackageError:
                    raise
                st = assets.status(folder)
            if st['manual_files']:
                m = st['manual']
                raise PackageError('Get %s from %s (free: use your own account there), then press Download again; it is picked up from Downloads.'
                                   % (m['archive'] or 'the archive', m['page'] or m['name']))
        if st is None or not st['missing']:
            if st and st['nolink']:
                raise PackageError('%d files have no download link yet: %s' % (st['nolink'], ', '.join(
                    e['path'] for e in st['files'] if e['state'] == 'nolink')[:120]))
            return

        def cb(info):
            self.jobs[cid] = {'state': 'downloading', 'done': info['done'], 'total': info['total'] or st['bytes'],
                              'message': 'Downloading files'}
        rep = assets.fetch(folder, cancel=ev, progress=cb)
        if rep['cancelled']:
            raise Cancelled('cancelled; what was downloaded is kept for next time')
        if rep['failed']:
            raise PackageError('%d files could not be downloaded (%s)' % (len(rep['failed']), rep['failed'][0][1][:90]))
        if rep['nolink']:
            raise PackageError('%d files have no download link yet' % len(rep['nolink']))

    def fetch_assets(self, cid):
        """Library > Download files: fetch what an installed character's json lists and is still missing."""
        if self.busy() or not self.is_installed(cid):
            return
        ev = threading.Event()
        self.cancels[cid] = ev
        self.jobs[cid] = {'state': 'downloading', 'done': 0, 'total': 0, 'message': 'Starting...'}

        def work():
            try:
                self._get_assets(cid, ev)
                self.jobs[cid] = {'state': 'done', 'done': 1, 'total': 1, 'message': 'Files ready'}
            except Cancelled as e:
                self.jobs[cid] = {'state': 'cancelled', 'done': 0, 'total': 0, 'message': str(e)}
            except PackageError as e:
                self.jobs[cid] = {'state': 'error', 'done': 0, 'total': 0, 'message': str(e)}
            except Exception as e:
                self.jobs[cid] = {'state': 'error', 'done': 0, 'total': 0, 'message': 'unexpected: %s' % e}
            finally:
                self.version += 1
        threading.Thread(target=work, daemon=True).start()

    def cancel(self, cid):
        ev = self.cancels.get(cid)
        if ev:
            ev.set()

    def _progress(self, cid, base, grand):
        def cb(done, total):
            self.jobs[cid] = {'state': 'downloading', 'done': base + done, 'total': grand or (base + total),
                              'message': 'Downloading'}
        return cb

    def _install(self, entry, ev):
        cid, dl = entry['id'], entry['download']
        stage = os.path.join(STAGE, cid)
        shutil.rmtree(stage, ignore_errors=True)
        os.makedirs(stage)
        grand = entry['size']
        if 'zip' in dl:
            z = dl['zip']
            zp = os.path.join(DL, cid + '.zip')
            fetch(z['url'], zp, z.get('sha256'), z.get('size'), ev, self._progress(cid, 0, grand))
            self.jobs[cid] = {'state': 'installing', 'done': grand, 'total': grand, 'message': 'Unpacking'}
            _extract_zip(zp, stage, ev)
            os.remove(zp)
        else:
            base = 0
            for f in dl.get('files', []):
                rel = clean_rel(f.get('path'))
                dest = os.path.join(stage, *rel.split('/'))
                fetch(f['url'], dest, f.get('sha256'), f.get('size'), ev, self._progress(cid, base, grand))
                base += int(f.get('size') or os.path.getsize(dest))
        self.jobs[cid] = {'state': 'installing', 'done': 1, 'total': 1, 'message': 'Checking'}
        self._finish(cid, stage, entry)

    def install_zip(self, zpath):
        """Sideload a package zip the user already has. Returns the id, or raises PackageError (synchronously)."""
        stage = os.path.join(STAGE, '_side')
        shutil.rmtree(stage, ignore_errors=True)
        os.makedirs(stage)
        try:
            _extract_zip(zpath, stage)
            cfg = _read_json(os.path.join(stage, 'character.json'), {}) or {}
            cid = str(cfg.get('id') or re.sub(r'[^a-z0-9_-]+', '_', os.path.splitext(os.path.basename(zpath))[0].lower())).strip('_')
            if not ID_RE.match(cid):
                raise PackageError('the package needs an "id" in character.json (letters, digits, - and _)')
            self._finish(cid, stage, {'id': cid, 'version': cfg.get('version', ''), 'kind': cfg.get('kind', '2d'),
                                      'author': cfg.get('author', '')}, source='file')
            self.version += 1
            return cid
        finally:
            shutil.rmtree(stage, ignore_errors=True)

    def _finish(self, cid, stage, entry, source='catalog'):
        validate(stage, cid)
        dest = os.path.join(paths.CHARACTERS, cid)
        if os.path.exists(dest) and not os.path.exists(os.path.join(dest, 'package.json')) and entry.get('bundled'):
            raise PackageError('"%s" ships with the app and cannot be replaced' % cid)
        _write_json(os.path.join(stage, 'package.json'), {
            'id': cid, 'version': str(entry.get('version', '')), 'kind': entry.get('kind', '2d'), 'author': entry.get('author', ''),
            'source': source, 'installed_at': int(time.time())})
        old = dest + '.old'
        shutil.rmtree(old, ignore_errors=True)
        if os.path.exists(dest):
            os.replace(dest, old)
        try:
            shutil.move(stage, dest)
        except OSError:
            if os.path.exists(old):
                os.replace(old, dest)
            raise PackageError('could not move the package into characters/')
        shutil.rmtree(old, ignore_errors=True)

    # -- remove
    def can_remove(self, cid, current_id):
        e = next((x for x in self.entries() if x['id'] == cid), None)
        if e is None or not e['installed']:
            return False, 'not installed'
        if e.get('bundled'):
            return False, 'ships with the app'
        if cid == current_id:
            return False, 'she is the character in use: switch to another first'
        for other in self.installed_ids():
            cfg = _read_json(os.path.join(paths.CHARACTERS, other, 'character.json'), {}) or {}
            if cfg.get('extends') == cid:
                return False, 'the outfit "%s" is built on it; remove that first' % other
        return True, ''

    def uninstall(self, cid, current_id):
        ok, why = self.can_remove(cid, current_id)
        if not ok:
            raise PackageError(why)
        shutil.rmtree(os.path.join(paths.CHARACTERS, cid))
        self.jobs.pop(cid, None)
        self.version += 1

    # -- share
    def export(self, cid, out_zip):
        """Zip an installed character (data files only) so it can be shared; returns {'sha256','size'} for a catalog entry."""
        root = os.path.join(paths.CHARACTERS, cid)
        with zipfile.ZipFile(out_zip, 'w', zipfile.ZIP_DEFLATED) as z:
            for base, _dirs, files in os.walk(root):
                for fn in sorted(files):
                    full = os.path.join(base, fn)
                    rel = os.path.relpath(full, root).replace(os.sep, '/')
                    if fn == 'package.json' or fn.endswith(('.part', '.tmp', '.bak')):
                        continue
                    clean_rel(rel)
                    z.write(full, rel)
        return {'sha256': _sha256(out_zip), 'size': os.path.getsize(out_zip)}
