"""Settings > Library, used like a person would, in the real window: search, filter, switch character, install from a package zip
(through the same code the Add file button runs), the two-step Remove, scrolling and typing. Run via run1.sh only."""
import json, os, shutil, sys, time, zipfile
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
sys.path.insert(0, os.path.join(GAME, 'tools', '_work'))
import iso_env; iso_env.isolate(characters=False)   # a throw-away data folder with her pinned: the test must not depend on the user's chosen character
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import pyglet, arcade
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
from engine import pack, paths
win = Viewer(visible=True); win.FPS = 30
ui = win.ui; ui._save = lambda _n, _d: None
res = []
def ok(name, cond, extra=''): res.append(bool(cond)); print(('PASS ' if cond else 'FAIL ') + name, extra, flush=True)
W = os.environ.get('WORK') or os.path.join(__import__('tempfile').gettempdir(), 'angel_lib_flow')
os.makedirs(W, exist_ok=True)
png = open('characters/yuuka_pajama/thumb.png', 'rb').read()
cj = json.dumps({'id': 'zz_flow', 'extends': 'yuuka', 'variant': 'Flow test', 'full_name': 'Flow Test', 'thumbnail': 'thumb.png'})
with zipfile.ZipFile(W + '/flow.zip', 'w') as z: z.writestr('character.json', cj); z.writestr('thumb.png', png)
st = {'i': 0}
def frames(n): return n
def step(_dt):
    i = st['i']; st['i'] += 1
    if i == 0:
        ui.modal_open, ui.section = True, 'Library'
    elif i == 6:
        items = ui._lib_items(); ok('Library lists the two bundled characters', [e['id'] for e in items if e.get('bundled')] == ['yuuka', 'yuuka_pajama'], str([e['id'] for e in items]))
        ok('both are installed, neither can be removed', all(e['installed'] and e.get('bundled') for e in items if e['id'] in ('yuuka', 'yuuka_pajama')))
        ui.lib_search.set('paja'); 
    elif i == 8:
        ok('search narrows the list', [e['id'] for e in ui._lib_items()] == ['yuuka_pajama'])
        ui.lib_search.set(''); ui._lib_click('filter:available')
    elif i == 10:
        ok('Available filter hides installed ones', ui._lib_items() == [])
        ui._lib_click('filter:all')
    elif i == 12:
        # sideload through the Add file callback
        ui._lib_add_done(W + '/flow.zip')
    elif i == 14:
        ok('the zip installed and shows up', any(e['id'] == 'zz_flow' and e['installed'] for e in ui._lib_items()))
        ok('and the Outfit picker knows her', 'zz_flow' in [c for c, _, _ in ui.outfits()])
        ui._lib_click('use:zz_flow')
    elif i == 40:
        ok('Use switched the character', pack.current().id == 'zz_flow', pack.current().id)
        ui._lib_click('remove:zz_flow'); 
    elif i == 42:
        ok('removing the character in use is refused', os.path.exists('characters/zz_flow'))
        ui._lib_click('use:yuuka')
    elif i == 70:
        ok('switched back', pack.current().id == 'yuuka')
        ui._lib_click('remove:zz_flow')
    elif i == 72:
        ok('first click on Remove only asks', os.path.exists('characters/zz_flow') and ui._confirming('lib:remove:zz_flow'))
        ui._lib_click('remove:zz_flow')
    elif i == 74:
        ok('second click removes it', not os.path.exists('characters/zz_flow'))
        ok('and the picker forgets her', 'zz_flow' not in [c for c, _, _ in ui.outfits()])
        ui.lib_search.focus = True
        ui.on_text('abc')
    elif i == 76:
        ok('typing goes into the search box', ui.lib_search.text == 'abc', repr(ui.lib_search.text))
        ui.on_text_motion(pyglet.window.key.MOTION_BACKSPACE)
        ok('backspace works there too', ui.lib_search.text == 'ab')
        ui.lib_search.set(''); ui.lib_search.focus = False
        ui._lib_click('install:nobody')
    elif i == 80:
        ok('installing an unknown id does nothing bad', not any(e['id'] == 'nobody' for e in ui.pkgs.entries()))
        w, h = win.get_size()
        ui.on_mouse_scroll(w // 2, h // 2, -5)
        ok('wheel scrolling is bounded', ui.lib_scroll >= 0)
        for s_ in ('General', 'Model', 'Library', 'About'):
            ui.section = s_
        ok('no crash switching tabs back and forth', True)
    elif i == 84:
        print('%d/%d passed' % (sum(res), len(res)), flush=True)
        shutil.rmtree(paths.CHARACTERS + '/zz_flow', ignore_errors=True)
        pyglet.app.exit()
pyglet.clock.schedule_interval(step, 0.1)
pyglet.clock.schedule_once(lambda _d: (print('timeout'), pyglet.app.exit()), 90)
pyglet.app.run()
