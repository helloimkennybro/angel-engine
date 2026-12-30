"""Her brain's speed on THIS computer, through the app's own backends: one engine per run, a few single replies, nothing in parallel.

    python tools/bench_brain.py --engine openvino --model <OpenVINO IR folder>
    python tools/bench_brain.py --engine llamacpp --model <file.gguf> --server-dir <folder with llama-server> [--threads N]

Messages are her real ones (persona prompt + few-shot + a user line). Reports, as one JSON line:
  cold_ttft_s     first word of a reply when nothing is cached (the whole ~1000-token prompt is read in)
  prime_s         reading her fixed prompt in at load (what the app now does before the first message)
  ttft_s          first word of the first message after priming (what a user waits for)
  next_ttft_s     first word of a follow-up message (the earlier turns are cached too)
  restore_s       the next launch: loading her saved prompt from disk instead of reading it in (llama.cpp; 'restored' or 'read')
  restored_ttft_s first word of the first message after that
  tok_s           writing speed (words of her reply per second, after the first)
Used by .github/workflows/bench-brain.yml on a hosted Windows machine (4 cores, no graphics card)."""
import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault('ANGEL_NO_TRANSLATOR', '1')

ap = argparse.ArgumentParser()
ap.add_argument('--engine', required=True, choices=('openvino', 'llamacpp'))
ap.add_argument('--model', required=True)
ap.add_argument('--server-dir', default='')
ap.add_argument('--label', default='')
args = ap.parse_args()

from engine import pack
from engine.llm.service import few_shot, persona_prompt

cfg = pack.switch('yuuka').cfg
base = [{'role': 'system', 'content': persona_prompt(cfg)}] + few_shot(cfg)
q1 = base + [{'role': 'user', 'content': '今日は数学の宿題がたくさんあって大変なんだ。どうすればいい？'}]
params = {'temperature': 0.7, 'top_p': 0.9, 'repetition_penalty': 1.08, 'max_tokens': 80,
          'stop': ['<|im_start|>user', '<|im_start|>assistant']}


def reply(backend, messages):
    t0 = time.perf_counter()
    first, n, text = None, 0, ''
    for piece in backend.stream_chat(messages, params):
        if first is None:
            first = time.perf_counter()
        n += 1
        text += piece
    t1 = time.perf_counter()
    return {'ttft_s': round(first - t0, 3), 'pieces': n, 'tok_s': round((n - 1) / max(1e-6, t1 - first), 2), 'text': text}


out = {'engine': args.engine, 'label': args.label or args.engine, 'cpus': os.cpu_count()}
t0 = time.perf_counter()
if args.engine == 'openvino':
    from engine.llm.openvino import OpenVINOBackend
    b = OpenVINOBackend(args.model)
else:
    from engine.llm.llamacpp import LlamaCppBackend
    b = LlamaCppBackend(args.model, 4096, server_dir=args.server_dir or None)
b.load()
out['load_s'] = round(time.perf_counter() - t0, 2)
out['runtime'] = b.status.get('runtime')
cold = reply(b, q1)                                   # nothing cached yet: the full prompt is read in
out['cold_ttft_s'], out['cold_tok_s'] = cold['ttft_s'], cold['tok_s']
b.unload()                                            # a fresh start, then the app's own order: load, prime, first message
time.sleep(3)
b.load()
t0 = time.perf_counter()
out['prime_how'] = b.prime(base + [{'role': 'user', 'content': 'x'}])
out['prime_s'] = round(time.perf_counter() - t0, 2)
r1 = reply(b, q1)
out['ttft_s'], out['tok_s'], out['reply'] = r1['ttft_s'], r1['tok_s'], r1['text']
q2 = q1 + [{'role': 'assistant', 'content': r1['text']}, {'role': 'user', 'content': 'ありがとう！じゃあ、まず何から始めればいい？'}]
r2 = reply(b, q2)
out['next_ttft_s'], out['next_tok_s'] = r2['ttft_s'], r2['tok_s']
b.unload()
time.sleep(3)
b.load()                                              # the next launch of the app
t0 = time.perf_counter()
out['restore_how'] = b.prime(base + [{'role': 'user', 'content': 'x'}])
out['restore_s'] = round(time.perf_counter() - t0, 2)
r3 = reply(b, q1)
out['restored_ttft_s'], out['restored_reply'] = r3['ttft_s'], r3['text']
b.unload()
print('RESULT ' + json.dumps(out, ensure_ascii=False), flush=True)
