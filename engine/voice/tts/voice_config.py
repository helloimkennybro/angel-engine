"""A character's voice settings: the shipped voices/voice.json plus the user's own layer, voices/voice.user.json.

The user layer is written by the Studio's Voice tab and only ever holds what the user changed (the shipped file is never
edited). Plain Python, no engine imports: the voice process and the Studio both use it.

  voice.user.json
    "<emotion>": {"refs": [...], "caption": "...", "emoji": "..."}   per-key replacement of that emotion's preset; null removes it
    "_steps", "_duration_scale", "_ref_seconds", "_warmup", "_clip_name"   the same keys voice.json has, plus the sampler's
    "_datasets":   {"<name>": {"enabled": true, "note": "..."}}      supplementary clip sets the user added
    "_user_clips": {"<path under voices/>": {"duration": s, "transcript": "...", "dataset": "<name>", "base": true}}
A clip of an enabled dataset with "base": true joins the pool that tops up every reference (after her own clean clips)."""
import json
import os

AUDIO_EXT = ('.ogg', '.wav', '.mp3', '.flac', '.m4a')
PRIVATE = ('_about', '_user_clips', '_datasets')


def user_path(config_path):
    return os.path.splitext(config_path)[0] + '.user.json'


def read_json(path):
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def merge(shipped, user):
    out = dict(shipped)
    for k, v in user.items():
        if k in ('_user_clips', '_datasets'):
            out[k] = v
        elif k.startswith('_'):
            out[k] = v
        elif v is None:
            if k != 'neutral':
                out.pop(k, None)
        elif isinstance(v, dict):
            out[k] = {**shipped.get(k, {}), **v}
    return out


def load(config_path):
    """(merged settings, the user layer alone)."""
    user = read_json(user_path(config_path))
    return merge(read_json(config_path), user), user


def stamp(config_path):
    out = []
    for p in (config_path, user_path(config_path)):
        try:
            out.append(os.stat(p).st_mtime_ns)
        except OSError:
            out.append(0)
    return tuple(out)


def is_audio(name):
    return str(name).lower().endswith(AUDIO_EXT)


def clip_file(pattern, ref):
    """A reference as named in a preset -> a file name under voices/: a name with an audio extension is a file
    (shipped clips and the user's), anything else is a short name that the pattern ("Yuuka_%s.ogg") expands."""
    return ref if is_audio(ref) else pattern % ref


def active_user_clips(merged):
    """{path: info} of the user's clips whose dataset is switched on."""
    sets = merged.get('_datasets') or {}
    return {p: m for p, m in (merged.get('_user_clips') or {}).items()
            if sets.get(m.get('dataset'), {}).get('enabled', True)}
