"""The Model page's Download also fetches the subtitle translator when it is missing (here: ensure() is faked, nothing is downloaded)."""
import os, sys, tempfile, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
os.environ.setdefault('ANGEL_DATA_DIR', os.path.join(tempfile.gettempdir(), 'angel_tr_fetch')); os.makedirs(os.environ['ANGEL_DATA_DIR'], exist_ok=True)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload', '--no-assets']
from engine.llm import translator
calls = []
translator.installed = lambda: bool(calls)
translator.ensure = lambda progress=None: calls.append(1) or time.sleep(0.2)
translator.warm = lambda: None
from engine.app import ui as U
U.AssistantUI._save = lambda self, _n, _d: None
from engine.app.main import Viewer
win = Viewer(visible=True); ui = win.ui
toasts = []; ui.toast = lambda t, *a, **k: toasts.append(t)
ok = fail = 0
def check(name, cond, extra=''):
    global ok, fail
    ok += 1 if cond else 0; fail += 0 if cond else 1
    print(('PASS ' if cond else 'FAIL ') + name + ((' ' + str(extra)) if extra else ''), flush=True)
ui._fetch_translator(); ui._fetch_translator()                  # twice: only one download
time.sleep(0.8)
check('the translator was fetched once', len(calls) == 1, calls)
check('the user is told it is ready', any('ready' in t for t in toasts), toasts)
ui._fetch_translator(); time.sleep(0.3)
check('nothing is fetched when it is already installed', len(calls) == 1)
translator.installed = lambda: False
translator.ensure = lambda progress=None: (_ for _ in ()).throw(RuntimeError('offline'))
ui._fetch_translator(); time.sleep(0.6)
check('a failed download is a toast, not a crash', any('Could not fetch' in t for t in toasts), toasts[-1:])
print('\n%d passed, %d failed' % (ok, fail)); win.close(); sys.exit(1 if fail else 0)
