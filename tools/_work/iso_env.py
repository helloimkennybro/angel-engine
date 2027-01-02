"""Test isolation: point the engine at a throw-away data folder (the real settings with the character pinned) and a characters folder that
holds only the two bundled Yuuka outfits (symlinks), so a window test never depends on, or writes into, what the user has installed or chosen.
Call isolate() BEFORE importing anything from engine (engine/paths.py reads the environment when it is imported)."""
import json
import os
import tempfile


def isolate(character='yuuka', bundled=('yuuka', 'yuuka_pajama'), characters=True):
    game = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
    home = os.environ.get('ANGEL_HOME')                 # an installed copy: the user's files live there, not next to the code
    data = tempfile.mkdtemp(prefix='angel_iso_data_')
    try:
        with open(os.path.join(home or game, 'data', 'settings.json'), encoding='utf-8') as f:
            settings = json.load(f)
    except (OSError, ValueError):
        settings = {}
    settings['character'] = character
    settings['skip_intro'] = False        # a test about the opening must not depend on the user's own "Skip intro" choice
    with open(os.path.join(data, 'settings.json'), 'w', encoding='utf-8') as f:
        json.dump(settings, f)
    os.environ['ANGEL_DATA_DIR'] = data
    if not characters:                    # tests that install into ./characters themselves keep the real folder
        return data, None
    chars = tempfile.mkdtemp(prefix='angel_iso_chars_')
    for name in bundled:
        os.symlink(os.path.join(home or game, 'characters', name), os.path.join(chars, name), target_is_directory=True)
    os.environ['ANGEL_CHARACTERS_DIR'] = chars
    return data, chars
