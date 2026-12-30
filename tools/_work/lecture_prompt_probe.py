"""Does the brain ramble when lecture mode is switched on AFTER short replies are already in the chat? Same persona/few-shot/lecture text
as the app. usage: lecture_prompt_probe.py [variant]  (variant: asis | system | last)"""
import os, sys, time
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
sys.path.insert(0, os.path.join(G, 'tools', '_work'))
import iso_env; iso_env.isolate('yuuka', characters=False)
variant = sys.argv[1] if len(sys.argv) > 1 else 'asis'
from engine import pack
from engine.llm.service import persona_prompt, few_shot
from engine.app.lecture import lecture_style
from engine.llm.mlx import MLXBackend
from engine.llm.hub import local_repo_path
cfg = pack.current().cfg
b = MLXBackend(local_repo_path('mlx-community/Qwen3-8B-4bit')); b.load()
base = [{'role': 'system', 'content': persona_prompt(cfg)}] + few_shot(cfg)
hist = [{'role': 'user', 'content': 'Hi!'}, {'role': 'assistant', 'content': '[warm 0.5] こんにちは、先生。今日もよろしくお願いします。'},
        {'role': 'user', 'content': 'How was your day?'}, {'role': 'assistant', 'content': '[warm 0.5] 今日は予算の確認をしていました。'}]
q = 'Tell me about your day, I want to hear all of it.'
msgs = base + hist + [{'role': 'user', 'content': q}]
if variant == 'asis':
    msgs[-1] = dict(msgs[-1], content=q + '\n\n(' + lecture_style() + ')')
elif variant == 'system':
    msgs[0] = dict(msgs[0], content=msgs[0]['content'] + '\n\n' + lecture_style())
    msgs = msgs[:len(base)] + [{'role': 'user', 'content': q}]            # (the short earlier turns are not shown to it)
elif variant == 'last':
    msgs = base + [{'role': 'user', 'content': q + '\n\n(' + lecture_style() + ')'}]
out = ''.join(b.stream_chat(msgs, {'temperature': 0.7, 'top_p': 0.9, 'repetition_penalty': 1.08, 'max_tokens': 500}))
lines = [l for l in out.splitlines() if l.strip()]
print('VARIANT %s: %d lines, %d chars' % (variant, len(lines), len(out)))
for l in lines[:6]: print('  ', l[:110])
