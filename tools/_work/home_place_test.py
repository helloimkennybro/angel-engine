"""Moving her files (engine/app/home_place.py): out of the standard folder and back, by copy (another drive / Windows) and by rename
(a Mac, same disk); the old copy goes at the next start; every process follows the pointer; the refusals; the uninstaller includes a
moved folder. Each step is a fresh process (engine/paths.py reads the pointer at import, as the app does). No window."""
import json, os, subprocess, sys, tempfile
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
ok = fail = 0


def check(n, c, extra=''):
    global ok, fail
    ok += bool(c); fail += (not c); print(('PASS ' if c else 'FAIL ') + n + ((' ' + str(extra)) if extra else ''), flush=True)


def py(code, base, **env):
    e = {k: v for k, v in os.environ.items() if not k.startswith('ANGEL_')}
    e.update(ANGEL_HOME=base, **env)
    r = subprocess.run([sys.executable, '-c', 'import sys; sys.path.insert(0, %r)\n' % G + code], env=e, capture_output=True, text=True)
    if r.returncode:
        print(r.stderr[-800:])
    return r.stdout.strip()


root = tempfile.mkdtemp(prefix='ae_place_')
base = os.path.join(root, 'std', 'Angel Engine')
for rel, data in (('data/settings.json', '{}'), ('characters/yuuka/character.json', '{}'), ('cache/pycache/x', 'c'),
                  ('models/engine/big.bin', 'x' * 300000)):
    os.makedirs(os.path.dirname(os.path.join(base, rel)), exist_ok=True)
    open(os.path.join(base, rel), 'w').write(data)
new = os.path.join(root, 'D', 'Angel Engine')
os.makedirs(os.path.dirname(new))
COPY = 'import types\nfrom engine.app import home_place as h\nh.sys = types.SimpleNamespace(platform="win32", executable=sys.executable, argv=[])\n'

check('refuses the same folder', py(COPY + 'print(h.check(%r))' % base, base).startswith('Her files are already'))
check('refuses a folder inside it', py(COPY + 'print(h.check(%r))' % os.path.join(base, 'data', 'x'), base).startswith('Pick a folder'))
other = os.path.join(root, 'busy'); os.makedirs(other); open(os.path.join(other, 'photo.jpg'), 'w').write('p')
check('refuses a folder with other files', py(COPY + 'print(h.check(%r))' % other, base).startswith('That folder already'))
check('picking D:\\ puts them in D:\\Angel Engine', py(COPY + 'print(h.target_for(%r))' % os.path.join(root, 'D'), base) == new)

seen = []
out = py(COPY + 'print(repr(h.move(%r, lambda d, t: None)))' % new, base)
check('move by copy: no error', out == "''", out)
check('the files are in the new folder', os.path.isfile(os.path.join(new, 'models', 'engine', 'big.bin'))
      and os.path.isfile(os.path.join(new, 'data', 'settings.json')))
check('the cache and pointer are not copied', not os.path.exists(os.path.join(new, 'cache')) and not os.path.exists(os.path.join(new, 'place.json')))
place = json.load(open(os.path.join(base, 'place.json')))
check('pointer + the old copy listed for cleanup', place['home'] == new and len(place['cleanup']) == 3, place)
check('place.txt for the Windows uninstaller', open(os.path.join(base, 'place.txt'), encoding='utf-8-sig').read().strip() == new)
got = json.loads(py('from engine import paths; import json; print(json.dumps([paths.HOME, paths.DATA, paths.MODELS, paths.CHARACTERS]))', base))
check('a fresh process follows the pointer (data, models, characters)', all(p.startswith(new) for p in got), got)
py('from engine.app import home_place; home_place.clean_up()', base)
check('next start: the old copy is gone, the cache stays', not os.path.exists(os.path.join(base, 'models')) and not os.path.exists(
    os.path.join(base, 'data')) and os.path.isdir(os.path.join(base, 'cache')))
check('...and the pointer keeps no cleanup', json.load(open(os.path.join(base, 'place.json')))['cleanup'] == [])
check('the new copy is untouched', os.path.getsize(os.path.join(new, 'models', 'engine', 'big.bin')) == 300000)
tg = py('from engine.app import uninstall; uninstall._standard_home = lambda: %r; print("|".join(uninstall.targets(False)))' % base, base)
check('Remove everything also deletes the moved folder', new in tg.split('|'), tg)

out = py(COPY + 'print(repr(h.move(%r)))' % base, base)
check('move back to the standard folder: no error', out == "''", out)
py('from engine.app import home_place; home_place.clean_up()', base)
check('back: files in the standard folder, the pointer gone',
      os.path.isfile(os.path.join(base, 'models', 'engine', 'big.bin')) and not os.path.exists(os.path.join(base, 'place.json'))
      and not os.path.exists(os.path.join(base, 'place.txt')))
check('back: the other copy is cleared', not os.path.exists(os.path.join(new, 'models')))
check('back: a fresh process uses the standard folder', py('from engine import paths; print(paths.HOME)', base) == base)

if sys.platform == 'darwin':
    mac = os.path.join(root, 'mac', 'Angel Engine'); os.makedirs(os.path.dirname(mac))
    out = py('from engine.app import home_place as h; print(repr(h.move(%r)))' % mac, base)
    check('Mac, same disk: a rename', out == "''" and os.path.isfile(os.path.join(mac, 'models', 'engine', 'big.bin'))
          and not os.path.exists(os.path.join(base, 'models')) and json.load(open(os.path.join(base, 'place.json')))['cleanup'] == [])

dead = subprocess.Popen([sys.executable, '-c', 'pass']); dead.wait()
import time
t = time.time(); py('from engine.app import home_place; home_place.clean_up()', base, ANGEL_WAIT_PID=str(dead.pid))
check('a restart waits for the old copy only while it runs', time.time() - t < 5, '%.1f s' % (time.time() - t))
check('a source checkout cannot move its files', py('from engine.app import home_place; print(home_place.movable())', '').startswith('This copy runs'))
print('RESULT %d passed, %d failed' % (ok, fail))
sys.exit(1 if fail else 0)
