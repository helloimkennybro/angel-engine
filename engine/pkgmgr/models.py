"""Model downloader: the AI models a fresh install needs (her voice, her brain, the subtitle translator).

engine/model_packs.json (made by tools/make_model_packs.py) lists every file with its address at one pinned version, its size and
its sha256. This picks the packs for this computer and downloads what is missing, with the same checks as a character's files
(engine/pkgmgr/assets.py): https only, resumable, and a file is only moved into place when it is complete and its sha256 matches.
So a file that is there is a file that was checked, and looking at what is missing costs nothing. Stdlib only."""
import json
import os
import platform
import shutil
import sys
import urllib.parse

from engine import paths
from engine.pkgmgr import Cancelled, PackageError, assets, fmt_size

LIST = os.path.join(paths.ENGINE, 'model_packs.json')
PARTS = ('voice', 'brain', 'subtitles')
SPARE_BYTES = 1 << 30                    # leave this much of the disk free


def here():
    """This computer's name in the list's "platforms"."""
    if sys.platform == 'darwin':
        return 'macos-arm64' if platform.machine() == 'arm64' else 'macos-x86_64'
    return 'windows' if sys.platform == 'win32' else 'linux'


def folder(pack):
    base = paths.MODELS if pack['root'] == 'engine' else paths.LLM_MODELS
    return os.path.join(base, *pack['folder'].split('/'))


def packs(system=None, ram_gb=None):
    """The packs this computer uses."""
    system = system or here()
    if ram_gb is None:
        from engine.llm.platform import total_ram_gb
        ram_gb = total_ram_gb()
    ram_gb = ram_gb or 16.0                      # (unknown: the normal size)
    with open(LIST, encoding='utf-8') as f:
        listed = json.load(f)['packs']
    out = []
    for p in listed:
        low, high = p.get('ram_gb') or (0, 0)
        if system in p['platforms'] and ram_gb >= low and (not high or ram_gb < high):
            out.append(p)
    return out


def default_brain(system=None, ram_gb=None):
    """{'backend', 'repo_id', 'gguf_file'} of the brain a fresh install gets on this computer, or None."""
    for p in packs(system, ram_gb):
        if p['part'] == 'brain':
            gguf = next((f['path'] for f in p['files'] if f['path'].endswith('.gguf')), '')
            return {'backend': 'llamacpp' if gguf else 'mlx', 'repo_id': p['page'].split('huggingface.co/', 1)[1], 'gguf_file': gguf}
    return None


def missing_files(pack):
    root = folder(pack)
    return [f for f in pack['files'] if not os.path.isfile(os.path.join(root, *f['path'].split('/')))]


def _wanted(part):
    """The user's own choices count: with another model or an API chosen for the brain, the default one is not needed."""
    if part != 'brain':
        return True
    from engine.llm.config import load_config
    cfg, brain = load_config(), default_brain()
    return cfg.get('provider') == 'local' and not cfg.get('local_path') and bool(brain) and cfg.get('repo_id') == brain['repo_id']


def needs():
    """[(part, label, status)] of what this computer still misses; status has 'missing', 'bytes', 'hosts', 'license' like a character's."""
    out = []
    for part in PARTS:
        if not _wanted(part):
            continue
        mine = [(p, missing_files(p)) for p in packs() if p['part'] == part]
        files = [f for _p, fs in mine for f in fs]
        if files:
            out.append((part, next(p['label'] for p, fs in mine if fs), {
                'missing': len(files), 'bytes': sum(_left(p, f) for p, fs in mine for f in fs),
                'hosts': sorted({urllib.parse.urlparse(f['url']).netloc for f in files}),
                'license': ', '.join('%s (%s)' % (p['page'].split('huggingface.co/', 1)[1], p['license']) for p, fs in mine if fs)}))
    return out


def _left(pack, f):
    part = os.path.join(folder(pack), *f['path'].split('/')) + '.part'
    try:
        return max(0, f['size'] - os.path.getsize(part))
    except OSError:
        return f['size']


def disk_problem(need_bytes):
    """A sentence when the disk cannot hold need_bytes more, else ''."""
    path = paths.MODELS
    while path and not os.path.isdir(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    try:
        free = shutil.disk_usage(path).free
    except OSError:
        return ''
    if free >= need_bytes + SPARE_BYTES:
        return ''
    return 'Not enough disk space: %s is needed and %s is free.' % (fmt_size(need_bytes + SPARE_BYTES), fmt_size(free))


def fetch(part, cancel=None, progress=None, timeout=40, retries=20):
    """Download one part. progress(info) and the returned report look like assets.fetch's. One file at a time: they are big."""
    report = {'ok': [], 'skipped': 0, 'failed': [], 'nolink': [], 'cancelled': False}
    todo = [(p, f) for p in packs() if p['part'] == part for f in missing_files(p)]
    state = {'done': 0, 'files': 0}
    total = sum(_left(p, f) for p, f in todo)
    opener = assets._opener()

    def say(name=None):
        if progress:
            progress({'file': name, 'files_done': state['files'], 'files_total': len(todo), 'done': max(0, state['done']), 'total': total})

    def tick(n):
        state['done'] += n
        say()

    for pack, f in todo:
        entry = {'path': f['path'], 'urls': [f['url']], 'size': f['size'], 'hashes': {'sha256': f['sha256']}, 'max': f['size'], 'resume': True}
        root = folder(pack)
        try:
            os.makedirs(root, exist_ok=True)
            assets._one(root, entry, cancel, tick, timeout, retries, opener)
            state['files'] += 1
            report['ok'].append(f['path'])
        except Cancelled:
            report['cancelled'] = True
            break
        except PackageError as err:
            report['failed'].append((pack['folder'] + '/' + f['path'], str(err)))
        except Exception as err:                         # one file must not stop the others
            report['failed'].append((pack['folder'] + '/' + f['path'], '%s: %s' % (type(err).__name__, err)))
        say(f['path'])
    return report
