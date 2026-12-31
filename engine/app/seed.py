"""First launch of a packaged app: put the characters' definitions into the user's own folder.

A packaged app keeps its code read-only; the user's files (characters, models, data) live in ANGEL_HOME (see engine/paths.py). The app ships
each character's small definition files (character.json, lines, voice json: what the publish list contains, never art, rig or audio); the first
launch copies them to ANGEL_HOME/characters, and the asset downloader then fetches the rest from the links in assets.json. Files that already
exist are never overwritten: whatever the user edited in the Studio stays theirs."""
import json
import os
import shutil

from engine import paths


def _bundled_ids():
    """The characters the app ships (the "bundled" entries of engine/pkgmgr/catalog.json). Any other folder is a CPM package the user
    installs from the Library, so it is never copied in on its own."""
    try:
        with open(os.path.join(paths.GAME, 'engine', 'pkgmgr', 'catalog.json'), encoding='utf-8') as f:
            return {str(e['id']) for e in json.load(f).get('packages', []) if isinstance(e, dict) and e.get('bundled') and e.get('id')}
    except (OSError, ValueError, KeyError):
        return set()


def seed_home():
    """Copy the shipped character files that the user's folder does not have yet. Returns how many files were copied (0 = nothing to do)."""
    if not paths.HOME:
        return 0                                         # a source checkout: the characters are already where they are
    src = os.path.join(paths.GAME, 'characters')
    dst = paths.CHARACTERS
    if not os.path.isdir(src) or os.path.abspath(src) == os.path.abspath(dst):
        return 0
    copied = 0
    bundled = _bundled_ids()
    for root, _dirs, files in os.walk(src):
        top = os.path.relpath(root, src).replace(os.sep, '/').split('/')[0]
        if top == '.' or top not in bundled:
            continue                                     # (the characters folder itself holds no files; a CPM character is never seeded)
        target_dir = os.path.join(dst, os.path.relpath(root, src))
        for name in files:
            if name == '.DS_Store':
                continue
            target = os.path.join(target_dir, name)
            if os.path.exists(target):
                continue
            os.makedirs(target_dir, exist_ok=True)
            shutil.copy2(os.path.join(root, name), target)
            copied += 1
    return copied
