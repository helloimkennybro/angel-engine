"""A character pack: one folder under characters/ with everything that makes the character who they are.

    characters/<id>/
        character.json   the rig's files and its "joints" (the bones, slots, attachments and animations the engine
                         drives), faces, emotions, framing, the chest map, behavior tuning, UI identity, voice
        lines.json       touch lines
        rig/             the Spine skeleton, atlas and pages
        voices/          the voice recordings (zero-shot references) and the voice's settings
        music/           background music

The engine reads every character-specific value from here; swapping the folder swaps the character. The character
is picked with --character <id>, else the last one chosen in the menu (data/settings.json "character"), else yuuka;
helper processes get it through the CHARACTER environment variable.

Variants (outfits): character.json "extends": "<id>" takes every section of that character and replaces the ones it
gives itself (whole sections: a variant with its own rig gives its own "rig", "joints", "animations", "chest" ...).
Files named in inherited sections stay in the parent's folder (a pajama Yuuka speaks with Yuuka's voices/).
Characters with the same "family" are offered together in the menu, each under its "variant" name.
"""
import json
import os
import sys

from engine import paths, safe_io

DEFAULT = 'yuuka'
ENV = 'CHARACTER'


def _tuples(x):
    """JSON lists -> tuples (the engine's constants are tuples), recursively; dict keys stay as they are."""
    if isinstance(x, list):
        return tuple(_tuples(v) for v in x)
    if isinstance(x, dict):
        return {k: _tuples(v) for k, v in x.items()}
    return x


class Pack:
    def __init__(self, cid):
        self.id = cid
        self.dir = os.path.join(paths.CHARACTERS, cid)
        self.cfg = _load(cid, ())
        self.cfg = deep_merge(self.cfg, user_overrides(cid))     # the user's own tweaks (data/overrides/<id>.json)
        self._lines = None

    def path(self, *rel):
        """A file of the pack: relative to its folder (paths from character.json are already absolute)."""
        return os.path.join(self.dir, *rel)

    def get(self, section, default=None):
        """A section of character.json, lists as tuples."""
        if section not in self.cfg:
            if default is not None:
                return default
            raise KeyError(f'character "{self.id}": character.json has no "{section}" section')
        return _tuples(self.cfg[section])

    @property
    def lines(self):
        if self._lines is None:
            with open(self.path(self.cfg.get('lines', 'lines.json')), encoding='utf-8') as f:
                raw = json.load(f)
            mine = user_overrides(self.id + '.lines')     # the user's own lines (Studio > Reactions): replace per place / tier
            for p, tiers in mine.get('LINES', {}).items():
                raw['LINES'].setdefault(p, {}).update(tiers)
            for p, spam in mine.get('SPAM', {}).items():
                raw['SPAM'][p] = spam
            self._lines = {'LINES': {p: {int(t): list(v) for t, v in tiers.items()} for p, tiers in raw['LINES'].items()},
                           'SPAM': {p: list(v) for p, v in raw['SPAM'].items()}}
        return self._lines


# ---- the user's tweaks ----------------------------------------------------------------------------------------
# data/overrides/<id>.json holds only what the user changed (Settings > Studio), as a sparse copy of character.json:
# merged over the pack at load, so the shipped files stay untouched and "Reset" is just deleting a key.

def override_file(cid):
    return os.path.join(paths.DATA, 'overrides', cid + '.json')


def user_overrides(cid):
    try:
        with open(override_file(cid), encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def deep_merge(base, extra):
    """extra over base: dicts merge key by key, everything else (numbers, lists) replaces."""
    out = dict(base)
    for k, v in extra.items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def save_overrides(cid, data):
    path = override_file(cid)
    if not data:
        if os.path.exists(path):
            safe_io.remove(path)
        return
    safe_io.write_text(path, json.dumps(data, ensure_ascii=False, indent=1))


FILES = ('rig', 'lines', 'music', 'voice', 'thumbnail')    # sections whose strings are file paths (folder-relative)


def _load(cid, seen):
    """character.json of cid, merged over its parent's ("extends"), file paths made absolute (each to the folder of
    the character.json that named it)."""
    if cid in seen:
        raise ValueError('character "%s": "extends" loops (%s)' % (cid, ' -> '.join(seen + (cid,))))
    folder = os.path.join(paths.CHARACTERS, cid)
    path = os.path.join(folder, 'character.json')
    if not os.path.exists(path):
        raise FileNotFoundError(f'no character "{cid}": {path} is missing')
    with open(path, encoding='utf-8') as f:
        own = json.load(f)
    for k in FILES:
        if isinstance(own.get(k), str):
            own[k] = os.path.join(folder, own[k])
        elif isinstance(own.get(k), dict):
            own[k] = {n: os.path.join(folder, v) if isinstance(v, str) and not n.startswith('_') and n != 'format'
                      else v for n, v in own[k].items()}
    parent = own.get('extends')
    cfg = dict(_load(parent, seen + (cid,))) if parent else {}
    cfg.update(own)
    cfg['id'] = cid
    cfg.setdefault('family', parent and cfg.get('family') or cid)
    return cfg


def configure(target, values):
    """Set each NAME in values on target (a module or a class), which must already declare it: a typo in
    character.json fails loudly instead of being ignored."""
    for name, value in values.items():
        if name.startswith('_'):
            continue                                 # comments ("_about")
        if not hasattr(target, name):
            raise KeyError(f'character.json sets {name}, which {getattr(target, "__name__", target)} does not have')
        setattr(target, name, value)


_current = None


def chosen_id(argv=None):
    argv = sys.argv if argv is None else argv
    if '--character' in argv and argv.index('--character') + 1 < len(argv):
        return argv[argv.index('--character') + 1]
    if os.environ.get(ENV):
        return os.environ[ENV]
    try:                                             # the one last chosen in the menu, if it still exists
        with open(os.path.join(paths.DATA, 'settings.json'), encoding='utf-8') as f:
            cid = json.load(f).get('character')
        if cid and os.path.exists(os.path.join(paths.CHARACTERS, cid, 'character.json')) and _complete(cid):
            return cid                               # (a character whose files are not all here yet cannot be drawn: start with the default)
    except (OSError, ValueError):
        pass
    return DEFAULT


def _complete(cid):
    try:
        from engine.pkgmgr import assets
        return not assets.missing(cid)
    except Exception:                                # a broken manifest must never stop the app from starting
        return True


def current():
    """The character this process plays (loaded once)."""
    global _current
    if _current is None:
        _current = Pack(chosen_id())
        os.environ[ENV] = _current.id                # helper processes play the same one
    return _current


def switch(cid):
    """Play another character from now on (the caller rebuilds what uses it: main.Viewer.switch_character)."""
    global _current
    _current = Pack(cid)
    os.environ[ENV] = cid
    return _current


def variants(family=None):
    """Every character of a family (default: the current one's), as Packs, the family's own character first."""
    family = family or current().cfg['family']
    out = []
    for cid in sorted(os.listdir(paths.CHARACTERS)):
        if os.path.exists(os.path.join(paths.CHARACTERS, cid, 'character.json')):
            try:
                p = Pack(cid)
            except (OSError, ValueError, KeyError):
                continue
            if p.cfg['family'] == family:
                out.append(p)
    return sorted(out, key=lambda p: (p.id != family, p.id))
