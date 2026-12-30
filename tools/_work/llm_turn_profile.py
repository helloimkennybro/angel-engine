"""One-shot end-to-end chat-turn profile (load + first real prompt turn).

Run ONLY as: OMP_NUM_THREADS=1 taskpolicy -b nice -n 20 python llm_turn_profile.py <label>
"""

import hashlib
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
from engine.llm.service import persona_prompt, few_shot
import engine.pack as pack

LABEL = sys.argv[1] if len(sys.argv) > 1 else 'run'
SNAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'llm_chat_snapshot.json')

if os.path.exists(SNAP):
    with open(SNAP, encoding='utf-8') as f:
        snapshot = json.load(f)
    messages = snapshot['messages']
else:
    cfg = pack.current().cfg
    messages = [{'role': 'system', 'content': persona_prompt(cfg)}] + few_shot(cfg)
    messages += [
        {'role': 'user', 'content': '今日の会計お願いできる？'},
        {'role': 'assistant', 'content': '[warm 0.4] もちろんです、先生。書類を確認しますね。 ⟨⟩ Of course, Sensei. Let me check the documents.'},
        {'role': 'user', 'content': 'ただいま'},
    ]
    snapshot = {'character': pack.current().id, 'messages': messages}
    with open(SNAP, 'w', encoding='utf-8') as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=1)

events = []
t0 = None


def record(label, start, end, **extra):
    events.append({'label': label, 'start': start - t0, 'end': end - t0,
                   'seconds': end - start, **extra})


def wrap(module, name, label, keep=None):
    if not hasattr(module, name):
        return
    original = getattr(module, name)

    def wrapped(*args, **kwargs):
        start = time.monotonic()
        try:
            return original(*args, **kwargs)
        finally:
            record(label, start, time.monotonic())

    setattr(module, name, wrapped)


wrap(repack, 'source_hash', 'source_hash')
wrap(repack, 'source_fingerprint', 'source_fingerprint')
wrap(repack, 'repack_cache', 'repack_cache')
if hasattr(lowbit, 'source_fingerprint'):
    lowbit.source_fingerprint = repack.source_fingerprint
if hasattr(lowbit, 'repack_cache'):
    lowbit.repack_cache = repack.repack_cache
wrap(mlx_lm, 'load', 'mlx_lm.load')
wrap(mx, 'eval', 'mx.eval')

sg_calls = []
original_stream_generate = mlx_lm.stream_generate


def stream_generate_wrapper(*args, **kwargs):
    start = time.perf_counter()
    call = {'start': start, 'responses': []}
    sg_calls.append(call)
    try:
        for response in original_stream_generate(*args, **kwargs):
            call['responses'].append({
                'text': getattr(response, 'text', ''),
                'prompt_tokens': getattr(response, 'prompt_tokens', None),
                'prompt_tps': getattr(response, 'prompt_tps', None),
                'generation_tokens': getattr(response, 'generation_tokens', None),
                'generation_tps': getattr(response, 'generation_tps', None),
                'finish_reason': getattr(response, 'finish_reason', None),
                't': time.perf_counter() - start,
            })
            yield response
    finally:
        call['seconds'] = time.perf_counter() - start


mlx_lm.stream_generate = stream_generate_wrapper

config = load_config()
model_path = config.get('local_path') or local_repo_path(config.get('repo_id', ''))
params = dict(config.get('params', {}))
backend = lowbit.LowBitBackend(model_path)
t0 = time.monotonic()
backend.load(messages)  # warm the per-turn prefix KV cache during load
load_seconds = time.monotonic() - t0
load_end = t0 + load_seconds

sg_calls_load = len(sg_calls)
events_load = list(events)

impl = module_impl = None

mx.random.seed(1234)
chat_start = time.monotonic()
first_token_seconds = None
pieces = []
token_times = []
for piece in backend.stream_chat(messages, params):
    now = time.monotonic()
    if first_token_seconds is None:
        first_token_seconds = now - chat_start
    pieces.append(piece)
    token_times.append(round(now - chat_start, 4))
chat_seconds = time.monotonic() - chat_start
reply = ''.join(pieces)

chat_call = sg_calls[-1] if len(sg_calls) > sg_calls_load else None
last = chat_call['responses'][-1] if chat_call and chat_call['responses'] else {}
prompt_tokens = last.get('prompt_tokens')
prompt_tps = last.get('prompt_tps')
prefill_seconds = (prompt_tokens / prompt_tps) if prompt_tokens and prompt_tps else None
gen_tokens = last.get('generation_tokens')
gen_tps = last.get('generation_tps')


def contained(event, outer):
    return outer['start'] <= event['start'] and event['end'] <= outer['end'] + 1e-6


hash_events = [e for e in events_load if e['label'] in ('source_hash', 'source_fingerprint')]
repack_events = [e for e in events_load if e['label'] == 'repack_cache']
load_events = [e for e in events_load if e['label'] == 'mlx_lm.load']
eval_events = [e for e in events_load if e['label'] == 'mx.eval']
hash_inside_repack = sum(e['seconds'] for e in hash_events
                         if any(contained(e, r) for r in repack_events))
repack_check_seconds = sum(e['seconds'] for e in repack_events) - hash_inside_repack
mlx_load_seconds = sum(e['seconds'] for e in load_events)
eval_in_load = sum(e['seconds'] for e in eval_events
                   if not any(contained(e, l) for l in load_events) and e['end'] <= load_seconds + 1e-6)

warmup = sg_calls[0] if len(sg_calls) > sg_calls_load else None
if warmup is None and sg_calls:
    warmup = None
# warmup calls are those started before load finished (event time check via monotonic t0)
t0_mono = t0
warmup_calls = [c for c in sg_calls[:sg_calls_load] if c['start'] - t0_mono <= load_seconds + 1e-6]
chat_calls = [c for c in sg_calls if c['start'] - t0_mono > load_seconds - 1e-6]
warmup_seconds = sum(c['seconds'] for c in warmup_calls)

summary = {
    'label': LABEL,
    'model_path': model_path,
    'character': snapshot.get('character'),
    'params': params,
    'loaded': backend.loaded,
    'load_total_seconds': round(load_seconds, 3),
    'hash_seconds': round(sum(e['seconds'] for e in hash_events), 3),
    'hash_calls': len(hash_events),
    'repack_check_seconds': round(repack_check_seconds, 3),
    'mlx_lm_load_seconds': round(mlx_load_seconds, 3),
    'eval_in_load_seconds': round(eval_in_load, 3),
    'warmup_stream_seconds': round(warmup_seconds, 3),
    'warmup_calls': len(warmup_calls),
    'other_load_seconds': round(load_seconds - (
        sum(e['seconds'] for e in hash_events) + repack_check_seconds
        + mlx_load_seconds + eval_in_load + warmup_seconds), 3),
    'prompt_tokens': prompt_tokens,
    'prefill_seconds': round(prefill_seconds, 3) if prefill_seconds is not None else None,
    'prompt_tps': round(prompt_tps, 1) if prompt_tps else None,
    'first_token_seconds': round(first_token_seconds, 3) if first_token_seconds is not None else None,
    'total_reply_seconds': round(chat_seconds, 3),
    'generation_tokens': gen_tokens,
    'generation_tps': round(gen_tps, 1) if gen_tps else None,
    'reply_chars': len(reply),
    'reply_sha256': hashlib.sha256(reply.encode('utf-8')).hexdigest(),
    'reply': reply,
    'piece_count': len(pieces),
    'first_piece_times': token_times[:8],
    'chat_stream_seconds': round(chat_call['seconds'], 3) if chat_call else None,
    'chat_responses': len(chat_call['responses']) if chat_call else 0,
    'eval_durations': [round(e['seconds'], 3) for e in eval_events],
}
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), f'llm_turn_profile_{LABEL}.json')
with open(out, 'w', encoding='utf-8') as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)
print(json.dumps(summary, ensure_ascii=False, indent=2))

# Greedy cached-vs-uncached equivalence check, after the measured turn so timings are unaffected.
def _greedy_reply(extra_params):
    call_params = dict(params, temperature=0.0, top_p=1.0, **extra_params)
    t = time.monotonic()
    first = None
    pieces = []
    for piece in backend.stream_chat(messages, call_params):
        if first is None:
            first = round(time.monotonic() - t, 3)
        pieces.append(piece)
    return ''.join(pieces), first

greedy_cached, greedy_cached_first = _greedy_reply({})
greedy_uncached, greedy_uncached_first = _greedy_reply({'_disable_prompt_cache': True})
print(json.dumps({
    'greedy_equal': greedy_cached == greedy_uncached,
    'greedy_cached_first_seconds': greedy_cached_first,
    'greedy_uncached_first_seconds': greedy_uncached_first,
    'greedy_reply': greedy_cached,
}, ensure_ascii=False))
backend.unload()
