"""Real window: the chat list glides to where the wheel sends it (no jump), never overshoots, and a scroll set from elsewhere cancels the glide. Isolated data."""
import json, os, sys, tempfile, time
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
tmp = tempfile.mkdtemp(prefix='angel_scroll_'); os.environ['ANGEL_DATA_DIR'] = tmp
json.dump({'character': 'yuuka', 'skip_intro': True}, open(os.path.join(tmp, 'settings.json'), 'w'))
now = time.time()
json.dump([{'id': 'c%02d' % i, 'title': 'Chat number %d' % i, 'created': now - 9000 + i, 'updated': now - 100 * i, 'messages': [
    {'who': 'you', 'text': 'hi %d' % i, 'english': '', 'emotion': '', 't': now - 100 * i}, {'who': 'yuuka', 'text': 'こんにちは。', 'english': 'Hello.', 'emotion': '', 't': now - 100 * i}]} for i in range(14)],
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
def s1():
    if win.ctrl.intro: win.skip_intro()
    ui.drawer_open = True; ui.drawer_p = 1.0; ui.view_ = 'list'; later(0.6, s2)
def s2():
    r = ui.r_scroll; cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
    check('the list is longer than the view', ui.content_h.get('list', 0) > r[3] - r[1] + 100, ui.content_h.get('list'))
    ui.list_scroll = 0.0
    for _ in range(3): win.on_mouse_scroll(cx * ui.scale, cy * ui.scale, 0, -1.0)
    goal = ui.scroll_goal['list_scroll'][0]
    check('three wheel steps aim 84 points down', abs(goal - 84) < 0.5, goal)
    check('the list has not jumped there', ui.list_scroll < 5, ui.list_scroll)
    seen = []
    def sample(dt): seen.append(ui.list_scroll)
    pyglet.clock.schedule_interval(sample, 1 / 60)
    later(0.12, lambda: check('a little later it is part of the way', 5 < ui.list_scroll < goal, ui.list_scroll))
    def after():
        pyglet.clock.unschedule(sample)
        check('it arrives exactly', abs(ui.list_scroll - goal) < 0.01, ui.list_scroll)
        check('it never overshoots', max(seen) <= goal + 0.01, max(seen))
        check('it only moves forward while gliding', all(b >= a - 1e-9 for a, b in zip(seen, seen[1:])))
        for _ in range(2): win.on_mouse_scroll(cx * ui.scale, cy * ui.scale, 0, -1.0)
        ui.list_scroll = 0.0                                 # something else sets it (a new chat, a search): the glide is dropped
        later(0.2, lambda: (check('a scroll set from elsewhere cancels the glide', ui.list_scroll == 0.0 and 'list_scroll' not in ui.scroll_goal, ui.list_scroll),
                            print('\n%d passed, %d failed' % (ok, fail)), win.close()))
    later(0.8, after)
later(0.6, s1)
arcade.run()
