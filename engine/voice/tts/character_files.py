"""Where the voice finds things: the shared models (engine/models), the character's voice files (characters/<id>/,
its character.json "voice" section; the character comes from the CHARACTER environment variable the app sets) and
generated audio (data/voice). The voice code runs in its own process and doesn't import the engine package."""
import json
import os

GAME = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
HOME = os.environ.get('ANGEL_HOME') or ''         # a packaged app keeps the user's files in one per-user folder (see engine/paths.py)
MODELS = os.path.join(HOME, 'models', 'engine') if HOME else os.path.join(GAME, 'engine', 'models')
OUTPUT = os.path.join(os.environ.get('ANGEL_DATA_DIR') or (os.path.join(HOME, 'data') if HOME else os.path.join(GAME, 'data')), 'voice')
CHARACTER = os.path.join(os.environ.get('ANGEL_CHARACTERS_DIR') or (os.path.join(HOME, 'characters') if HOME else os.path.join(GAME, 'characters')),
                         os.environ.get('CHARACTER', 'yuuka'))


def voice_file(key):
    """A file named in character.json's "voice" section (recordings, config, breath, latents, manifest). A variant
    without its own "voice" uses the one it extends (engine/pack.py), relative to that character's folder."""
    folder, seen = CHARACTER, set()
    while folder not in seen:
        seen.add(folder)
        with open(os.path.join(folder, 'character.json'), encoding='utf-8') as f:
            cfg = json.load(f)
        if 'voice' in cfg:
            return os.path.join(folder, cfg['voice'][key])
        if not cfg.get('extends'):
            break
        folder = os.path.join(os.path.dirname(folder), cfg['extends'])
    raise KeyError(f'{CHARACTER}: no "voice" section (nor in what it extends)')


def voice_file_opt(key):
    """Like voice_file, but None when the character does not list that file (a new character has no measured breath yet)."""
    try:
        path = voice_file(key)
    except KeyError:
        return None
    return path if os.path.isfile(path) else None
