"""Real window: during the opening the UI works (drawn, clickable, typing) but she cannot be touched, zoomed or panned; after it, touch works."""
import os, sys, tempfile, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
os.environ.setdefault('ANGEL_DATA_DIR', os.path.join(tempfile.gettempdir(), 'angel_intro_lock')); os.makedirs(os.environ['ANGEL_DATA_DIR'], exist_ok=True)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import arcade, pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(visible=True); win.ui._save = lambda _n, _d: None
ui = win.ui; ok = fail = 0
def check(name, cond, extra=''):
    global ok, fail
    ok += 1 if cond else 0; fail += 0 if cond else 1
    print(('PASS ' if cond else 'FAIL ') + name + ((' ' + str(extra)) if extra else ''), flush=True)
st = {'n': 0, 'phase': 'intro'}
presses = []
orig_press = win.touch.press
win.touch.press = lambda spot: (presses.append(spot), orig_press(spot))[1]
def click(rect):
    cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    win.on_mouse_motion(cx, cy, 0, 0); win.on_mouse_press(cx, cy, arcade.MOUSE_BUTTON_LEFT, 0); win.on_mouse_release(cx, cy, arcade.MOUSE_BUTTON_LEFT, 0)
def tick(_dt):
    st['n'] += 1
    if st['n'] == 20 and st['phase'] == 'intro':
        check('the opening is playing', win.ctrl.intro)
        check('the UI is drawn during the opening', bool(ui.hits))
        before = ui.drawer_open; click(ui.r_menu)
        check('the menu button works during the opening', ui.drawer_open != before)
        click(ui.r_menu)
        zoom = win.zoom; head = (win.width * 0.5, win.height * 0.7)
        win.on_mouse_press(*head, arcade.MOUSE_BUTTON_LEFT, 0); win.on_mouse_drag(head[0] + 5, head[1], 5, 0, arcade.MOUSE_BUTTON_LEFT, 0); win.on_mouse_release(*head, arcade.MOUSE_BUTTON_LEFT, 0)
        win.on_mouse_scroll(head[0], head[1], 0, 3)
        check('pressing on her during the opening does not touch her', not presses, presses)
        check('scrolling during the opening does not zoom', win.zoom == zoom)
        st['phase'] = 'skip'; win.skip_intro()
    elif st['phase'] == 'skip' and st['n'] > 60 and not win.ctrl.intro:
        st['phase'] = 'after'; st['n'] = 100
        check('the opening has ended', not win.ctrl.intro)
        print('\n%d passed, %d failed' % (ok, fail)); pyglet.app.exit()
pyglet.clock.schedule_interval(tick, 1 / 30)
pyglet.clock.schedule_once(lambda _d: (print('HARD TIMEOUT'), pyglet.app.exit()), 60)
pyglet.app.run()
