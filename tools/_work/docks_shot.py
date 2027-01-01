"""Real-window screenshots of the 1.2 pieces: her MomoTalk dock (with a made-up texting exchange), the Library's categories, and
Settings > Appearance (the "hers" accent). No brain, no voice; works with the screen asleep (no caffeinate -d needed).

    taskpolicy -b nice -n 20 python3 tools/_work/docks_shot.py <prefix> [character]  ->  images/<prefix>_*.png
"""
import os
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
PREFIX = sys.argv[1] if len(sys.argv) > 1 else '1.2_docks'
CHAR = sys.argv[2] if len(sys.argv) > 2 else ''
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']


def screens_while_asleep():
    if sys.platform != 'darwin':
        return
    from ctypes import POINTER, byref, c_uint32
    from pyglet.display import cocoa
    from pyglet.libs.darwin.cocoapy import CGDirectDisplayID, quartz
    quartz.CGGetOnlineDisplayList.argtypes = [c_uint32, POINTER(CGDirectDisplayID), POINTER(c_uint32)]
    active = cocoa.CocoaDisplay.get_screens

    def get_screens(self):
        found = active(self)
        if found:
            return found
        ids, count = (CGDirectDisplayID * 32)(), c_uint32()
        quartz.CGGetOnlineDisplayList(32, ids, byref(count))
        return [cocoa.CocoaScreen(self, d) for d in list(ids)[:count.value]]
    cocoa.CocoaDisplay.get_screens = get_screens


screens_while_asleep()
from PIL import Image
import pyglet
sys.path.insert(0, os.path.join(GAME, 'tools'))
from behind import keep_behind  # noqa: E402
keep_behind()
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine.app import seed
print('seeded/updated', seed.seed_home(), flush=True)
from engine.app.main import Viewer

win = Viewer(visible=True)
win.FPS = 30
ui = win.ui
ui._save = lambda _n, _d: None
if CHAR:
    ui.settings['character'] = CHAR
    win.setting('character', CHAR)
pm = ui.pkgs
pm.refresh_catalog = lambda: None
pic = os.path.join(GAME, 'characters', 'yuuka_pajama', 'thumb.png')
dl = {'zip': {'url': 'https://example.invalid/x.zip', 'size': 40_000_000}}
pm._bundled += [
    {'id': 'camellia', 'name': 'Camellia', 'variant': 'Live2D', 'category': 'Wuthering Waves', 'author': 'shibutani', 'summary': 'From the catalog.', 'download': dl},
]
if os.environ.get('GLASS') == '0':                   # the flat look (Eco mode / glass off)
    ui.set_glass(False)
if os.environ.get('PREVIEW') == '1':                 # README pictures: the chat bar as with a brain on, no made-up Library entries
    type(ui).chat_enabled = property(lambda _s: True)
    _update = ui.update
    ui.update = lambda dt, status, *a, **k: _update(dt, ('ONLINE', 'ok') if status == ('VOICE OFF', 'off') else status, *a, **k)
else:
    pm._bundled.append({'id': 'demo_original', 'name': 'Someone new', 'variant': 'Original', 'tags': ['original'], 'author': 'A fan',
                        'summary': 'A made-up entry.', 'download': dl})
pm.version += 1


def shot(name):
    win.switch_to()
    win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    os.makedirs(os.path.join(GAME, 'images'), exist_ok=True)
    im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(os.path.join(GAME, 'images', f'{PREFIX}_{name}.png'))
    print('saved', name, flush=True)


def chat():
    ui.new_chat()
    ui.add('you', '今日の会議、何時からだっけ？')
    ui.cur['messages'][-1]['via'] = 'text'
    ui.add('yuuka', '15時からです。遅れないでくださいね。', english="It's at 3 pm. Please don't be late.", emotion='stern',
           raw='[stern 0.4] 15時からです。\n[stern 0.3] 遅れないでくださいね。')
    ui.cur['messages'][-1]['via'] = 'text'
    ui.add('you', '了解！ところで、あの領収書…')
    ui.cur['messages'][-1]['via'] = 'text'
    ui.add('yuuka', 'また何か買ったんですか？', english='Did you buy something again?', emotion='annoyed',
           raw='[annoyed 0.6] また何か買ったんですか？')
    ui.cur['messages'][-1]['via'] = 'text'
    ui.add('you', 'ちょっとだけ…')
    ui.cur['messages'][-1]['via'] = 'text'
    ui.waiting = True


def open_dock():
    docks = ui.docks()
    print('docks:', [d.id for d in docks], flush=True)
    if docks:
        ui.dock_open = docks[0].id


def ledger():
    docks = ui.docks()
    if len(docks) < 2:
        print('no ledger', flush=True)
        return
    ui.click('dockbtn:' + docks[1].id, 0)
    d = ui.open_dock()
    for amount, note in (('680', 'Coffee with the Seminar'), ('12,800', 'New keyboard'), ('9800', 'Game (limited edition)')):
        d.amount.set(amount)
        d.note.set(note)
        d.add()


state = {'t': None}


def watch(_dt):
    if state['t'] is None and not win.ctrl.intro:
        state['t'] = time.monotonic()
        S = pyglet.clock.schedule_once
        S(lambda _d: chat(), 0.3)
        S(lambda _d: shot('main'), 1.0)
        S(lambda _d: open_dock(), 1.2)
        S(lambda _d: shot('momotalk'), 2.6)
        S(lambda _d: (setattr(ui, 'waiting', False), ledger()), 2.8)
        S(lambda _d: shot('ledger'), 3.4)
        S(lambda _d: setattr(ui, 'dock_open', None), 3.5)
        S(lambda _d: (setattr(ui, 'modal_open', True), setattr(ui, 'section', 'Library')), 3.6)
        S(lambda _d: shot('library'), 5.0)
        S(lambda _d: setattr(ui, 'lib_category', 'Blue Archive'), 5.1)
        S(lambda _d: shot('library_ba'), 5.8)
        S(lambda _d: setattr(ui, 'section', 'Appearance'), 6.0)
        S(lambda _d: shot('appearance'), 7.0)
        S(lambda _d: pyglet.app.exit(), 7.4)
    elif state['t'] is not None and time.monotonic() - state['t'] > 30:
        pyglet.app.exit()


pyglet.clock.schedule_interval(watch, 0.1)
pyglet.clock.schedule_once(lambda _d: pyglet.app.exit(), 120)
pyglet.app.run()
