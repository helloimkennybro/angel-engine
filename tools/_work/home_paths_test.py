"""Headless, stdlib only (runs in CI on Windows, macOS, Linux): ANGEL_HOME moves every user folder, and unset moves nothing."""
import os, subprocess, sys, tempfile
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
CODE = r'''
import os, sys
sys.path.insert(0, %r)
from engine import paths
from engine.llm import LLM_DIR
from engine.voice.tts import character_files as cf
print('|'.join([paths.DATA, paths.CHARACTERS, paths.MODELS, LLM_DIR, cf.MODELS, cf.OUTPUT, cf.CHARACTER]))
''' % GAME
def run(env):
    e = {k: v for k, v in os.environ.items() if not k.startswith('ANGEL_')}; e.update(env); e['PYTHONUTF8'] = '1'
    r = subprocess.run([sys.executable, '-c', CODE], env=e, capture_output=True, text=True, cwd=tempfile.gettempdir())
    assert r.returncode == 0, r.stderr[-400:]
    return r.stdout.strip().split('|')
ok = fail = 0
def check(name, cond, extra=''):
    global ok, fail
    ok += 1 if cond else 0; fail += 0 if cond else 1
    print(('PASS ' if cond else 'FAIL ') + name + ((' ' + str(extra)) if extra else ''), flush=True)
home = os.path.abspath(tempfile.mkdtemp(prefix='angel_home_'))
moved = run({'ANGEL_HOME': home})
names = ['DATA', 'CHARACTERS', 'engine MODELS', 'LLM_DIR', 'voice MODELS', 'voice OUTPUT', 'voice CHARACTER']
for n, p in zip(names, moved):
    check('%s is under ANGEL_HOME' % n, os.path.abspath(p).startswith(home), os.path.relpath(p, home))
plain = run({})
check('unset: every folder stays beside the code', all(os.path.abspath(p).startswith(GAME) for p in plain), [os.path.relpath(p, GAME) for p in plain][:3])
over = run({'ANGEL_HOME': home, 'ANGEL_DATA_DIR': os.path.join(home, 'elsewhere')})
check('ANGEL_DATA_DIR still wins for data and voice output', over[0].endswith('elsewhere') and over[5].startswith(over[0]), over[0][-12:])
print('\n%d passed, %d failed' % (ok, fail)); sys.exit(1 if fail else 0)
