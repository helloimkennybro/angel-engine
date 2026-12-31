#!/usr/bin/env python3
"""Asset downloader: fetches the art, rig, voice and music a character's json points at.

    python3 asset_downloader.py                  every character in characters/ that lists assets: show what is missing, ask, download
    python3 asset_downloader.py yuuka            just that character
    python3 asset_downloader.py yuuka --yes      no question (scripts, CI)
    python3 asset_downloader.py --check          only report; exit code 1 when something is missing
    python3 asset_downloader.py yuuka --group voice,rig     only those groups of the manifest

The engine does not ship Hayase Yuuka's art, voice or music. Her character.json says where they are ("assets": "assets.json",
or a link to a manifest on a CDN) and this downloads them into characters/yuuka/. It is also what the Library runs for any
character package that is only json. Run it again any time: files that are there and correct are skipped, and a stopped
download resumes. Details and the manifest format: docs/PACKAGES.md ("Assets"). Python standard library only."""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from engine import paths                                             # noqa: E402
from engine.pkgmgr import PackageError, fmt_size                     # noqa: E402
from engine.pkgmgr import assets                                     # noqa: E402


def _name(cid):
    try:
        with open(os.path.join(paths.CHARACTERS, cid, 'character.json'), encoding='utf-8') as f:
            c = json.load(f)
        return '%s (%s)' % (c.get('full_name') or c.get('name') or cid, c.get('variant') or cid)
    except (OSError, ValueError):
        return cid


def characters_with_assets():
    out = []
    try:
        names = sorted(os.listdir(paths.CHARACTERS))
    except OSError:
        return out
    for cid in names:
        cj = os.path.join(paths.CHARACTERS, cid, 'character.json')
        try:
            with open(cj, encoding='utf-8') as f:
                if json.load(f).get('assets'):
                    out.append(cid)
        except (OSError, ValueError):
            pass
    return out


def describe(cid, st):
    lines = ['%s' % _name(cid)]
    if st['missing']:
        lines.append('  %d files to download, %s, from %s' % (st['missing'], fmt_size(st['bytes']) if st['bytes'] else 'size unknown',
                                                           ', '.join(st['hosts']) or '?'))
    if st['nolink']:
        lines.append('  %d files have no download link yet: %s' % (
            st['nolink'], ', '.join(e['path'] for e in st['files'] if e['state'] == 'nolink')[:200]))
    if st['ok']:
        lines.append('  %d files already in place' % st['ok'])
    if st['license']:
        lines.append('  Rights: %s' % st['license'])
    if st['note']:
        lines.append('  %s' % st['note'])
    return '\n'.join(lines)


def run_one(cid, args):
    """Returns 0 when the character is complete afterwards, else 1."""
    folder = os.path.join(paths.CHARACTERS, cid)
    groups = set(args.group.split(',')) if args.group else None
    try:
        st = assets.status(folder, groups)
    except PackageError as e:
        print('%s: %s' % (cid, e))
        return 1
    if st is None:
        print('%s: its character.json lists no assets.' % cid)
        return 0
    print(describe(cid, st))
    if not st['missing']:
        if st['nolink']:
            return 1
        print('  all assets are in place.')
        return 0
    if args.check:
        return 1
    if not args.yes:
        if not sys.stdin.isatty():
            print('  not downloading: nobody to ask (run with --yes to agree).')
            return 1
        if input('  Download now? [Y/n] ').strip().lower() not in ('', 'y', 'yes'):
            print('  skipped.')
            return 1
    last = [0.0]

    def progress(info):
        done, total = info['done'], info['total']
        if sys.stdout.isatty() and info['file'] is None and done - last[0] < 200000 and done < total:
            return
        last[0] = done
        pct = (' %3d%%' % (100 * done // total)) if total else ''
        end = '\r' if sys.stdout.isatty() else '\n'
        if sys.stdout.isatty() or info['file']:
            sys.stdout.write('  %s %s / %s  (%d/%d files)%s%s' % (
                'downloading', fmt_size(done), fmt_size(total) if total else '?', info['files_done'], info['files_total'], pct, end))
            sys.stdout.flush()

    rep = assets.fetch(folder, groups, workers=args.workers, progress=progress)
    if sys.stdout.isatty():
        print()
    print('  downloaded %d, skipped %d, failed %d, no link %d' % (len(rep['ok']), rep['skipped'], len(rep['failed']), len(rep['nolink'])))
    for path, why in rep['failed'][:12]:
        print('   - %s: %s' % (path, why))
    return 0 if not rep['failed'] and not rep['nolink'] else 1


def ensure_for_launch():
    """Called by run.py before the window opens: the character about to start has to have its files. Asks first; exits when
    it cannot continue (declined, offline, or not interactive), because the app cannot draw a character without its rig."""
    cid = None
    if '--character' in sys.argv:
        i = sys.argv.index('--character')
        cid = sys.argv[i + 1] if i + 1 < len(sys.argv) else None
    if not cid:
        try:
            with open(os.path.join(paths.DATA, 'settings.json'), encoding='utf-8') as f:
                cid = json.load(f).get('character')
        except (OSError, ValueError):
            cid = None
    cid = cid or 'yuuka'
    folder = os.path.join(paths.CHARACTERS, cid)
    parents = []
    try:
        with open(os.path.join(folder, 'character.json'), encoding='utf-8') as f:
            parent = json.load(f).get('extends')
        if parent:
            parents.append(parent)                                 # an outfit needs its character's voice and music
    except (OSError, ValueError):
        pass
    if os.environ.get('ANGEL_FIRSTRUN') != 'terminal':
        try:
            from engine.app import firstrun
            tool = {'--studio', '--no-voice', '--no-llm-autoload'} & set(sys.argv)      # (the editor and tests do not need the AI models)
            needs = firstrun.needs_for(cid) + ([] if tool else firstrun.model_needs() + firstrun.music_needs())
            if not firstrun.wants_window(needs):
                return
            if not firstrun.run(needs, auto=os.environ.get('ANGEL_FIRSTRUN_AUTO') == '1', character=cid):
                sys.exit(1)                                          # declined, or the files did not all arrive
            return
        except SystemExit:
            raise
        except Exception as ex:                                      # no display / no GL: ask in the terminal instead
            print('(no window available: %s: %s)' % (type(ex).__name__, ex))
    for c in parents + [cid]:
        try:
            if not assets.missing(c):
                continue
        except Exception:
            continue
        print('\nAngel Engine needs files for "%s" that are not on this computer yet.\n' % c)
        ns = argparse.Namespace(yes=False, check=False, group=None, workers=3)
        if run_one(c, ns) != 0:
            print('\nThe character cannot start without them. Run "python3 asset_downloader.py %s" when you are ready.' % c)
            sys.exit(1)


def main():
    ap = argparse.ArgumentParser(description='Download the assets a character json points at.')
    ap.add_argument('characters', nargs='*', help='character ids (default: all that list assets)')
    ap.add_argument('-y', '--yes', action='store_true', help='do not ask')
    ap.add_argument('--check', action='store_true', help='only report what is missing (exit 1 if anything is)')
    ap.add_argument('--group', help='comma-separated manifest groups, e.g. voice,rig')
    ap.add_argument('--workers', type=int, default=3, help='parallel downloads (default 3; be kind to small hosts)')
    args = ap.parse_args()
    ids = args.characters or characters_with_assets()
    if not ids:
        print('No character lists assets to download.')
        return 0
    return max([run_one(c, args) for c in ids] or [0])


if __name__ == '__main__':
    sys.exit(main())
