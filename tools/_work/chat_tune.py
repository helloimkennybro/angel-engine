"""Conversation quality probe (real brain, no voice, no UI). Same messages, several sampler settings.
Run ONLY via run1.sh. Usage: chat_tune.py [config ...]  (configs: name=temp,top_p,rep  default below)"""
import os, sys, time, json
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME); os.chdir(GAME)
import engine.pack as pack
from engine.llm.service import LLMService, persona_prompt, few_shot, parse_bilingual_line

CONFIGS = {'rec': (1.12, 0.95, 1.1, 0.075, 50), 'mid': (0.85, 0.95, 1.1, 0.075, 50), 'calm': (0.6, 0.9, 1.1, 0.05, 40)}
chosen = sys.argv[1:] or list(CONFIGS)
USERS = ['おはよう、ユウカ', '今日は疲れたよ…', 'ユウカ、好きだよ', '今日の予算、足りるかな？']
MODEL = os.environ.get('MODEL')
svc = LLMService(auto_load=False)
if MODEL: svc.config.update(backend='lowbit', local_path=MODEL, repo_id='')
t_load = time.time()
cfg = pack.current().cfg
svc.load_async()
while not svc.connected:
    time.sleep(0.2)
    if svc.error:
        sys.exit(svc.error)
print('load %.1f s' % (time.time() - t_load), '| backend', svc.backend.status if svc.backend else None)
base = svc.config['params']
for name in chosen:
    t, p, r, mp, tk = CONFIGS[name]
    svc.config['params'] = dict(base, temperature=t, top_p=p, repetition_penalty=r, min_p=mp, top_k=tk, max_tokens=160,
                                stop=['<|eot_id|>', '<|start_header_id|>', '<|end_of_text|>'])
    print(f'\n=== {name}: temp {t} top_p {p} rep {r} min_p {mp} top_k {tk}')
    for u in USERS:
        msgs = [{'role': 'system', 'content': persona_prompt(cfg)}] + few_shot(cfg) + [{'role': 'user', 'content': u}]
        t0 = time.time(); svc.submit(msgs); ans = None
        while ans is None:
            for kind, val in svc.poll():
                if kind == 'done': ans = val
                if kind == 'error': ans = 'ERROR ' + val
            time.sleep(0.05)
        print(f'[{time.time() - t0:.1f}s] 先生: {u}\n  Yuuka: {ans}')
        allowed = set((cfg.get('expression', {}).get('EMOTIONS') or cfg.get('expression', {})).keys())
        for ln in [x for x in (ans or '').split('\n') if x.strip()]:
            r = parse_bilingual_line(ln, allowed); print('     ->', r['emotion'], r['level'], '|', r['japanese'], '|', r['english'])
