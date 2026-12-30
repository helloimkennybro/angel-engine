"""LLM settings and private API-key persistence."""

import json
import os
import tempfile

from engine.paths import DATA

CONFIG_PATH = os.path.join(DATA, 'llm.json')
SECRETS_PATH = os.path.join(DATA, 'secrets.json')

DEFAULT_CONFIG = {
    'provider': 'local',
    'backend': 'mlx',
    'repo_id': 'mlx-community/Qwen3-8B-4bit',
    'local_path': '',
    'api_provider': 'openai',
    'base_url': 'https://api.openai.com/v1',
    'api_model': '',
    'secret_name': 'openai',
    'params': {
        'temperature': 0.7, 'top_p': 0.9, 'repetition_penalty': 1.08,
        'max_tokens': 140, 'context': 4096,
        'stop': ['<|im_start|>user', '<|im_start|>assistant'],
    },
}


def default_config():
    """The settings of a fresh install on THIS computer: MLX is Apple-only, so a PC gets the same model as a GGUF for llama.cpp, and a
    computer with little memory the 4B one (engine/model_packs.json, which is also what the first start downloads)."""
    config = dict(DEFAULT_CONFIG)
    try:
        from engine.pkgmgr import models
        config.update(models.default_brain() or {})
    except Exception:                                # (an unreadable list: the built-in default)
        pass
    return config


def _read(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else default.copy()
    except (OSError, ValueError):
        return default.copy()


def _atomic_json(path, data, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix='.llm-', suffix='.tmp', dir=os.path.dirname(path))
    try:
        if mode is not None:
            if hasattr(os, 'fchmod'):                # (not on Windows: the user's own folder is private there already)
                os.fchmod(fd, mode)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write('\n')
        os.replace(temp, path)
        if mode is not None:
            os.chmod(path, mode)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def load_config():
    base = default_config()
    config = base.copy()
    saved = _read(CONFIG_PATH, {})
    config.update({k: v for k, v in saved.items() if k != 'params'})
    if config.get('repo_id') in ('mlx-community/Qwen3-0.6B-4bit',
                                   'prism-ml/Ternary-Bonsai-2-2B-gguf'):
        config.update(backend=base['backend'], repo_id=base['repo_id'], gguf_file=base.get('gguf_file', ''),
                      local_path='')
    params = DEFAULT_CONFIG['params'].copy()
    if isinstance(saved.get('params'), dict):
        params.update(saved['params'])
    config['params'] = params
    return config


def save_config(config):
    safe = {k: v for k, v in config.items() if k not in ('api_key', 'key', 'token')}
    _atomic_json(CONFIG_PATH, safe)


def load_secrets():
    return _read(SECRETS_PATH, {})


def save_secrets(secrets):
    _atomic_json(SECRETS_PATH, secrets, 0o600)

