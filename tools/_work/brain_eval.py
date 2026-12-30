"""Conversation quality + speed of a brain, with the app's own persona prompt and few-shot. usage: brain_eval.py <repo_id|bonsai> [character]
Plays the same short conversations on every model (greedy-ish sampler) and prints each reply, tokens/s and the load time. Normal priority."""
import os, sys, time, json
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
repo = sys.argv[1]; character = sys.argv[2] if len(sys.argv) > 2 else 'yuuka'
os.environ['CHARACTER'] = character
from engine import pack
from engine.llm.service import persona_prompt, few_shot
from engine.llm.hub import local_repo_path
cfg = pack.current().cfg
sysmsg = [{'role': 'system', 'content': persona_prompt(cfg)}] + few_shot(cfg)
TURNS = [
    ['[concerned 0.5] 先生、今日はお疲れではないですか？', "I'm fine. How about you? Are you tired?"],
    ['Hi!'],
    ['I failed my exam today...'],
    ['What did you have for lunch?'],
    ['Do you actually like me?'],
    ['Tell me something about your day.'],
]
import mlx.core as mx
from mlx_lm import load, stream_generate
from mlx_lm.sample_utils import make_sampler, make_logits_processors
t0 = time.time()
if repo == 'bonsai':                                  # the app's own brain, through the app's own service (its sampler settings and prefix cache)
    from engine.llm.service import LLMService
    svc = LLMService(auto_load=True)
    while not svc.connected: time.sleep(0.2)
    print('LOAD %.1f s' % (time.time() - t0), flush=True)
    for turn in TURNS:
        msgs = list(sysmsg)
        if turn[0].startswith('['):
            msgs += [{'role': 'assistant', 'content': turn[0]}, {'role': 'user', 'content': turn[1]}]; shown = turn[0] + '  ||  ' + turn[1]
        else:
            msgs += [{'role': 'user', 'content': turn[0]}]; shown = turn[0]
        svc.submit(msgs); out = ''; t = time.time(); n = 0
        while True:
            for kind, val in svc.poll():
                if kind == 'token': out += val; n += 1
                elif kind in ('done', 'error'): break
            else:
                time.sleep(0.01); continue
            break
        print('\nUSER: %s\nHER : %s\n      [%d pieces, %.1fs]' % (shown, out.strip().replace('\n', ' / '), n, time.time() - t), flush=True)
    raise SystemExit(0)
model, tok = load(local_repo_path(repo))
print('LOAD %.1f s' % (time.time() - t0), flush=True)
def render(messages):
    try:
        return tok.apply_chat_template(messages, add_generation_prompt=True, tokenize=False, enable_thinking=False)
    except TypeError:
        return tok.apply_chat_template(messages, add_generation_prompt=True, tokenize=False)
sampler = make_sampler(temp=0.7, top_p=0.9)
proc = make_logits_processors(repetition_penalty=1.08, repetition_context_size=64)
speeds = []
for turn in TURNS:
    msgs = list(sysmsg)
    if turn[0].startswith('['):                      # a seeded assistant line, then the user's answer
        msgs += [{'role': 'assistant', 'content': turn[0]}, {'role': 'user', 'content': turn[1]}]
        shown = turn[0] + '  ||  ' + turn[1]
    else:
        msgs += [{'role': 'user', 'content': turn[0]}]; shown = turn[0]
    out, last = '', None
    t = time.time(); first = None; n = 0
    for r in stream_generate(model, tok, render(msgs), max_tokens=110, sampler=sampler, logits_processors=proc):
        if first is None: first = time.time() - t
        out += r.text; n += 1; last = r
    dt = time.time() - t
    speeds.append(last.generation_tps if last else 0)
    print('\nUSER: %s\nHER : %s\n      [%d tok, first %.2fs, %.1f tok/s]' % (shown, out.strip().replace('\n', ' / '), n, first or 0, last.generation_tps if last else 0), flush=True)
print('\nMEAN %.1f tok/s' % (sum(speeds) / len(speeds)))
