"""Real window: the chat list's hover buttons: Resume makes a chat current, Export writes a text file, Delete asks twice. Isolated data + export dirs."""
import json, os, sys, tempfile, time
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
tmp = tempfile.mkdtemp(prefix='angel_chatbtn_'); exp = os.path.join(tmp, 'exports')
os.environ['ANGEL_DATA_DIR'] = tmp; os.environ['ANGEL_EXPORT_DIR'] = exp
json.dump({'character': 'yuuka', 'skip_intro': True}, open(os.path.join(tmp, 'settings.json'), 'w'))
now = time.time()
json.dump([{'id': 'aaa', 'title': 'Algebra help', 'created': now - 900, 'updated': now - 600, 'messages': [
              {'who': 'you', 'text': '2x+6=20?', 'english': '', 'emotion': '', 't': now - 900}, {'who': 'yuuka', 'text': 'x は7ですよ、先生。', 'english': 'x is 7, Sensei.', 'emotion': 'warm', 't': now - 880}]},
           {'id': 'bbb', 'title': 'Second chat', 'created': now - 300, 'updated': now - 100, 'messages': [
              {'who': 'you', 'text': 'hello', 'english': '', 'emotion': '', 't': now - 300}, {'who': 'yuuka', 'text': 'こんにちは。', 'english': 'Hello.', 'emotion': 'happy', 't': now - 290}]}],
          open(os.path.join(tmp, 'conversations.json'), 'w'))
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import arcade, pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(); ui = win.ui
ok = fail = 0
def check(name, cond, extra=''):
    global ok, fail
    ok += 1 if cond else 0; fail += 0 if cond else 1
    print(('PASS ' if cond else 'FAIL ') + name + ((' ' + str(extra)) if extra else ''), flush=True)
def later(t, fn): pyglet.clock.schedule_once(lambda dt: fn(), t)
def hit_center(name):
    rect = next((r for r, n, _ in reversed(ui.hits) if n == name), None)
    return None if rect is None else ((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2)
HOLD = {'name': None}
def move(x, y): win.on_mouse_motion(x * ui.scale, y * ui.scale, 0, 0)
pyglet.clock.schedule_interval(lambda dt: HOLD['name'] and setattr(ui, 'hover', HOLD['name']), 0.01)
def click(x, y):
    win.on_mouse_press(x * ui.scale, y * ui.scale, arcade.MOUSE_BUTTON_LEFT, 0); win.on_mouse_release(x * ui.scale, y * ui.scale, arcade.MOUSE_BUTTON_LEFT, 0)
def s1():
    if win.ctrl.intro: win.skip_intro()
    ui.drawer_open = True; ui.drawer_p = 1.0; ui.view_ = 'list'; ui.cur = None
    later(0.5, s2)
def s2():
    c = hit_center('conv:aaa'); check('the chats list shows both chats', c is not None and hit_center('conv:bbb') is not None)
    check('no buttons while the pointer is elsewhere', hit_center('cvres:aaa') is None)
    HOLD['name'] = 'conv:aaa'; later(0.3, lambda: s3(c))
def s3(c):
    check('hovering a chat shows its three buttons', all(hit_center(k + ':aaa') for k in ('cvres', 'cvexp', 'cvdel')))
    # export
    x, y = hit_center('cvexp:aaa'); click(x, y); later(0.3, s4)
def s4():
    files = os.listdir(exp) if os.path.isdir(exp) else []
    check('Export wrote one text file', len(files) == 1, files)
    if files:
        t = open(os.path.join(exp, files[0]), encoding='utf-8').read()
        check('it holds the chat and its subtitles', 'Algebra help' in t and 'x は7ですよ' in t and 'x is 7' in t)
    HOLD['name'] = 'conv:aaa'; later(0.3, s4b)
def s4b():
    x, y = hit_center('cvdel:aaa'); click(x, y)
    check('the first click on the bin only asks', len(ui.convs) == 2 and ui.del_ask and ui.del_ask[0] == 'aaa')
    HOLD['name'] = 'conv:aaa'; later(0.3, s4c)
def s4c():
    if os.environ.get('SHOT'):
        win.on_draw(); im = arcade.get_image(); r = hit_center('conv:aaa'); k = im.width / win.width
        l = int(0 * k); im.crop((0, 0, int(520 * k), int(win.height * k))).save(os.environ['SHOT']); print('saved', os.environ['SHOT'])
    s5()
def s5():
    x, y = hit_center('cvdel:aaa'); click(x, y); HOLD['name'] = None
    check('the second click deletes it', [c['id'] for c in ui.convs] == ['bbb'])
    saved = json.load(open(os.path.join(tmp, 'conversations.json'), encoding='utf-8'))
    check('and the deletion is saved', [c['id'] for c in saved] == ['bbb'])
    HOLD['name'] = 'conv:bbb'; later(0.3, s6)
def s6():
    x, y = hit_center('cvres:bbb'); click(x, y); HOLD['name'] = None; later(0.3, s7)
def s7():
    check('Resume makes the chat current', ui.cur is not None and ui.cur['id'] == 'bbb')
    check('and closes the drawer, ready to type', not ui.drawer_open and ui.field.focus)
    ui.drawer_open = True; ui.cur = ui.convs[0]; ui.view_ = 'thread'; later(0.4, s8)
def s8():
    c = hit_center('cvres:bbb'); check('an open chat has a Resume button in its header', c is not None)
    print('\n%d passed, %d failed' % (ok, fail)); win.close()
later(0.6, s1)
arcade.run()
