#!/usr/bin/env python3
"""Turn an installed character into a shareable package zip and print the catalog entry for it.

    python3 tools/pack_character.py <character id> [--out dir] [--url https://where/it/will/be/hosted/<id>.zip]

Writes <out>/<id>.zip (data files only: the same whitelist the installer enforces) and prints a JSON entry to paste into a
catalog (docs/PACKAGES.md). Host the zip anywhere that serves https (a GitHub release, a CDN, Hugging Face)."""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from engine import pkgmgr, paths  # noqa: E402


def main():
    args = sys.argv[1:]
    if not args or args[0].startswith('-'):
        print(__doc__)
        return 2
    cid = args[0]
    out = args[args.index('--out') + 1] if '--out' in args else os.getcwd()
    url = args[args.index('--url') + 1] if '--url' in args else 'https://EXAMPLE/%s.zip' % cid
    if not os.path.exists(os.path.join(paths.CHARACTERS, cid, 'character.json')):
        print('no character "%s" in characters/' % cid)
        return 1
    os.makedirs(out, exist_ok=True)
    zp = os.path.join(out, cid + '.zip')
    info = pkgmgr.PackageManager().export(cid, zp)
    cfg = json.load(open(os.path.join(paths.CHARACTERS, cid, 'character.json'), encoding='utf-8'))
    entry = {'id': cid, 'name': cfg.get('full_name') or cfg.get('name') or cid, 'variant': cfg.get('variant', ''), 'kind': '2d',
             'version': str(cfg.get('version', '1.0')), 'summary': 'WRITE A ONE-LINE DESCRIPTION', 'author': 'YOUR NAME',
             'license': 'WHO OWNS THE ART, VOICE AND MUSIC', 'tags': [], 'preview': 'https://EXAMPLE/%s_preview.png' % cid,
             'download': {'zip': {'url': url, 'sha256': info['sha256'], 'size': info['size']}}}
    print('wrote', zp, '(%s)' % pkgmgr.fmt_size(info['size']))
    print(json.dumps(entry, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
