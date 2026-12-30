"""The app's typeface: M PLUS Rounded 1c (SIL Open Font License, assets/fonts/MPlusRounded1c/OFL.txt). Kana, kanji and
Latin in one rounded family, so Japanese lines and English UI share a look. Loaded from the project folder: nothing is
installed on the computer."""
import glob
import os

import pyglet

from engine import paths

FAMILY = 'Rounded Mplus 1c'                          # the family name the font file reports
_ready = None


def load():
    """Register the font files once. Returns the family name, or None when the files are missing."""
    global _ready
    if _ready is None:
        for f in sorted(glob.glob(os.path.join(paths.GAME, 'assets', 'fonts', 'MPlusRounded1c', '*.ttf'))):
            try:
                pyglet.font.add_file(f)
            except Exception:
                pass
        _ready = FAMILY if pyglet.font.have_font(FAMILY) else ''
    return _ready or None


def stack(*fallbacks):
    """Font names to try, ours first."""
    ours = load()
    return ((ours,) if ours else ()) + tuple(fallbacks)
