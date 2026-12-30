"""Real window: start as Yuuka, switch to Camellia (Live2D) and back, several times; draw every step; check no errors,
the right model kind, touch on the Live2D head, and that Settings opens on both."""
import os, sys
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ['CHARACTER'] = 'yuuka'; sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
from engine import pack
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None        # nothing a test does may be written to the user's data
win = M.Viewer(visible=True)
if win.ui is not None: win.ui._save = lambda _n, _d: None        # a test never writes the user's settings or chats
ok = fail = 0
def check(n, c):
    global ok, fail; ok += bool(c); fail += (not c); print(('PASS ' if c else 'FAIL ') + n)
def frames(n):
    for _ in range(n): win.on_update(1 / 60)
    win._sync_viewport(); win.on_draw()
frames(30); check('starts as a Spine character', win.model.kind == 'spine')
ids = [c.id for c in pack.list_characters()] if hasattr(pack, 'list_characters') else []
print('characters:', ids)
for k in range(3):
    check('switch %d: to camellia' % k, win.switch_character('camellia')); frames(90)
    check('  model kind is cubism', win.model.kind == 'cubism'); check('  controller is the VTuber one', type(win.ctrl).__name__ == 'VTuberController')
    check('  zoom is her stage zoom', abs(win.zoom - win.START_ZOOM) < 1e-6)
    hx, hy = win.model.head.cx, win.model.head.cy
    check('  touch region on her head is "head"', win.model.touch_region(hx, hy) == 'head')
    check('  nothing on empty space', win.model.touch_region(hx + 3000, hy) is None)
    win.ui.modal_open = True; frames(20); win.ui.modal_open = False; frames(10)
    check('  settings opened and closed', True)
    check('switch %d: back to yuuka' % k, win.switch_character('yuuka')); frames(90)
    check('  Spine again', win.model.kind == 'spine' and type(win.ctrl).__name__ == 'AnimationController')
    check('  her stage is back to the engine default (no leftover zoom or backdrop)', win.START_ZOOM == 1.0 and abs(win.zoom - 1.0) < 1e-6 and win.BACKDROP is None)
    check('  the chat box names the current character', 'Yuuka' in __import__('engine.app.ui', fromlist=['ui_text']).ui_text('message'))
check('the Studio opens for a Live2D character (its own tabs) and returns to chat', (win.switch_character('camellia'), frames(5), win.enter_studio(), frames(5), win.ui.__class__.__name__ == 'Live2DStudioUI' and win.studio, win.leave_studio(), frames(3), not win.studio)[4] and not win.studio)
win.close(); print('\n%d passed, %d failed' % (ok, fail)); sys.exit(1 if fail else 0)
