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
import json
real = json.load(open(os.path.join(GAME, 'characters', 'yuuka', 'character.json'), encoding='utf-8'))
old = {k: v for k, v in real.items() if k not in ('theme', 'docks')}
old['ui'] = {'mine': 'a studio edit'}
json.dump(old, open(mine, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
check('an update adds her new sections (theme, docks) to a 1.0 file', run({'ANGEL_HOME': home}) == 1)
up = json.load(open(mine, encoding='utf-8'))
check('the new sections are the shipped ones', up.get('docks') == real.get('docks') and up.get('theme') == real.get('theme'))
check('and everything the user had stays theirs', up.get('ui') == {'mine': 'a studio edit'})
check('the launch after that changes nothing', run({'ANGEL_HOME': home}) == 0)
import subprocess as _sp
def _v120():                                        # the 1.2.0 file: its commit in the private snapshot, or in the public repo
    for ref in ('77148e9', '1399b14'):
        r = _sp.run(['git', '-C', GAME, 'show', ref + ':characters/yuuka/character.json'], capture_output=True, text=True)
        if r.returncode == 0:
            return json.loads(r.stdout)
    raise SystemExit('the 1.2.0 character.json is not in this repository')
v120 = _v120()
up['docks'] = v120['docks']
json.dump(up, open(mine, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
check('an untouched 1.2.0 docks section is updated to the new one', run({'ANGEL_HOME': home}) == 1
      and json.load(open(mine, encoding='utf-8')).get('docks') == real.get('docks'))
edited = json.load(open(mine, encoding='utf-8')); edited['docks'] = v120['docks']; edited['docks'][0]['title'] = 'My own title'
json.dump(edited, open(mine, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
check('but one the user edited stays theirs', run({'ANGEL_HOME': home}) == 0
      and json.load(open(mine, encoding='utf-8'))['docks'][0]['title'] == 'My own title')
print('\n%d passed, %d failed' % (ok, fail)); sys.exit(1 if fail else 0)
