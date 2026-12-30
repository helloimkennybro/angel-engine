"""Real-window screenshots with isolated data: the chat drawer with the hover buttons, the thread header, Settings > Appearance (colour wheel).
Run via run1.sh only:  python3 tools/_work/ui_shot2.py <prefix>   ->  images/<prefix>_drawer|thread|appearance.png"""
import json, os, sys, tempfile, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
PREFIX = sys.argv[1] if len(sys.argv) > 1 else '60a_ui'
tmp = tempfile.mkdtemp(prefix='angel_shot2_'); os.environ['ANGEL_DATA_DIR'] = tmp
json.dump({'character': 'yuuka', 'skip_intro': True}, open(os.path.join(tmp, 'settings.json'), 'w'))
now = time.time()
conv = lambda i, t, a, b: {'id': i, 'title': t, 'created': now - 900, 'updated': now - 600, 'messages': [
    {'who': 'you', 'text': a, 'english': '', 'emotion': '', 't': now - 900}, {'who': 'yuuka', 'text': b, 'english': '', 'emotion': 'warm', 't': now - 880}]}
json.dump([conv('aaa', 'Algebra help', '2x+6=20?', 'x は7ですよ、先生。'), conv('bbb', 'Planning the week', 'help me plan', 'まずは優先順位を決めましょう。'),
           conv('ccc', 'Kanji practice', 'teach me', '今日は「椿」の字から。')], open(os.path.join(tmp, 'conversations.json'), 'w'))
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
from PIL import Image
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(visible=True); ui = win.ui
def shot(name):
    win.switch_to(); win.on_draw()
    w, h = win.get_framebuffer_size()
    Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4)).transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(os.path.join(GAME, 'images', '%s_%s.png' % (PREFIX, name)))
    print('saved', name, flush=True)
HOLD = {'name': None}
pyglet.clock.schedule_interval(lambda dt: HOLD['name'] and setattr(ui, 'hover', HOLD['name']), 0.01)
def later(t, fn): pyglet.clock.schedule_once(lambda dt: fn(), t)
def a():
    if win.ctrl.intro: win.skip_intro()
    ui.drawer_open = True; HOLD['name'] = 'conv:bbb'; later(2.5, b)
def b():
    shot('drawer'); ui.cur = ui.convs[0]; ui.view_ = 'thread'; HOLD['name'] = 'cvres:' + ui.cur['id']; later(1.0, c)
def c():
    shot('thread'); ui.drawer_open = False; HOLD['name'] = None; ui.modal_open = True; ui.section = 'Appearance'; later(2.0, d)
def d():
    shot('appearance'); pyglet.app.exit()
later(2.0, a)
pyglet.clock.schedule_once(lambda dt: (print('timeout'), pyglet.app.exit()), 90)
pyglet.app.run()
