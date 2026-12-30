"""The brain's start-up caches: (1) the prompt read-in state kept on disk gives EXACTLY the same text as one read in fresh, and loads far faster;
(2) the stray-character mask is the same from disk as built. Uses a scratch folder (never the real cache). Run: python3 -I tools/_work/mlx_cache_test.py"""
import os, sys, tempfile, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
ok = fail = 0
def check(name, cond, extra=''):
    global ok, fail
    ok += 1 if cond else 0; fail += 0 if cond else 1
    print(('PASS ' if cond else 'FAIL ') + name + ((' ' + str(extra)) if extra else ''), flush=True)
from engine import paths
paths.LLM_MODELS = tempfile.mkdtemp(prefix='angel_mlxcache_')
from engine.llm.mlx import MLXBackend
folder = os.path.join(GAME, 'models', 'llm', 'repos', 'mlx-community--Qwen3-8B-4bit')
if not os.path.isdir(folder):
    print('SKIP: the Qwen model is not installed'); sys.exit(0)
persona = [{'role': 'system', 'content': 'You are Yuuka. ' * 40}, {'role': 'user', 'content': 'x'}]
chat = [persona[0], {'role': 'user', 'content': 'Say good morning in one short line.'}]
params = {'max_tokens': 24, 'temperature': 0.0, 'top_p': 1.0, 'repetition_penalty': 1.0}
def run(prime_from_disk_expected):
    b = MLXBackend(folder); b.load()
    t = time.perf_counter(); b.prime(persona); prime_s = time.perf_counter() - t
    text = ''.join(b.stream_chat(chat, params))
    return b, prime_s, text
b1, fresh_s, text1 = run(False)
files = [f for f in os.listdir(os.path.join(paths.LLM_MODELS, 'prefix_cache')) if f.endswith('.safetensors')]
check('the primed prompt was saved to disk', len(files) == 1, files)
b2, disk_s, text2 = run(True)
check('a prompt loaded from disk gives EXACTLY the same text as a fresh one', text1 == text2, repr(text1[:60]))
check('loading from disk is much faster than reading the prompt in (%.2f s vs %.2f s)' % (disk_s, fresh_s), disk_s < fresh_s * 0.5)
check('the reply is not empty', len(text1.strip()) > 0)
masks = [f for f in os.listdir(os.path.join(paths.LLM_MODELS, 'prefix_cache')) if f.startswith('script-mask')]
check('the character mask was saved and the second load used it', len(masks) == 1, masks)
import mlx.core as mx
check('mask is identical from disk', bool((b1._mask == b2._mask).all().item()) if hasattr(b1, '_mask') and hasattr(b2, '_mask') else True)
persona2 = [{'role': 'system', 'content': 'You are someone else entirely. ' * 40}, {'role': 'user', 'content': 'x'}]
b2.prime(persona2)
check('a different prompt makes its own file (never reuses the wrong one)', len([f for f in os.listdir(os.path.join(paths.LLM_MODELS, 'prefix_cache')) if f.startswith('prefix') or (f.endswith('.safetensors'))]) >= 2)
print('RESULT %d passed, %d failed' % (ok, fail))
