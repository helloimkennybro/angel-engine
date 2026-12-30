"""Asset downloader: a character's json names its art, rig, voice and music; this fetches what is missing.

The Library only needs to host small json files. A character's `character.json` says where its assets are listed:

    "assets": "assets.json"                     a manifest next to it, or
    "assets": "https://cdn.example/yuuka.json"  a manifest on a CDN, or
    "assets": {"files": [...]}                  the manifest inline

Manifest:
    {"version": 1, "base_url": "https://cdn.example/yuuka/",         # optional: relative links resolve against it
     "license": "who owns the art, voice and music", "note": "shown before the download",
     "groups": {"voice": "Voice lines", "rig": "Spine rig"},         # optional labels, for a download picker
     "files": [{"path": "rig/Yuuka.skel", "url": "https://...",      # or "urls": [mirror 1, mirror 2, ...]: tried in order
                "sha256": "...", "size": 391554, "group": "rig"}]}   # sha1 is accepted too (wikis give sha1)

A shop that must not be mirrored (BOOTH, Gumroad ... a free model whose licence gives no redistribution right) is described with a
`manual` source instead of links. The user downloads the archive from the shop with their own account; the engine finds it in
Downloads (or takes it from Add file), checks every file's sha256 and unpacks only the files the manifest lists. No account
details ever pass through the engine:

    "manual": {"name": "BOOTH (free, with your own account)", "page": "https://booth.pm/en/items/123456",
               "archive": "11月椿.zip", "note": "Credit: shibutani"}
    "files": [{"path": "rig/x.moc3", "from": "x/x.moc3", "sha256": "...", "size": 6469824}]      # "from" = the path in the zip

A file with no link yet is reported ("no link"), never an error for the others. Everything is checked before it is kept:
https only (also for every redirect), data file types only, paths that stay inside the character's folder, the sha256 / sha1
and size when the manifest gives them. A downloaded file is only moved into place when it is complete and correct; a stopped
download resumes (Range) from `<file>.part`. Files that are already there and correct are skipped, so running it again is cheap.
Stdlib only."""
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from engine import paths
from engine.pkgmgr import (CHUNK, Cancelled, PackageError, _check_url, _ctx, clean_rel, fmt_size)

UA = 'AngelEngine-AssetDownloader/1'
MAX_FILES = 20000
MAX_FILE = 1536 << 20                   # 1.5 GiB for one file
MAX_TOTAL = 6 << 30                     # 6 GiB for one character
MAX_MANIFEST = 8 << 20
HEX = {40: 'sha1', 64: 'sha256'}


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """A CDN may redirect; the new address has to pass the same https-only rule as the first one."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(urllib.parse.urljoin(req.full_url, newurl))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener():
    return urllib.request.build_opener(_SafeRedirect, urllib.request.HTTPSHandler(context=_ctx()))


def _hash_file(path, algo):
    """algo 'gitsha1': git's blob id (sha1 of "blob <size>\\0" + the bytes), which Hugging Face gives for its small, non-LFS files."""
    if algo == 'gitsha1':
        h = hashlib.sha1(b'blob %d\0' % os.path.getsize(path))
    else:
        h = hashlib.new(algo)
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------------------------------------------------ manifest

def _read(url_or_path, base_dir=None, timeout=20):
    """(parsed json, absolute link or None): a manifest from a link (https) or a file inside the character's folder."""
    if re.match(r'^[a-z][a-z0-9+.-]*://', url_or_path or '', re.I):
        _check_url(url_or_path)
        req = urllib.request.Request(url_or_path, headers={'User-Agent': UA, 'Accept': 'application/json'})
        try:
            with _opener().open(req, timeout=timeout) as resp:
                raw = resp.read(MAX_MANIFEST + 1)
        except (urllib.error.URLError, OSError) as e:
            raise PackageError('could not fetch the asset list: %s' % getattr(e, 'reason', e))
        if len(raw) > MAX_MANIFEST:
            raise PackageError('the asset list is too large')
        link = url_or_path
    else:
        rel = clean_rel(url_or_path)
        try:
            with open(os.path.join(base_dir, *rel.split('/')), 'rb') as f:
                raw = f.read(MAX_MANIFEST + 1)
        except OSError:
            raise PackageError('the asset list "%s" is missing' % url_or_path)
        link = None
    try:
        return json.loads(raw.decode('utf-8')), link
    except ValueError:
        raise PackageError('the asset list is not valid json')


def _hex(v, n):
    v = str(v or '').strip().lower()
    if v and not re.fullmatch(r'[0-9a-f]{%d}' % n, v):
        raise PackageError('bad checksum in the asset list: %r' % v)
    return v


def normalize(manifest, link=None):
    """A manifest checked and cleaned: [entries] with safe paths and absolute https links. Raises PackageError."""
    if not isinstance(manifest, dict) or not isinstance(manifest.get('files'), list):
        raise PackageError('the asset list needs a "files" list')
    base = manifest.get('base_url') or link or ''
    if manifest.get('base_url') and link:
        base = urllib.parse.urljoin(link, manifest['base_url'])
    if len(manifest['files']) > MAX_FILES:
        raise PackageError('too many files in the asset list')
    seen, files, total = set(), [], 0
    for e in manifest['files']:
        if not isinstance(e, dict):
            raise PackageError('a file entry in the asset list is not an object')
        rel = clean_rel(e.get('path'))
        if rel in seen:
            raise PackageError('"%s" is listed twice' % rel)
        seen.add(rel)
        raw_urls = e.get('urls') if isinstance(e.get('urls'), list) else ([e['url']] if e.get('url') else [])
        urls = []
        for u in raw_urls:
            if not isinstance(u, str) or not u:
                continue
            absolute = urllib.parse.urljoin(base, u) if base else u
            urls.append(_check_url(absolute))
        size = int(e.get('size') or 0)
        if size < 0 or size > MAX_FILE:
            raise PackageError('"%s" has an unreasonable size' % rel)
        total += size
        digests = {a: _hex(e.get(a), n) for n, a in HEX.items() if e.get(a)}
        files.append({'path': rel, 'urls': urls, 'size': size, 'hashes': digests, 'group': str(e.get('group') or ''),
                      'from': str(e.get('from') or '')})
    if total > MAX_TOTAL:
        raise PackageError('the asset list is larger than %s' % fmt_size(MAX_TOTAL))
    return files


def load(char_dir, timeout=20):
    """The character's manifest as {'files': [...], 'license', 'note', 'groups', 'link'}, or None when it names none."""
    try:
        with open(os.path.join(char_dir, 'character.json'), encoding='utf-8') as f:
            ref = (json.load(f) or {}).get('assets')
    except (OSError, ValueError):
        return None
    if not ref:
        return None
    if isinstance(ref, dict):
        manifest, link = ref, None
    elif isinstance(ref, str):
        manifest, link = _read(ref, char_dir, timeout)
    else:
        raise PackageError('"assets" in character.json is neither a path, a link nor a list')
    files = normalize(manifest, link)
    groups = manifest.get('groups') if isinstance(manifest.get('groups'), dict) else {}
    manual = manifest.get('manual') if isinstance(manifest.get('manual'), dict) else None
    if manual:
        page = _check_url(str(manual.get('page') or '')) if manual.get('page') else ''
        archive = os.path.basename(str(manual.get('archive') or '').replace('\\', '/'))
        manual = {'name': str(manual.get('name') or 'the shop'), 'page': page, 'archive': archive, 'note': str(manual.get('note') or '')}
    return {'files': files, 'license': str(manifest.get('license') or ''), 'note': str(manifest.get('note') or ''),
            'groups': {str(k): str(v) for k, v in groups.items()}, 'link': link, 'manual': manual}


# -------------------------------------------------------------------------------------------------------------- status

_HASHED = {}                            # (path, mtime, size, algo) -> digest: the Library lists characters often


def _have(dest, e):
    """True when dest is there and is what the manifest says (hash, else size, else just present)."""
    if os.path.islink(dest) or not os.path.isfile(dest):
        return False
    if e['hashes']:
        algo = 'sha256' if 'sha256' in e['hashes'] else 'sha1'
        st = os.stat(dest)
        key = (dest, st.st_mtime_ns, st.st_size, algo)
        if key not in _HASHED:
            _HASHED[key] = _hash_file(dest, algo)
        return _HASHED[key] == e['hashes'][algo]
    return not e['size'] or os.path.getsize(dest) == e['size']


def status(char_dir, groups=None, manifest=None):
    """What a download would do: None if the character names no assets, else
    {'files': [entry + 'state' ok|missing|nolink], 'missing': n, 'nolink': n, 'bytes': bytes to fetch, 'hosts': [...], ...}."""
    m = manifest or load(char_dir)
    if m is None:
        return None
    out, need, hosts = [], 0, []
    for e in m['files']:
        if groups and e['group'] not in groups:
            continue
        dest = os.path.join(char_dir, *e['path'].split('/'))
        if _have(dest, e):
            state = 'ok'
        elif not e['urls'] and e['from'] and m.get('manual'):
            state = 'manual'                                  # comes out of the archive the user gets from the shop
            need += e['size']
        elif not e['urls']:
            state = 'nolink'
        else:
            state = 'missing'
            need += e['size']
            for u in e['urls'][:1]:
                h = urllib.parse.urlparse(u).netloc
                if h and h not in hosts:
                    hosts.append(h)
        out.append(dict(e, state=state))
    return {'files': out, 'missing': sum(1 for e in out if e['state'] == 'missing'),
            'nolink': sum(1 for e in out if e['state'] == 'nolink'), 'ok': sum(1 for e in out if e['state'] == 'ok'),
            'manual_files': sum(1 for e in out if e['state'] == 'manual'), 'manual': m.get('manual'),
            'bytes': need, 'hosts': hosts, 'license': m['license'], 'note': m['note'], 'groups': m['groups'], 'link': m['link']}


def info(cid):
    """For a Library card: None when characters/<cid> names no assets or has all of them, else
    {'missing', 'nolink', 'bytes', 'hosts', 'license'} (what is still needed)."""
    try:
        s = status(os.path.join(paths.CHARACTERS, cid))
    except PackageError:
        return None
    if s is None or not (s['missing'] or s['nolink'] or s['manual_files']):
        return None
    return {k: s[k] for k in ('missing', 'nolink', 'bytes', 'hosts', 'license', 'manual_files', 'manual')}


def missing(cid):
    """Number of files characters/<cid> still needs (0 when complete or when it names no assets)."""
    try:
        s = status(os.path.join(paths.CHARACTERS, cid))
    except PackageError:
        return 0
    return (s['missing'] + s['nolink'] + s['manual_files']) if s else 0


# ------------------------------------------------------------------------------------------------------------ download

class _Mismatch(PackageError):
    pass


def _get(url, dest, e, cancel, tick, timeout, opener):
    """One attempt at one link: stream into dest.part (resuming it), verify, move into place."""
    part = dest + '.part'
    limit = e.get('max') or MAX_FILE                      # (a model file may be larger than a character's file ever is)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    have = os.path.getsize(part) if os.path.isfile(part) else 0
    if have and e['size'] and have > e['size']:
        os.remove(part)
        have = 0
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Encoding': 'identity'})
    if have:
        req.add_header('Range', 'bytes=%d-' % have)
    try:
        resp = opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as err:
        if err.code == 416 and have:                      # the partial file already is everything: verify it below
            resp = None
        else:
            raise
    if resp is not None:
        with resp:
            if have and getattr(resp, 'status', 200) != 206:        # the server ignored Range: start again
                have = 0
            length = int(resp.headers.get('Content-Length') or 0)
            if (have + length if have else length) > limit:
                raise PackageError('"%s" is larger than allowed' % e['path'])
            with open(part, 'ab' if have else 'wb') as f:
                got = have
                while True:
                    if cancel is not None and cancel.is_set():
                        raise Cancelled('cancelled; what arrived is kept for next time')
                    buf = resp.read(CHUNK)
                    if not buf:
                        break
                    f.write(buf)
                    got += len(buf)
                    tick(len(buf))
                    if got > limit:
                        raise PackageError('"%s" is larger than allowed' % e['path'])
    size = os.path.getsize(part)
    if e.get('resume') and size < e['size']:              # a big file and the connection dropped: go on from here
        raise ConnectionError('the connection closed early')
    if e['size'] and size != e['size']:
        os.remove(part) if size > e['size'] else None       # too long is wrong; too short may be resumable (kept)
        raise _Mismatch('"%s" is the wrong size (%d, expected %d)' % (e['path'], size, e['size']))
    for algo, digest in e['hashes'].items():
        if _hash_file(part, algo) != digest:
            os.remove(part)
            raise _Mismatch('"%s" does not match its checksum (damaged, or it was changed)' % e['path'])
    os.replace(part, dest)


def _one(char_dir, e, cancel, tick, timeout, retries, opener):
    dest = os.path.join(char_dir, *e['path'].split('/'))
    real = os.path.realpath(os.path.dirname(dest))
    if not (real + os.sep).startswith(os.path.realpath(char_dir) + os.sep):
        raise PackageError('"%s" would land outside the character folder' % e['path'])
    last = None
    for url in e['urls']:
        for attempt in range(retries):
            try:
                _get(url, dest, e, cancel, tick, timeout, opener)
                return urllib.parse.urlparse(url).netloc
            except Cancelled:
                raise
            except urllib.error.HTTPError as err:
                last = 'HTTP %d from %s' % (err.code, urllib.parse.urlparse(url).netloc)
                if err.code in (403, 404, 410, 451):            # this link will not work: next mirror
                    break
                if err.code == 429:
                    time.sleep(min(10, 2 * (attempt + 1)))
            except _Mismatch as err:
                last = str(err)
                if attempt:                                     # a clean second try also failed: next mirror
                    break
            except (urllib.error.URLError, OSError, TimeoutError) as err:
                last = 'could not reach %s: %s' % (urllib.parse.urlparse(url).netloc, getattr(err, 'reason', err))
                time.sleep(min(10, 0.5 * (attempt + 1)))
    raise PackageError(last or 'no working link')


def fetch(char_dir, groups=None, workers=3, cancel=None, progress=None, timeout=25, retries=3, manifest=None):
    """Download every missing file of a character. progress(info) gets {'file', 'files_done', 'files_total', 'done', 'total'}.
    Returns {'ok': [paths], 'skipped': n, 'failed': [(path, why)], 'nolink': [paths], 'cancelled': bool}. Never raises for one bad file."""
    st = status(char_dir, groups, manifest)
    if st is None:
        return {'ok': [], 'skipped': 0, 'failed': [], 'nolink': [], 'cancelled': False}
    todo = [e for e in st['files'] if e['state'] == 'missing']
    report = {'ok': [], 'skipped': st['ok'], 'failed': [], 'nolink': [e['path'] for e in st['files'] if e['state'] == 'nolink'],
              'cancelled': False}
    lock = threading.Lock()
    counter = {'bytes': 0, 'files': 0}
    total = sum(e['size'] for e in todo)
    opener = _opener()

    def tick(n):
        with lock:
            counter['bytes'] += n
            done = counter['bytes']
        if progress:
            progress({'file': None, 'files_done': counter['files'], 'files_total': len(todo), 'done': done, 'total': total})

    def work(e):
        try:
            _one(char_dir, e, cancel, tick, timeout, retries, opener)
            with lock:
                counter['files'] += 1
                report['ok'].append(e['path'])
        except Cancelled:
            report['cancelled'] = True
        except PackageError as err:
            report['failed'].append((e['path'], str(err)))
        except Exception as err:                                 # never let one file stop the others
            report['failed'].append((e['path'], '%s: %s' % (type(err).__name__, err)))
        if progress:
            progress({'file': e['path'], 'files_done': counter['files'], 'files_total': len(todo),
                      'done': counter['bytes'], 'total': total})

    with ThreadPoolExecutor(max_workers=max(1, int(workers))) as pool:
        list(pool.map(work, todo))
    return report


# ------------------------------------------------------------------------------------------------------ manual archive

def _member_names(zf):
    """{decoded name: ZipInfo}. A zip made on a Chinese or Japanese system often stores GBK / Shift-JIS names without the utf-8
    flag; Python then reads them as cp437 (mojibake). Try the real encodings so the manifest can name files normally."""
    out = {}
    for info in zf.infolist():
        if info.is_dir():
            continue
        name = info.filename
        if not info.flag_bits & 0x800:
            raw = name.encode('cp437', 'replace')
            for enc in ('utf-8', 'gbk', 'shift_jis'):
                try:
                    name = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
        out[name.replace('\\', '/')] = info
    return out


def find_archive(manual, extra_dirs=()):
    """The newest file named like manual['archive'] in Downloads (also "name (1).zip") or the extra folders; None if absent."""
    if not manual or not manual.get('archive'):
        return None
    stem, ext = os.path.splitext(manual['archive'])
    pat = re.compile(r'^%s( \(\d+\))?%s$' % (re.escape(stem), re.escape(ext)), re.I)
    best, when = None, 0.0
    for d in (os.path.join(os.path.expanduser('~'), 'Downloads'), os.path.join(os.path.expanduser('~'), 'Desktop'), *extra_dirs):
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            f = os.path.join(d, n)
            if pat.match(n) and os.path.isfile(f) and os.path.getmtime(f) > when:
                best, when = f, os.path.getmtime(f)
    return best


def import_archive(char_dir, archive_path, manifest=None, only_missing=True):
    """Unpack the files the manifest lists from the zip the user got from the shop. Every file is checked against its sha256 / sha1 /
    size before it is kept; nothing else in the zip is touched. Returns {'ok': [paths], 'failed': [(path, why)], 'absent': [paths]}.
    Raises PackageError when the zip is not a zip at all or lists none of the character's files."""
    import zipfile
    m = manifest or load(char_dir)
    if m is None:
        raise PackageError('this character names no asset files')
    wanted = [e for e in m['files'] if e['from']]
    if not wanted:
        raise PackageError('this character takes no files from an archive')
    try:
        zf = zipfile.ZipFile(archive_path)
    except (zipfile.BadZipFile, OSError) as err:
        raise PackageError('not a zip file: %s' % err)
    rep = {'ok': [], 'failed': [], 'absent': []}
    with zf:
        members = _member_names(zf)
        by_hash = {}
        for name, info in members.items():                         # a renamed folder in a newer zip still matches by content
            by_hash.setdefault(info.file_size, []).append((name, info))
        total = 0
        for e in wanted:
            dest = os.path.join(char_dir, *e['path'].split('/'))
            if only_missing and _have(dest, e):
                continue
            real = os.path.realpath(os.path.dirname(dest))
            if not (real + os.sep).startswith(os.path.realpath(char_dir) + os.sep):
                rep['failed'].append((e['path'], 'would land outside the character folder'))
                continue
            info = members.get(e['from'].replace('\\', '/'))
            cands = [info] if info is not None else [i for _n, i in by_hash.get(e['size'], [])] if e['size'] else []
            done = False
            for info in cands:
                if info.file_size > MAX_FILE or total + info.file_size > MAX_TOTAL:
                    rep['failed'].append((e['path'], 'too large'))
                    done = True
                    break
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                tmp = dest + '.part'
                h = {a: hashlib.new(a) for a in e['hashes']}
                with zf.open(info) as src, open(tmp, 'wb') as out:
                    for chunk in iter(lambda: src.read(CHUNK), b''):
                        out.write(chunk)
                        for x in h.values():
                            x.update(chunk)
                if all(h[a].hexdigest() == e['hashes'][a] for a in h) and (not e['size'] or os.path.getsize(tmp) == e['size']):
                    os.replace(tmp, dest)
                    rep['ok'].append(e['path'])
                    total += info.file_size
                    done = True
                    break
                os.remove(tmp)
            if not done:
                rep['absent' if not cands else 'failed'].append(e['path'] if not cands else (e['path'], 'does not match the expected file'))
    if not rep['ok'] and not rep['failed'] and rep['absent'] and len(rep['absent']) == len(wanted):
        raise PackageError('this zip does not contain the files this character needs')
    return rep
