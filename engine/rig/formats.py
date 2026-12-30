"""The 2D rig format registry: one place that knows every rig format the engine can meet, how to recognise it, which actor runs it
and whether it is built.

A character says what it is in character.json ("rig": {"format": ...}). The app asks this module which family that is and builds the actor:

    family      actor (stands where engine.app.main.Model stands)            behaviour
    spine       engine.app.main.Model                                        engine.behavior.controller.AnimationController
    cubism      engine.rig.vtuber.VTuberModel                                engine.rig.vtuber.VTuberController

Adding a format is one entry in FORMATS plus (if it needs a new actor) one line in ACTORS. A format that is recognised but not built stays
listed with status "detect": opening it says so in plain words instead of failing somewhere deep in a loader.

detect(path) names the format of a file, whatever its extension says (a Spine 4.2 export, a .moc3, a DragonBones file ...)."""
import json
import os

BUILT, DETECT = 'built', 'detect'


class Format:
    def __init__(self, id, family, label, extensions, status, note='', check=None):
        self.id, self.family, self.label, self.status, self.note = id, family, label, status, note
        self.extensions, self.check = tuple(extensions), check

    def __repr__(self):
        return '<Format %s %s>' % (self.id, self.status)


class UnsupportedFormat(ValueError):
    """A rig in a format that is recognised but cannot be run (or is not recognised at all). The message is for the user."""


def _head(path, n=4096):
    with open(path, 'rb') as f:
        return f.read(n)


def _json(path):
    try:
        with open(path, 'rb') as f:
            return json.loads(f.read().decode('utf-8-sig'))
    except (ValueError, OSError):
        return None


def _spine_version(path):
    from engine.rig import spine
    with open(path, 'rb') as f:
        data = f.read()
    return spine._json_version(data) or spine._version(data)


def _is_spine(version, prefix):
    def check(path):
        try:
            v = _spine_version(path)
        except Exception:
            return False
        return bool(v) and v.startswith(prefix)
    return check


def _is_moc3(path):
    return _head(path, 4) == b'MOC3'


def _is_cubism2(path):
    h = _head(path, 8)
    return h[:3] == b'moc' and h[:4] != b'MOC3'


def _is_dragonbones_bin(path):
    return path.endswith('.dbbin') and _head(path, 4) == b'DBDT'


def _is_dragonbones(path):
    d = _json(path)
    return isinstance(d, dict) and isinstance(d.get('armature'), list) and 'frameRate' in d


def _is_spriter(path):
    h = _head(path, 512).lstrip()
    return h[:5] == b'<?xml' and b'<spriter_data' in _head(path, 2048) or (_json(path) or {}).get('scon_version') is not None


def _is_inochi(path):
    return _head(path, 8)[:7] == b'TRNSRTS' or path.endswith(('.inx', '.inp'))


def _is_rive(path):
    return _head(path, 4) == b'RIVE'


FORMATS = [
    Format('spine-3.6', 'spine', 'Spine 3.6 (.skel / .json)', ('.skel', '.json'), BUILT, 'checked against Esoteric\'s spineboy export', _is_spine(3, '3.6')),
    Format('spine-3.7', 'spine', 'Spine 3.7 (.skel / .json)', ('.skel', '.json'), BUILT, 'checked against Esoteric\'s spineboy export', _is_spine(3, '3.7')),
    Format('spine-3.8', 'spine', 'Spine 3.8 (.skel / .json)', ('.skel', '.json'), BUILT, 'the Blue Archive rigs (Yuuka)', _is_spine(3, '3.8')),
    Format('spine-4.0', 'spine', 'Spine 4.0 (.skel / .json)', ('.skel', '.json'), BUILT, 'checked against Esoteric\'s spineboy export', _is_spine(4, '4.0')),
    Format('spine-4.1', 'spine', 'Spine 4.1 (.skel / .json)', ('.skel', '.json'), BUILT, 'checked against Esoteric\'s spineboy export', _is_spine(4, '4.1')),
    Format('spine-4.2', 'spine', 'Spine 4.2 (.skel / .json)', ('.skel', '.json'), BUILT, 'physics constraints included', _is_spine(4, '4.2')),
    Format('cubism', 'cubism', 'Live2D Cubism 3 / 4 / 5 (.moc3 + .model3.json)', ('.moc3', '.model3.json'), BUILT,
           'moc3 versions 1-5, physics, expressions, motions, clipping masks', _is_moc3),
    Format('dragonbones', 'spine', 'DragonBones 5.x (_ske.json + _tex.json + texture page)', ('.json',), BUILT,
           'converted to a Spine skeleton when loaded: bones, image and mesh displays (plain and weighted), IK, bone / slot / deform / z-order animation',
           _is_dragonbones),
    Format('dragonbones-bin', 'spine', 'DragonBones 5.x binary (.dbbin)', ('.dbbin',), DETECT,
           're-export the project as JSON from DragonBones Pro', _is_dragonbones_bin),
    Format('cubism-2', 'cubism', 'Live2D Cubism 2 (.moc + .model.json)', ('.moc',), DETECT,
           'Live2D\'s Cubism 2 file layout is not publicly documented; re-export the model from Cubism Editor 3 or newer', _is_cubism2),
    Format('spriter', 'spine', 'Spriter (.scml / .scon)', ('.scml', '.scon'), DETECT, 'not built yet', _is_spriter),
    Format('inochi2d', 'cubism', 'Inochi2D (.inp / .inx)', ('.inp', '.inx'), DETECT, 'not built yet', _is_inochi),
    Format('rive', 'spine', 'Rive (.riv)', ('.riv',), DETECT, 'not built yet', _is_rive),
]
BY_ID = {f.id: f for f in FORMATS}

# the actor class per family: (module, name). The app imports it only when a character of that family is loaded.
ACTORS = {'cubism': ('engine.rig.vtuber', 'VTuberModel')}
# the Studio editor per family (the Spine one is the default)
EDITORS = {'cubism': ('engine.app.studio_live2d', 'Live2DStudioUI')}


def detect(path):
    """The Format of a rig file, or None."""
    if not os.path.isfile(path):
        return None
    for f in FORMATS:
        try:
            if f.check and f.check(path):
                return f
        except Exception:
            continue
    return None


def format_of(rig):
    """The Format a character.json "rig" section declares ('spine-3.8', 'cubism', 'dragonbones'; "spine" alone = the version in the file)."""
    name = rig.get('format') if isinstance(rig, dict) else None
    if name in BY_ID:
        return BY_ID[name]
    if name in ('spine', 'spine-4', 'spine-3'):
        return BY_ID['spine-4.2' if name == 'spine-4' else 'spine-3.8']
    if name:
        raise UnsupportedFormat('Unknown rig format "%s". Supported: %s.' % (name, ', '.join(f.id for f in FORMATS if f.status == BUILT)))
    return BY_ID['spine-3.8']


def family(rig):
    """'spine' or 'cubism' for a character's rig section; raises UnsupportedFormat for a format that is not built."""
    f = format_of(rig)
    if f.status != BUILT:
        raise UnsupportedFormat('%s is recognised but not supported yet (%s).' % (f.label, f.note))
    return f.family


def check_file(path):
    """Raise UnsupportedFormat with a plain explanation unless the file is a rig the engine can run; return its Format."""
    f = detect(path)
    if f is None:
        raise UnsupportedFormat('%s is not a rig file the engine recognises.' % os.path.basename(path))
    if f.status != BUILT:
        raise UnsupportedFormat('%s: %s is recognised but not supported yet (%s).' % (os.path.basename(path), f.label, f.note))
    return f


def actor_class(fam):
    """The actor class for a family other than 'spine' (the app builds that one itself)."""
    import importlib
    mod, name = ACTORS[fam]
    return getattr(importlib.import_module(mod), name)


def editor_class(fam):
    import importlib
    mod, name = EDITORS[fam]
    return getattr(importlib.import_module(mod), name)


def support_table():
    """Rows for the manual and the Studio: (id, label, status, note)."""
    return [(f.id, f.label, f.status, f.note) for f in FORMATS]
