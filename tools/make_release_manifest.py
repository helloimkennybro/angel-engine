"""Make the update manifest for a release: python3 tools/make_release_manifest.py <version> > manifest.json
Attach it to the GitHub release (tagged v<version>) as an asset named manifest.json. The updater downloads only the files whose
hash differs from the ones a user already has, from the tag's own source tree. Lists the code an update may change (engine/,
run.py, docs/, assets/), never the user's data, characters or models."""
import hashlib
import json
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, GAME)
from engine.updater import safe_path

SKIP_DIRS = {'__pycache__', '.git', 'node_modules'}
SKIP_SUFFIX = ('.pyc', '.pyo', '.DS_Store', '.bin', '.safetensors', '.ogg', '.wav', '.mp3', '.skel', '.moc3')   # weights and rig/audio assets are never updated in place


def main():
    version = sys.argv[1].lstrip('v') if len(sys.argv) > 1 else ''
    if not version:
        raise SystemExit('usage: make_release_manifest.py <version>')
    files = {}
    for top in ('engine', 'docs', 'assets'):
        for base, dirs, names in os.walk(os.path.join(GAME, top)):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for name in names:
                path = os.path.join(base, name)
                rel = os.path.relpath(path, GAME).replace(os.sep, '/')
                if name.endswith(SKIP_SUFFIX) or safe_path(rel) is None:
                    continue
                h = hashlib.sha256()
                with open(path, 'rb') as f:
                    for block in iter(lambda: f.read(1 << 20), b''):
                        h.update(block)
                files[rel] = {'sha256': h.hexdigest(), 'size': os.path.getsize(path)}
    run = os.path.join(GAME, 'run.py')
    if os.path.isfile(run):
        files['run.py'] = {'sha256': hashlib.sha256(open(run, 'rb').read()).hexdigest(), 'size': os.path.getsize(run)}
    print(json.dumps({'version': version, 'files': dict(sorted(files.items())), 'delete': []}, indent=1))


if __name__ == '__main__':
    main()
