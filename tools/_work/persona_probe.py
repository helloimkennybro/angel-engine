"""Persona check with the REAL brain (no voice, no window): a few ordinary messages, one sample each; prints each reply line with its
emotion tag, and whether the format and the tags are valid. CHARACTER=<id>. Run via run1.sh. The user judges the voice of the persona."""
import os, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME); os.chdir(GAME)
import engine.pack as pack
from engine.llm.service import LLMService, persona_prompt, few_shot, parse_bilingual_line
MSGS = ['Hi Camellia, I am back.', 'I was talking to my friend Alex all afternoon.', 'I have to go study now, bye.',
        'Can you help me with 2x + 6 = 20?', 'I am really tired today.', 'Do you like me?']
svc = LLMService(auto_load=False); svc.load_async()
while not svc.connected:
    time.sleep(0.2)
    if svc.error: sys.exit(svc.error)
cfg = pack.current().cfg
svc.config['params'] = dict(svc.config['params'], max_tokens=300)
allowed = set((cfg.get('expression', {}).get('EMOTIONS') or cfg.get('expression', {})).keys())
bad = tot = 0; used = {}
for q in MSGS:
    svc.submit([{'role': 'system', 'content': persona_prompt(cfg)}] + few_shot(cfg) + [{'role': 'user', 'content': q}]); ans = None
    while ans is None:
        for kind, val in svc.poll():
            if kind == 'done': ans = val
            if kind == 'error': ans = 'ERROR ' + val
        time.sleep(0.05)
    print('\nYOU: %s' % q)
    for l in (ans or '').split('\n'):
        if not l.strip(): continue
        p = parse_bilingual_line(l, allowed); tot += 1
        ok = bool(p.get('emotion') in allowed and p.get('japanese') and p.get('english')); bad += not ok
        used[p.get('emotion')] = used.get(p.get('emotion'), 0) + 1
        print('  %s [%s %s] %s  <>  %s' % ('ok ' if ok else 'BAD', p.get('emotion'), p.get('level'), p.get('japanese'), p.get('english')))
print('\n%d lines, %d malformed; tags used: %s' % (tot, bad, used))
