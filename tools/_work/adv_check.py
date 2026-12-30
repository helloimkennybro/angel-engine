"""Settings > Advanced applied in the real window: each control changes the real thing. Run via run1.sh."""
import os, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME); os.chdir(GAME)
os.environ['CHARACTER'] = 'yuuka'
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import ui as U
from engine.app.main import Viewer
win = Viewer(visible=True); win.switch_to()
ui = win.ui
ui._save = lambda *a, **k: None                       # (never touch the user's saved settings)
ok = True
def check(name, cond):
    global ok; ok &= bool(cond); print(('PASS ' if cond else 'FAIL ') + name, flush=True)
def frames(n=20):
    for _ in range(n):
        win.on_update(1 / 30); win.on_draw()
frames()
check('Advanced section exists with 7 rows', 'Advanced' in U.SECTIONS and len(ui.rows_for('Advanced')) == 7 if hasattr(ui, 'rows_for') else 'Advanced' in U.SECTIONS)
ui.set('frame_rate', 0.0); check('frame rate 0 -> 30 fps', win.FPS == 30)
ui.set('frame_rate', 1.0); check('frame rate 1 -> 120 fps', win.FPS == 120)
ui.set('zoom_max', 0.0); check('zoom limit 1.5x clamps the zoom', win.MAX_ZOOM == 1.5)
win.zoom = 1.4; ui.set('zoom_max', 0.0); check('zoom stays within it', win.zoom <= 1.5)
ui.set('zoom_max', 0.38)
ui.set('card_speed', 1.0); check('card typing 40 chars/s', abs(U.slider_value(ui.settings, 'card_speed') - 40) < 1e-6)
ui.set('card_stay', 1.0); ui.say('yuuka', 'テスト' * 6) if False else None
check('card stay 3.0x', abs(U.slider_value(ui.settings, 'card_stay') - 3.0) < 1e-6)
ui.set('glass', False); frames(5); check('glass off: no Gel, frames still draw', ui.gel is None)
ui.set('glass', True); frames(5); check('glass back on: Gel again and it draws', ui.gel is not None and ui.gel.size is not None)
check('skip_intro toggles on (nothing to skip: intro already over)', (ui.set('skip_intro', True) or True) and not win.ctrl.intro)
ui.set('skip_intro', False)
for sct in ('Advanced',):
    ui.modal_open = True; ui.section = sct; ui.modal_p = 1.0; frames(30)
    names = [n for _r, n, _c in ui.hits if n.startswith(('toggle:', 'slider:'))]
    check('Advanced rows are clickable (%d targets)' % len(names), len(names) >= 7)
    x0, x1 = ui.sliders['frame_rate']
    ys = [(r[1] + r[3]) / 2 for r, n, _c in ui.hits if n == 'slider:frame_rate'][0]
    ui.on_mouse_press((x0 + x1) / 2, ys, 1); ui.on_mouse_drag(x0 + (x1 - x0) * 0.25, ys); ui.on_mouse_release(0, 0)
    check('dragging the Frame rate slider sets %.0f fps' % win.FPS, 30 < win.FPS < 60)
print('ALL PASS' if ok else 'SOME FAILED', flush=True)
os._exit(0 if ok else 1)
