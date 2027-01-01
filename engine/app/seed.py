"""First launch of a packaged app: put the characters' definitions into the user's own folder.

A packaged app keeps its code read-only; the user's files (characters, models, data) live in ANGEL_HOME (see engine/paths.py). The app ships
each character's small definition files (character.json, lines, voice json: what the publish list contains, never art, rig or audio); the first
launch copies them to ANGEL_HOME/characters, and the asset downloader then fetches the rest from the links in assets.json. Files that already
exist are never overwritten: whatever the user edited in the Studio stays theirs."""
import hashlib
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


NEW_SECTIONS = ('theme', 'docks')                  # sections a newer app version added to its characters (1.2: her colours, her docks)
# A section the user has that is byte-for-byte one an older app version shipped (sha256 of its sorted JSON) is replaced by the new
# one: they never changed it, so the update may. Anything else they have stays theirs.
SHIPPED_BEFORE = {
    'docks': {'240ce2b8d1b96eaa9d1f3bcce2521886da29c9e45f637148db45bba6013f303f'},      # Yuuka's docks as first released (MomoTalk in the first colours; that release was folded into v1.1.0)
}


# Sections and touch places a newer app version took OUT of a character: when the shipped character no longer has one (and is not
# marked "adult"), the update removes it from the user's copy too, Studio edits of it included (v1.1.0: Yuuka's chest physics and
# chest lines).
REMOVED_SECTIONS = ('chest',)
REMOVED_PLACES = ('chest',)


def _section_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()


def _add_new_sections(shipped, target):
    """An update for a character the user already has: the sections in NEW_SECTIONS that the shipped character.json has and the
    user's does not are added to the user's file. Nothing they have is changed (Studio edits stay theirs). 1 if the file was updated."""
    try:
        with open(shipped, encoding='utf-8') as f:
            new = json.load(f)
        with open(target, encoding='utf-8') as f:
            raw = f.read()
        mine = json.loads(raw)
    except (OSError, ValueError):
        return 0
    if not isinstance(mine, dict) or not isinstance(new, dict) or not ('rig' in mine or 'extends' in mine):
        return 0                                         # (not a character definition: left alone)
    add = {k: new[k] for k in NEW_SECTIONS if k in new and k not in mine}
    add.update({k: new[k] for k in NEW_SECTIONS if k in new and k in mine and mine[k] != new[k]
                and _section_hash(mine[k]) in SHIPPED_BEFORE.get(k, ())})
    drop = [k for k in REMOVED_SECTIONS if k in mine and k not in new and new.get('adult') is not True]
    if not add and not drop:
        return 0
    mine.update(add)
    for k in drop:
        del mine[k]
    indent = 1 if raw.startswith('{\n "') else 2
    with open(target + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(mine, f, ensure_ascii=False, indent=indent)
        f.write('\n')
    os.replace(target + '.tmp', target)
    return 1


def _drop_removed_places(shipped, target):
    """An update for a lines.json the user already has: the touch places in REMOVED_PLACES that the shipped file no longer has are
    removed from the user's LINES and SPAM. 1 if the file was updated."""
    try:
        with open(shipped, encoding='utf-8') as f:
            new = json.load(f)
        with open(target, encoding='utf-8') as f:
            raw = f.read()
        mine = json.loads(raw)
    except (OSError, ValueError):
        return 0
    if not all(isinstance(d, dict) and isinstance(d.get('LINES'), dict) for d in (mine, new)):
        return 0
    changed = 0
    for place in REMOVED_PLACES:
        if place in new['LINES']:
            continue
        for key in ('LINES', 'SPAM'):
            if isinstance(mine.get(key), dict) and place in mine[key]:
                del mine[key][place]
                changed = 1
    if changed:
        indent = 1 if raw.startswith('{\n "') else 2
        with open(target + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(mine, f, ensure_ascii=False, indent=indent)
            f.write('\n')
        os.replace(target + '.tmp', target)
    return changed


def _drop_removed_overrides(cid, shipped):
    """The user's Studio edits of a section the shipped character no longer has (REMOVED_SECTIONS) go too. 1 if any did."""
    try:
        with open(shipped, encoding='utf-8') as f:
            new = json.load(f)
        from engine import pack
        data = pack.user_overrides(cid)
    except Exception:
        return 0
    gone = [k for k in REMOVED_SECTIONS if k in data and k not in new and new.get('adult') is not True]
    if not gone:
        return 0
    for k in gone:
        del data[k]
    pack.save_overrides(cid, data)
    return 1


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
                if name == 'character.json':
                    copied += _add_new_sections(os.path.join(root, name), target)
                    if root == os.path.join(src, top):
                        copied += _drop_removed_overrides(top, os.path.join(root, name))
                elif name == 'lines.json':
                    copied += _drop_removed_places(os.path.join(root, name), target)
                continue
            os.makedirs(target_dir, exist_ok=True)
            shutil.copy2(os.path.join(root, name), target)
            copied += 1
    return copied
