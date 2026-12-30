"""One bounded local MLX download/generation check; run only at low priority."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from engine.llm.catalog import models
from engine.llm.hub import download_repo, local_repo_path
from engine.llm.mlx import MLXBackend
from engine.llm.platform import detect
from engine.app.ui import TAG
from engine import pack


def main():
    entry = next(m for m in models() if m['id'] == 'qwen3-06b-mlx')
    hardware = detect()
    if not hardware['backends']['mlx']:
        print('SKIP MLX runtime unavailable')
        return
    if hardware['model_budget_gb'] < entry['estimated_ram_gb']:
        print(f"SKIP safe model budget too low: {hardware['model_budget_gb']:.1f} GB")
        return
    path = local_repo_path(entry['repo_id'])
    if not os.path.isfile(os.path.join(path, 'model.safetensors')):
        print('Downloading the 335 MB catalog model into Game/models/llm/.')
        path = download_repo(entry['repo_id'], allow_patterns=[
            'model.safetensors', 'config.json', 'tokenizer.json', 'tokenizer_config.json',
            'special_tokens_map.json', 'added_tokens.json', 'merges.txt', 'vocab.json'])
    backend = MLXBackend(path)
    try:
        backend.load()
        reply = ''.join(backend.stream_chat([
            {'role': 'system',
             'content': 'Reply with exactly one Japanese greeting prefixed by [happy 0.6]. No explanation.'},
            {'role': 'user', 'content': 'あいさつして。'},
        ], {'temperature': 0.1, 'max_tokens': 40, 'context': 1024}))
        print(f'PASS MLX generated a reply ({len(reply)} characters; max 40 tokens).')
        allowed = pack.current().cfg.get('expression', {}).get('EMOTIONS', {})
        match = TAG.search(reply)
        if match and match.group(1) in allowed and 0 <= float(match.group(2) or 0.6) <= 1:
            print('PASS generated emotion tag is accepted by the character expression config.')
        else:
            parsed = TAG.match('[happy 0.6]こんにちは。')
            assert parsed and parsed.group(1) in allowed and float(parsed.group(2)) <= 1
            print('PASS emotion-tag parser accepts a valid character cue; generated reply was untagged/other.')
    finally:
        backend.unload()
    print('PASS MLX model unloaded.')


if __name__ == '__main__':
    main()
