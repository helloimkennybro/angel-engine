"""The app's own menu music: Constant Moderato and Aoharu (Blue Archive), listed in engine/menu_music.json and downloaded like a
character's files (engine/pkgmgr/assets.py: https only, resumable, kept only when the hash matches) into data/menu_music/. Neither is
shipped with the app: they belong to NEXON Games / Yostar and come from the Blue Archive wiki, once, when the user asks for them (the
first-run window, or Settings > Scene > Menu music).

Settings "menu_track" names the track: '' plays the character's own track (character.json "music"), else the first of these that is here.
A song of the user's own (Settings "music_file") always wins. Stdlib only."""
import json
import os

from engine import pack, paths
from engine.pkgmgr import assets

LIST = os.path.join(paths.ENGINE, 'menu_music.json')
FOLDER = os.path.join(paths.DATA, 'menu_music')


def manifest():
    """The shipped list in the form assets.status / assets.fetch take."""
    with open(LIST, encoding='utf-8') as f:
        raw = json.load(f)
    return {'files': assets.normalize(raw, None), 'license': str(raw.get('license') or ''), 'note': '', 'groups': raw.get('groups') or {},
            'link': None, 'manual': None, '_titles': {e['path']: e.get('title') or e['path'] for e in raw['files']}}


def status():
    return assets.status(FOLDER, manifest=manifest())


def fetch(cancel=None, progress=None):
    os.makedirs(FOLDER, exist_ok=True)
    return assets.fetch(FOLDER, workers=2, cancel=cancel, progress=progress, manifest=manifest())


def own_track():
    """(title, path) of the character's own track, or None."""
    music = pack.current().cfg.get('music')
    if not music:
        return None
    return os.path.splitext(os.path.basename(music))[0].replace('_', ' '), music


def choices():
    """[{'name', 'path', 'here', 'own'}]: the character's own track first, then the app's (one with the same name only once)."""
    out = []
    own = own_track()
    if own:
        out.append({'name': own[0], 'path': own[1], 'here': os.path.isfile(own[1]), 'own': True})
    m = manifest()
    for e in m['files']:
        name = m['_titles'].get(e['path'], e['path'])
        if any(c['name'].lower() == name.lower() for c in out):
            continue
        path = os.path.join(FOLDER, *e['path'].split('/'))
        out.append({'name': name, 'path': path, 'here': os.path.isfile(path), 'own': False})
    return out


def pick(name):
    """The track to play for the setting `name` ('' = the default): its entry, or None when there is nothing to play."""
    cs = choices()
    if name:
        hit = next((c for c in cs if c['name'] == name), None)
        if hit:
            return hit
    return next((c for c in cs if c['here']), None)
