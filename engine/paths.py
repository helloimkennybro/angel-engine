"""Where things are, from the project root."""
import json
import os

GAME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(GAME, 'engine')
# ANGEL_DATA_DIR / ANGEL_CHARACTERS_DIR move the user's data and the characters folder (a portable install, a per-user
# application-data folder, or an isolated copy for tests): nothing else in the engine assumes where they are.
# ANGEL_HOME moves ALL of the user's files (data/, characters/, models/) out of the program's own folder: a packaged app (.app, Windows
# install) keeps its code read-only and its files in a per-user folder. Unset (a source checkout), everything stays beside the code.
# After the user moved her files (Settings > Advanced, or the first-start window: engine/app/home_place.py), the standard folder keeps
# only place.json saying where they went; BASE is that standard folder, HOME where the files are.
BASE = os.environ.get('ANGEL_HOME') or ''


def _placed(base):
    try:
        with open(os.path.join(base, 'place.json'), encoding='utf-8') as f:
            home = json.load(f).get('home') or ''
    except (OSError, ValueError, AttributeError):
        return ''
    return home if os.path.isdir(home) else ''


HOME = (_placed(BASE) or BASE) if BASE else ''
CHARACTERS = os.environ.get('ANGEL_CHARACTERS_DIR') or (os.path.join(HOME, 'characters') if HOME else os.path.join(GAME, 'characters'))
DATA = os.environ.get('ANGEL_DATA_DIR') or (os.path.join(HOME, 'data') if HOME else os.path.join(GAME, 'data'))
MODELS = os.path.join(HOME, 'models', 'engine') if HOME else os.path.join(ENGINE, 'models')
LLM_MODELS = os.path.join(HOME, 'models', 'llm') if HOME else os.path.join(GAME, 'models', 'llm')
VOICE = os.path.join(ENGINE, 'voice')
