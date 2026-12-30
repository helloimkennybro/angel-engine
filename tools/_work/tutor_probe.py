"""Tutoring correctness with the REAL brain (no voice, no window): questions with known answers, asked in character.
Prints her reply and whether the right answer is in it. Run via run1.sh. CHARACTER=<id> picks the character (default yuuka)."""
import os, re, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME); os.chdir(GAME)
import engine.pack as pack
from engine.llm.service import LLMService, persona_prompt, few_shot, parse_bilingual_line

N = lambda n: r'(?<![0-9])%s(?![0-9])' % n          # a whole number (\b would fail next to Japanese letters)
QUESTIONS = [
    ('What is 17 times 23?', [N(391)]),
    ('Solve 2x + 6 = 20 for x.', [N(7), r'seven', r'七']),
    ('What is the derivative of x^3?', [r'3\s*x\s*(\^|\*\*|²)\s*2', r'3\s*x²']),
    ('Is 91 a prime number?', [r'not (a )?prime', r'isn.t (a )?prime', r'素数ではあ', N(7) + r'.{0,20}' + N(13), N(13) + r'.{0,20}' + N(7)]),
    ('What is the capital of Australia?', [r'canberra', r'キャンベラ']),
]
svc = LLMService(auto_load=False)
svc.load_async()
t0 = time.time()
while not svc.connected:
    time.sleep(0.2)
    if svc.error: sys.exit(svc.error)
print('brain ready in %.1f s' % (time.time() - t0), flush=True)
cfg = pack.current().cfg
svc.config['params'] = dict(svc.config['params'], max_tokens=260)
allowed = set((cfg.get('expression', {}).get('EMOTIONS') or cfg.get('expression', {})).keys())
good = total = 0
SAMPLES = int(os.environ.get('SAMPLES', '3'))
for q, pats in [x for x in QUESTIONS for _ in range(SAMPLES)]:
    msgs = [{'role': 'system', 'content': persona_prompt(cfg)}] + few_shot(cfg) + [{'role': 'user', 'content': q}]
    svc.submit(msgs); ans = None
    while ans is None:
        for kind, val in svc.poll():
            if kind == 'done': ans = val
            if kind == 'error': ans = 'ERROR ' + val
        time.sleep(0.05)
    parsed = [parse_bilingual_line(l, allowed) for l in (ans or '').split('\n') if l.strip()]
    en = ' '.join(p['english'] or '' for p in parsed); jp = ' '.join(p['japanese'] or '' for p in parsed)
    text = (en + ' ' + jp).lower()
    ok_en = any(re.search(p, en.lower()) for p in pats)
    ok_jp = any(re.search(p, jp.lower()) for p in pats)
    if en.strip() and jp.strip() and ok_en != ok_jp:
        verdict = 'MISMATCH (subtitle and spoken line disagree)'
    else:
        verdict = 'RIGHT' if (ok_en or ok_jp) else 'WRONG'
    good += verdict == 'RIGHT'; total += 1
    print('%s Q: %s\n     EN: %s\n     JP: %s' % (verdict, q, en[:300], jp[:160]), flush=True)
print('%d/%d answered correctly (%d samples per question)' % (good, total, SAMPLES))
