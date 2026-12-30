"""One-shot profile of LowBitBackend.load phases and first-token latency.

Run only as: OMP_NUM_THREADS=1 taskpolicy -b nice -n 20 python lowbit_load_profile.py
"""

import json
import os
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)

import mlx.core as mx
import mlx_lm
import engine.llm.lowbit as lowbit
import engine.llm.repack as repack
from engine.llm.config import load_config
from engine.llm.hub import local_repo_path

events = []
t0 = None


def record(label, start, end):
    events.append({'label': label, 'start': start - t0, 'end': end - t0, 'seconds': end - start})


def wrap(module, name, label):
    if not hasattr(module, name):
        return None
    original = getattr(module, name)

    def wrapped(*args, **kwargs):
        start = time.monotonic()
        try:
            return original(*args, **kwargs)
        finally:
            record(label, start, time.monotonic())

    setattr(module, name, wrapped)
    return wrapped


def patch_shared(name, label):
    wrapped = wrap(repack, name, label)
    if wrapped is not None and hasattr(lowbit, name):
        setattr(lowbit, name, wrapped)


patch_shared('source_hash', 'source_hash')
patch_shared('source_fingerprint', 'source_fingerprint')
patch_shared('repack_cache', 'repack_cache')
wrap(mlx_lm, 'load', 'mlx_lm.load')
wrap(mx, 'eval', 'mx.eval')

config = load_config()
model_path = config.get('local_path') or local_repo_path(config.get('repo_id', ''))
backend = lowbit.LowBitBackend(model_path)
t0 = time.monotonic()
backend.load()
load_seconds = time.monotonic() - t0

chat_start = time.monotonic()
first_token_seconds = None
reply = ''
for piece in backend.stream_chat(
        [{'role': 'user', 'content': 'Hi'}],
        {'max_tokens': 1, 'temperature': 0.0, 'top_p': 1.0,
         'repetition_penalty': 1.0, 'stop': []}):
    if first_token_seconds is None:
        first_token_seconds = time.monotonic() - chat_start
    reply += piece
chat_seconds = time.monotonic() - chat_start

load_end = t0 + load_seconds


def contained(event, outer):
    return outer['start'] <= event['start'] and event['end'] <= outer['end'] + 1e-6


hash_events = [e for e in events if e['label'] in ('source_hash', 'source_fingerprint')]
repack_events = [e for e in events if e['label'] == 'repack_cache']
load_events = [e for e in events if e['label'] == 'mlx_lm.load']
eval_events = [e for e in events if e['label'] == 'mx.eval']

hash_seconds = sum(e['seconds'] for e in hash_events)
hash_inside_repack = sum(
    e['seconds'] for e in hash_events if any(contained(e, r) for r in repack_events))
repack_check_seconds = sum(e['seconds'] for e in repack_events) - hash_inside_repack
mlx_load_seconds = sum(e['seconds'] for e in load_events)
eval_in_load = sum(
    e['seconds'] for e in eval_events
    if not any(contained(e, l) for l in load_events) and e['end'] <= load_seconds + 1e-6)
eval_in_chat = sum(e['seconds'] for e in eval_events if e['start'] >= load_seconds - 1e-6)
other_seconds = load_seconds - (hash_seconds + repack_check_seconds
                                + mlx_load_seconds + eval_in_load)

summary = {
    'model_path': model_path,
    'loaded': backend.loaded,
    'load_total_seconds': round(load_seconds, 3),
    'hash_seconds': round(hash_seconds, 3),
    'hash_calls': len(hash_events),
    'repack_check_seconds': round(repack_check_seconds, 3),
    'mlx_lm_load_seconds': round(mlx_load_seconds, 3),
    'eval_seconds': round(eval_in_load, 3),
    'other_load_seconds': round(other_seconds, 3),
    'first_token_seconds': round(first_token_seconds, 3) if first_token_seconds is not None else None,
    'first_chat_total_seconds': round(chat_seconds, 3),
    'first_chat_eval_seconds': round(eval_in_chat, 3),
    'first_reply_length': len(reply),
    'event_counts': {label: sum(1 for e in events if e['label'] == label)
                     for label in ('source_hash', 'source_fingerprint', 'repack_cache',
                                   'mlx_lm.load', 'mx.eval')},
    'eval_durations': [round(e['seconds'], 3) for e in eval_events],
}
print(json.dumps(summary, indent=2))
backend.unload()
