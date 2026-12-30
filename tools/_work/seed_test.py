"""seed_home(): copies what is missing, never overwrites what the user has, does nothing in a source checkout. Headless, stdlib only."""
import os, subprocess, sys, tempfile
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
ok = fail = 0
def check(name, cond, extra=''):
    global ok, fail
    ok += 1 if cond else 0; fail += 0 if cond else 1
    print(('PASS ' if cond else 'FAIL ') + name + ((' ' + str(extra)) if extra else ''), flush=True)
CODE = 'import sys; sys.path.insert(0, %r); from engine.app import seed; print(seed.seed_home())' % GAME
def run(env):
    e = {k: v for k, v in os.environ.items() if not k.startswith('ANGEL_')}; e.update(env); e['PYTHONUTF8'] = '1'
    r = subprocess.run([sys.executable, '-c', CODE], env=e, capture_output=True, text=True, cwd=tempfile.gettempdir())
    assert r.returncode == 0, r.stderr[-300:]
    return int(r.stdout.strip())
check('a source checkout copies nothing', run({}) == 0)
home = tempfile.mkdtemp(prefix='angel_seed_')
n = run({'ANGEL_HOME': home})
check('the first launch copies the characters\' definition files', n > 5, '%d files' % n)
check('character.json is there', os.path.isfile(os.path.join(home, 'characters', 'yuuka', 'character.json')))
mine = os.path.join(home, 'characters', 'yuuka', 'character.json')
open(mine, 'w', encoding='utf-8').write('{"mine": true}')
check('a second launch copies nothing', run({'ANGEL_HOME': home}) == 0)
check('and never overwrites the user\'s edited file', open(mine, encoding='utf-8').read() == '{"mine": true}')
os.remove(mine)
check('a deleted file comes back on the next launch', run({'ANGEL_HOME': home}) == 1 and os.path.isfile(mine))
print('\n%d passed, %d failed' % (ok, fail)); sys.exit(1 if fail else 0)
