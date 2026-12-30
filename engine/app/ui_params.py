"""The interface's look and motion as data: data/ui_params.json (written by the Studio's App tab, read live).

Every value is a multiplier of what the code draws today, so the defaults (all 1.0) change nothing. SCHEMA says what each
one is, in what range, and in which words the Studio shows it. Nothing here runs code from the file: unknown keys are
ignored and a number outside its range is clamped."""
import json
import os
import time

from engine import paths

PATH = os.path.join(paths.DATA, 'ui_params.json')

# group, key, label, note, lo, hi, default
SCHEMA = (
    ('Size', 'ui_scale', 'Interface size', 'Panels, buttons and words together. Applies live.', 0.8, 1.6, 1.0),
    ('Size', 'font_scale', 'Text size', 'Only the words, on top of the size above.', 0.8, 1.6, 1.0),
    ('Glass', 'refraction', 'Refraction', 'How much the glass bends the view.', 0.0, 3.0, 1.0),
    ('Glass', 'edge', 'Bevel width', 'How wide the curved rim is.', 0.2, 3.0, 1.0),
    ('Glass', 'dispersion', 'Colour fringe', 'The rainbow at the rim.', 0.0, 3.0, 1.0),
    ('Glass', 'frost', 'Frost', 'How blurred the glass is.', 0.0, 1.4, 1.0),
    ('Glass', 'tint', 'Tint', 'How white the glass body is.', 0.0, 3.0, 1.0),
    ('Glass', 'saturation', 'Colour boost', 'Colour of what shows through.', 0.0, 2.5, 1.0),
    ('Glass', 'specular', 'Highlights', 'The bright streaks.', 0.0, 3.0, 1.0),
    ('Glass', 'rim', 'Rim light', 'The thin bright edge.', 0.0, 3.0, 1.0),
    ('Glass', 'fresnel', 'Edge reflection', 'The glow toward the edge.', 0.0, 3.0, 1.0),
    ('Glass', 'inner_glow', 'Inner glow', 'A soft light inside the rim.', 0.0, 3.0, 1.0),
    ('Glass', 'shadow', 'Shadow', 'The soft shadow under panels.', 0.0, 3.0, 1.0),
    ('Motion', 'panel_speed', 'Panel speed', 'How fast the drawer and the settings card open and close.', 0.3, 3.0, 1.0),
    ('Motion', 'card_speed', 'Speech card fade', 'How fast her speech card appears and fades.', 0.3, 3.0, 1.0),
)
KEYS = {k: (lo, hi, d) for _, k, _, _, lo, hi, d in SCHEMA}

_cache = {'t': 0.0, 'stamp': None, 'values': {}}


def defaults():
    return {k: d for _, k, _, _, _, _, d in SCHEMA}


def clean(raw):
    out = {}
    for k, (lo, hi, d) in KEYS.items():
        v = raw.get(k, d) if isinstance(raw, dict) else d
        out[k] = min(max(float(v), lo), hi) if isinstance(v, (int, float)) and not isinstance(v, bool) else d
    return out


def load():
    try:
        with open(PATH, encoding='utf-8') as f:
            return clean(json.load(f))
    except (OSError, ValueError):
        return defaults()


def get(key):
    """The current value, re-reading the file at most twice a second (a changed file takes effect live)."""
    now = time.monotonic()
    if now - _cache['t'] > 0.5:
        _cache['t'] = now
        try:
            stamp = os.stat(PATH).st_mtime_ns
        except OSError:
            stamp = 0
        if stamp != _cache['stamp']:
            _cache['stamp'] = stamp
            _cache['values'] = load()
    return _cache['values'].get(key, KEYS[key][2]) if _cache['values'] else KEYS[key][2]
