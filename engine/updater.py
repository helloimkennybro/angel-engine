"""App updater: looks for a newer Angel Engine release in ITS OWN repository (not the character library) and updates by delta.

A release (a GitHub release tagged vX.Y.Z) carries one asset, `manifest.json`, made by tools/make_release_manifest.py:
    {"version": "0.2.0", "files": {"engine/app/ui.py": {"sha256": "...", "size": 123}, ...}, "delete": ["engine/old.py"]}
The updater hashes the files it already has, and downloads ONLY those whose hash differs (or that are new) from the tag's own
source tree (raw.githubusercontent.com/<repo>/<tag>/<path>). Every file is checked against the manifest's sha256 before anything
is touched, the originals are kept in data/update/backup/<old version>, and the swap is one atomic rename per file, so a failed or
half-finished update leaves the old version running; `rollback()` puts the backup back.

What an update may touch: engine/, run.py, docs/ and assets/ only. Never data/, characters/, models/ (the user's own files),
and never a path that climbs out of the install folder. A read-only install (a signed .app bundle) is not changed in place: the
updater says a new build is available and where to get it.

Settings: data/update.json  {"repo": "owner/name", "auto": true, "beta": false}. The repo defaults to DEFAULT_REPO;
nothing is sent anywhere while it is empty. The only request is a plain GET (the user-agent names the app and version, nothing else).
"""
import hashlib
import json
import os
import re
import shutil
import threading
import time
import urllib.request

from engine import paths
from engine.version import VERSION

ALLOWED = ('engine/', 'run.py', 'docs/', 'assets/')
FORBIDDEN = ('engine/models/', 'data/', 'characters/', 'models/')
CONFIG = os.path.join(paths.DATA, 'update.json')
DEFAULT_REPO = 'helloimkennybro/angel-engine'          # where releases are looked for unless data/update.json names another
WORK = os.path.join(paths.DATA, 'update')
API = 'https://api.github.com'
RAW = 'https://raw.githubusercontent.com'
CHECK_EVERY_S = 6 * 3600
MAX_MANIFEST = 8 * 1024 * 1024
MAX_FILE = 64 * 1024 * 1024


def parse_version(text):
    """(major, minor, patch, release-flag, prerelease number) from 'v1.2.3' / '1.2.3-beta.1'; None if it is not a version."""
    m = re.match(r'^\s*v?(\d+)\.(\d+)(?:\.(\d+))?(?:[-+]([0-9A-Za-z.\-]+))?\s*$', str(text or ''))
    if not m:
        return None
    pre = re.findall(r'\d+', m.group(4) or '')                                                     # 1.2.3-alpha.2 sorts after -alpha.1, both before 1.2.3
    return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0), 0 if m.group(4) else 1, int(pre[-1]) if pre else 0


def is_newer(candidate, current=VERSION):
    a, b = parse_version(candidate), parse_version(current)
    return bool(a and b and a > b)


def safe_path(rel):
    """The relative path if an update may write it, else None (an absolute path, '..', a backslash, or a user-data folder)."""
    if not isinstance(rel, str) or not rel or rel.startswith('/') or '\\' in rel or '\x00' in rel:
        return None
    parts = rel.split('/')
    if any(p in ('', '.', '..') for p in parts):
        return None
    if not (rel == 'run.py' or rel.startswith(ALLOWED)):
        return None
    if rel.startswith(FORBIDDEN):
        return None
    return rel


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def load_config():
    cfg = {'repo': DEFAULT_REPO, 'auto': True, 'beta': True}       # (every release is a pre-release during the alpha: 'latest' would not see them)
    try:
        with open(CONFIG, encoding='utf-8') as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            cfg.update({k: raw[k] for k in cfg if k in raw})
    except (OSError, ValueError):
        pass
    cfg['repo'] = cfg['repo'] if re.match(r'^[\w.\-]+/[\w.\-]+$', str(cfg['repo'] or '')) else ''
    return cfg


def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    tmp = CONFIG + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, CONFIG)


class Updater:
    """state: idle / checking / uptodate / available / downloading / ready (restart to use it) / manual / error / off."""

    def __init__(self, root=None, api=None, raw=None, version=VERSION):
        self.root = root or paths.GAME
        self.api, self.raw, self.version = api or API, raw or RAW, version
        self.state, self.message = 'idle', ''
        self.latest = None                            # {'version', 'tag', 'notes', 'manifest'}
        self.delta = []                               # [(path, size)] of what an update would download
        self.progress = (0, 0)
        self.last_check = 0.0
        self._lock = threading.Lock()
        self._busy = False

    # ---- network ------------------------------------------------------------------------------------------------
    def _get(self, url, limit):
        req = urllib.request.Request(url, headers={'User-Agent': 'AngelEngine-Updater/' + self.version, 'Accept': '*/*'})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read(limit + 1)
        if len(data) > limit:
            raise ValueError('the download is larger than expected')
        return data

    def writable(self):
        probe = os.path.join(self.root, 'engine')
        return os.path.isdir(probe) and os.access(probe, os.W_OK) and os.access(self.root, os.W_OK) and not paths.HOME

    # ---- check --------------------------------------------------------------------------------------------------
    def check(self):
        """Look for a newer release and work out the delta. Blocking; the UI runs it on a thread (check_async)."""
        cfg = load_config()
        if not cfg['repo']:
            self.state, self.message = 'off', 'No update source is set yet (data/update.json).'
            return self.state
        self.state, self.message = 'checking', 'Looking for updates...'
        try:
            if cfg['beta']:
                releases = json.loads(self._get('%s/repos/%s/releases?per_page=10' % (self.api, cfg['repo']), 2 << 20))
                release = next((r for r in releases if not r.get('draft')), None)
            else:
                release = json.loads(self._get('%s/repos/%s/releases/latest' % (self.api, cfg['repo']), 2 << 20))
            if not release:
                self.state, self.message = 'uptodate', 'No release yet.'
                return self.state
            tag = str(release.get('tag_name') or '')
            self.last_check = time.time()
            if not parse_version(tag) or not is_newer(tag, self.version):
                self.state, self.message, self.latest, self.delta = 'uptodate', 'You are up to date (%s).' % self.version, None, []
                return self.state
            if not self.writable():                   # an installed app is replaced by the new installer, never file by file
                self.latest = {'version': str(tag).lstrip('v'), 'tag': tag, 'notes': str(release.get('body') or '')[:2000],
                               'manifest': None, 'page': str(release.get('html_url') or '')}
                self.delta, self.state = [], 'manual'
                self.message = 'Angel Engine %s is out. Download the new installer from the release page.' % self.latest['version']
                return self.state
            asset = next((a for a in release.get('assets', []) if a.get('name') == 'manifest.json'), None)
            if not asset or not str(asset.get('browser_download_url', '')).startswith('http'):
                raise ValueError('the release has no manifest.json')
            manifest = json.loads(self._get(asset['browser_download_url'], MAX_MANIFEST))
            files = manifest.get('files')
            if not isinstance(files, dict) or manifest.get('version') and parse_version(manifest['version']) != parse_version(tag):
                raise ValueError('the release manifest does not match its tag')
            delta = []
            for rel, info in sorted(files.items()):
                if safe_path(rel) is None:
                    raise ValueError('the manifest names a path an update may not write: ' + rel[:80])
                if not isinstance(info, dict) or not re.fullmatch(r'[0-9a-f]{64}', str(info.get('sha256', ''))):
                    raise ValueError('the manifest has a bad hash for ' + rel[:80])
                local = os.path.join(self.root, rel)
                if not os.path.isfile(local) or sha256_file(local) != info['sha256']:
                    delta.append((rel, int(info.get('size') or 0)))
            self.latest = {'version': str(tag).lstrip('v'), 'tag': tag, 'notes': str(release.get('body') or '')[:2000],
                           'manifest': manifest, 'page': str(release.get('html_url') or '')}
            self.delta = delta
            total = sum(s for _, s in delta)
            self.state = 'available'
            self.message = 'Version %s is out: %d file(s), %.1f MB.' % (self.latest['version'], len(delta), total / 1e6)
        except Exception as exc:
            self.state, self.message = 'error', 'Could not check for updates: %s' % (str(exc)[:140],)
        return self.state

    def check_async(self):
        with self._lock:
            if self._busy:
                return False
            self._busy = True

        def run():
            try:
                self.check()
            finally:
                self._busy = False
        threading.Thread(target=run, name='updater-check', daemon=True).start()
        return True

    def due(self):
        cfg = load_config()
        return bool(cfg['repo'] and cfg['auto'] and not self._busy and time.time() - self.last_check > CHECK_EVERY_S)

    # ---- apply --------------------------------------------------------------------------------------------------
    def apply(self):
        """Download the delta, verify every file, back up what it replaces, then swap. Blocking (apply_async)."""
        if self.state != 'available' or not self.latest:
            return False
        cfg = load_config()
        manifest, tag = self.latest['manifest'], self.latest['tag']
        files = manifest['files']
        stage = os.path.join(WORK, 'staging', tag)
        backup = os.path.join(WORK, 'backup', self.version)
        try:
            self.state, self.message = 'downloading', 'Downloading the update...'
            shutil.rmtree(stage, ignore_errors=True)
            os.makedirs(stage, exist_ok=True)
            self.progress = (0, len(self.delta))
            for n, (rel, _) in enumerate(self.delta, 1):
                url = '%s/%s/%s/%s' % (self.raw, cfg['repo'], tag, rel)
                data = self._get(url, MAX_FILE)
                if hashlib.sha256(data).hexdigest() != files[rel]['sha256']:
                    raise ValueError('%s does not match the release (nothing was changed)' % rel)
                dest = os.path.join(stage, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, 'wb') as f:
                    f.write(data)
                self.progress = (n, len(self.delta))
            for rel in manifest.get('delete', []) or []:
                if safe_path(rel) is None:
                    raise ValueError('the release asks to delete a path an update may not touch: ' + str(rel)[:80])
            # everything is downloaded and verified: only now touch the install
            shutil.rmtree(backup, ignore_errors=True)
            done = []
            try:
                for rel, _ in self.delta:
                    live = os.path.join(self.root, rel)
                    if os.path.isfile(live):
                        keep = os.path.join(backup, rel)
                        os.makedirs(os.path.dirname(keep), exist_ok=True)
                        shutil.copy2(live, keep)
                    os.makedirs(os.path.dirname(live), exist_ok=True)
                    os.replace(os.path.join(stage, rel), live)
                    done.append(rel)
                for rel in manifest.get('delete', []) or []:
                    live = os.path.join(self.root, rel)
                    if os.path.isfile(live):
                        keep = os.path.join(backup, rel)
                        os.makedirs(os.path.dirname(keep), exist_ok=True)
                        shutil.copy2(live, keep)
                        os.remove(live)
                        done.append(rel)
            except Exception:
                self._restore(backup, done)
                raise
            with open(os.path.join(backup, 'update.json'), 'w', encoding='utf-8') as f:
                json.dump({'from': self.version, 'to': self.latest['version'], 'files': done}, f)
            shutil.rmtree(stage, ignore_errors=True)
            self.state = 'ready'
            self.message = 'Updated to %s (%d file(s)). Restart Angel Engine to use it.' % (self.latest['version'], len(done))
            return True
        except Exception as exc:
            shutil.rmtree(stage, ignore_errors=True)
            self.state, self.message = 'error', 'The update did not install and nothing was changed: %s' % (str(exc)[:140],)
            return False

    def apply_async(self):
        with self._lock:
            if self._busy or self.state != 'available':
                return False
            self._busy = True

        def run():
            try:
                self.apply()
            finally:
                self._busy = False
        threading.Thread(target=run, name='updater-apply', daemon=True).start()
        return True

    # ---- undo ---------------------------------------------------------------------------------------------------
    def _restore(self, backup, done):
        for rel in done:
            keep = os.path.join(backup, rel)
            live = os.path.join(self.root, rel)
            if os.path.isfile(keep):
                os.makedirs(os.path.dirname(live), exist_ok=True)
                shutil.copy2(keep, live)
            elif os.path.isfile(live):
                os.remove(live)                       # a file the update added: gone again

    def rollback(self):
        """Put the previous version's files back (from data/update/backup/<version>). Returns the number restored."""
        base = os.path.join(WORK, 'backup')
        if not os.path.isdir(base):
            return 0
        names = sorted(os.listdir(base), key=lambda n: parse_version(n) or (0, 0, 0, 0, 0))
        if not names:
            return 0
        backup = os.path.join(base, names[-1])
        try:
            with open(os.path.join(backup, 'update.json'), encoding='utf-8') as f:
                meta = json.load(f)
        except (OSError, ValueError):
            return 0
        files = [r for r in meta.get('files', []) if safe_path(r)]
        self._restore(backup, files)
        shutil.rmtree(backup, ignore_errors=True)
        self.state, self.message = 'idle', 'Went back to %s. Restart Angel Engine.' % meta.get('from', 'the previous version')
        return len(files)
