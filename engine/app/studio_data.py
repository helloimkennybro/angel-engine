"""The Studio's data side (no window code): which values of character.json the user can tweak, their ranges, and how
a tweak is stored.

A tweak never touches the shipped character.json. It goes to data/overrides/<id>.json, a sparse copy holding only
what the user changed, merged over the pack when it loads (pack.deep_merge). Resetting a value deletes its key.
Lines the user edits go to data/overrides/<id>.lines.json the same way.
"""
import copy

from engine import pack

# (character.json section, title). Every numeric / switch value inside becomes a slider or a toggle.
SECTIONS = (
    ('controller_tuning', 'Animation timing'),
    ('touch_tuning', 'Touch & patting'),
    ('expression_tuning', 'Expression'),
    ('eyes_tuning', 'Eyes'),
    ('lipsync', 'Lip-sync'),
    ('chest', 'Chest physics'),
    ('model', 'Gaze & pat area'),
    ('stage', 'Camera & room'),
    ('controller', 'Blinks & face timing'),
    ('expression', 'Emotion faces'),
    ('eyes', 'Eye movement'),
)

# Chest values baked into the mesh when the rig loads: changing them takes a restart to show.
RESTART = {'chest': {'CENTERS', 'RADIUS', 'ROOTS', 'ROOT_RADIUS', 'CORE', 'HANG', 'TIE', 'STERNUM', 'TIE_FEATHER',
                     'RIGID', 'CELL', 'MAX_SUBDIVIDE', 'BONES', 'FRAME', 'CAMERA'}}


class Param:
    __slots__ = ('path', 'label', 'group', 'note', 'value', 'lo', 'hi', 'kind', 'step', 'restart')

    def __init__(self, path, label, group, note, value, lo, hi, kind, step, restart):
        self.path, self.label, self.group, self.note = path, label, group, note
        self.value, self.lo, self.hi, self.kind, self.step, self.restart = value, lo, hi, kind, step, restart


def span(v):
    """A sensible slider range around v: shares stay 0..1, everything else 0..3x (or +-3x for negatives)."""
    if isinstance(v, int):
        return (0, max(v * 3, v + 4)) if v >= 0 else (v * 3, -v * 3)
    if v == 0:
        return -1.0, 1.0
    if 0 < v <= 1:
        return 0.0, 1.0
    if v > 1:
        return 0.0, round(v * 3, 3)
    return round(v * 3, 3), round(-v * 3, 3)


def _nice(step):
    for s in (1, 0.5, 0.25, 0.1, 0.05, 0.025, 0.01, 0.005, 0.0025, 0.001):
        if step >= s:
            return s
    return 0.0005


def _number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def human(name):
    return str(name).replace('_', ' ').lower().capitalize()


def params(cfg, key):
    """Every tweakable value of one character.json section, in file order."""
    section = cfg.get(key)
    out = []
    if not isinstance(section, dict):
        return out
    notes = section.get('_notes') if isinstance(section.get('_notes'), dict) else {}

    def add(path, group, note, v, label, restart):
        if isinstance(v, bool):
            out.append(Param(path, label, group, note, v, 0, 1, 'bool', 1, restart))
        else:
            lo, hi = span(v)
            step = 1 if isinstance(v, int) else _nice((hi - lo) / 200.0)
            out.append(Param(path, label, group, note, v, lo, hi, 'int' if isinstance(v, int) else 'num', step,
                             restart))

    def walk(node, path, group, note, restart):
        for k, v in node.items():
            if isinstance(k, str) and k.startswith('_'):
                continue
            p = path + (k,)
            top = len(path) == 1                     # (key,) -> a direct child of the section
            g = human(k) if top else group
            n = notes.get(k, '') if top else note
            r = restart or (k in RESTART.get(key, ()) and top)
            if isinstance(v, dict):
                walk(v, p, g, n, r)
            elif _number(v) or isinstance(v, bool):
                add(p, group if not top else '', n, v, human(k), r)
            elif isinstance(v, (list, tuple)) and 0 < len(v) <= 6 and all(_number(x) for x in v):
                for i, x in enumerate(v):
                    add(p + (i,), g, n, x, f'{human(k)} [{i + 1}]', r)

    walk(section, (key,), '', '', False)
    for q in out:                                    # a value directly in the section has no group of its own
        if not q.group:
            q.group = human(q.path[-1] if not isinstance(q.path[-1], int) else q.path[-2])
    return out


def get_path(cfg, path):
    node = cfg
    for k in path:
        node = node[k]
    return node


def _set_in(node, path, value):
    for k in path[:-1]:
        node = node[k]
    node[path[-1]] = value


def first_index(path):
    for i, k in enumerate(path):
        if isinstance(k, int):
            return i
    return None


def set_override(cid, cfg, path, value):
    """Record one tweak (path into character.json) and save. List elements are stored as the whole list."""
    data = pack.user_overrides(cid)
    cut = first_index(path)
    if cut is None:
        target, store = path, value
    else:
        target = path[:cut]
        store = copy.deepcopy(list(get_path(cfg, target)))
        _set_in({'x': store}, ('x',) + path[cut:], value)
    node = data
    for k in target[:-1]:
        node = node.setdefault(k, {})
    node[target[-1]] = store
    pack.save_overrides(cid, data)
    return data


def reset_override(cid, prefix=()):
    """Forget the tweaks under prefix (all of them for ())."""
    data = pack.user_overrides(cid)
    if not prefix:
        data = {}
    else:
        chain, node = [], data
        for k in prefix[:-1]:
            if not isinstance(node, dict) or k not in node:
                return data
            chain.append((node, k))
            node = node[k]
        if isinstance(node, dict):
            node.pop(prefix[-1], None)
        for parent, k in reversed(chain):            # drop the dicts that became empty
            if not parent[k]:
                del parent[k]
    pack.save_overrides(cid, data)
    return data


def is_overridden(cid, path):
    node = pack.user_overrides(cid)
    for k in path:
        if isinstance(k, int):
            return True
        if not isinstance(node, dict) or k not in node:
            return False
        node = node[k]
    return True


# ---- the user's own areas, clips and lines ------------------------------------------------------------------------

def save_list_override(cid, key, value):
    """regions / clips are whole values: stored under their own key."""
    data = pack.user_overrides(cid)
    if value in (None, [], {}):
        data.pop(key, None)
    else:
        data[key] = value
    pack.save_overrides(cid, data)


def save_lines(cid, lines):
    """lines: {'LINES': {place: {tier: [..]}}, 'SPAM': {place: [..]}} holding only what the user changed."""
    pack.save_overrides(cid + '.lines', lines)
