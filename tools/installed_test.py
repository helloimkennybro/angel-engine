"""End-to-end check of an INSTALLED Angel Engine: run it with the installed app's own Python. It starts the real app the way a user does
(first the setup window when something is missing), sends her one message, and waits for the reply, its subtitle and her voice.

    <install>/python/python(.exe) tools/installed_test.py --app <install>/app --shots <folder> [--minutes 10]

ANGEL_HOME must point at a throw-away folder. ANGEL_FIRSTRUN_AUTO=1 lets the setup window download everything by itself.
One message, one spoken reply. Exit status 0 when everything arrived.
--lecture: lecture mode instead (a long explanation spoken while she writes); passes when LECTURE_PARTS spoken parts finished with no
voice or brain error, and logs when each part finished (a stall shows as a long gap)."""
import argparse
import os
import sys
import time

ap = argparse.ArgumentParser()
ap.add_argument('--app', required=True)
ap.add_argument('--shots', required=True)
ap.add_argument('--minutes', type=float, default=10)
ap.add_argument('--loud', action='store_true', help='let the sound out of the speakers')
ap.add_argument('--lecture', action='store_true', help='test lecture mode')
ap.add_argument('--texting', action='store_true', help='after the first reply, text her in her messenger dock (MomoTalk): she must answer '
                'in bubbles without speaking')
ap.add_argument('--follow-up', type=float, default=0, help='send a second message this many seconds after the first reply (timed too)')
ap.add_argument('--first-delay', type=float, default=0.0, help='seconds to wait after the intro before the first message')
args = ap.parse_args()
assert os.environ.get('ANGEL_HOME'), 'set ANGEL_HOME to a throw-away folder first'
shots, app = os.path.abspath(args.shots), os.path.abspath(args.app)
os.makedirs(shots, exist_ok=True)
os.chdir(app)
sys.path[0] = app
sys.argv = ['run.py']
t0 = time.monotonic()


def no_app_nap():
    """macOS: keep this process running at full pace with the screen asleep (no App Nap, timers not slowed), without keeping the
    display on: NSProcessInfo beginActivity with 'user initiated' + 'latency critical', but not 'idle display sleep disabled'.
    Returns the activity (keep it alive) or None. Off macOS it does nothing."""
    if sys.platform != 'darwin':
        return None
    import ctypes
    import ctypes.util
    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library('objc'))
    ctypes.cdll.LoadLibrary('/System/Library/Frameworks/Foundation.framework/Foundation')
    objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]
    send = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(('objc_msgSend', objc))
    send_s = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p)(('objc_msgSend', objc))
    send_a = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint64, ctypes.c_void_p)(('objc_msgSend', objc))
    sel = objc.sel_registerName
    info = send(objc.objc_getClass(b'NSProcessInfo'), sel(b'processInfo'))
    why = send_s(objc.objc_getClass(b'NSString'), sel(b'stringWithUTF8String:'), b'Angel Engine installed test')
    user_initiated, latency_critical = 0x00FFFFFF, 0xFF00000000     # (NSActivityIdleDisplaySleepDisabled, 1 << 40, is left out)
    activity = send_a(info, sel(b'beginActivityWithOptions:reason:'), user_initiated | latency_critical, why)
    send(activity, sel(b'retain'))
    return activity


def screens_while_asleep():
    """macOS lists no *active* display while the screen sleeps, so pyglet could not open a window at all: fall back to the online
    ones (a sleeping display is still online). Off macOS, or with the screen on, nothing changes."""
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


_activity = no_app_nap()
screens_while_asleep()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from behind import keep_behind  # noqa: E402
keep_behind()                                        # (the test window opens behind the user's work, no focus taken)


def say(*a):
    print('[%6.1f s]' % (time.monotonic() - t0), *a, flush=True)


from engine.app import seed
seed.seed_home()
from asset_downloader import ensure_for_launch
ensure_for_launch()
say('setup finished; her files and the models are here')
from engine.pkgmgr import models
assert not models.needs(), 'something is still missing: %s' % [n[:2] for n in models.needs()]

import arcade
import pyglet
from PIL import Image
from engine.app.audio import Audio
if not args.loud:
    Audio.VOICE_VOLUME = Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer

win = Viewer(visible=True)
say('window open:', win.ctx.info.RENDERER, '| GL', win.ctx.gl_version, '| voice process:', win.voice is not None)
seen, first, end = {}, {}, time.monotonic() + args.minutes * 60
opened, VOICE_LIMIT = time.monotonic(), 15 * 60      # her voice took ~2.5 min on a 2-core machine; 15 min means it hangs
LECTURE_PARTS = 3
parts_seen = {'n': 0}
_chunk_play = win.voice.on_chunk_play if win.voice is not None else None


def _heard(rid, text):
    """Her voice starts playing a chunk: the first one after the message is "first sound" (what the user waits for)."""
    if 'sent' in first and 'first_sound' not in first:
        mark('first_sound', 'first sound: %.2f s after the message was sent' % (time.monotonic() - first['sent']))
    if _chunk_play:
        _chunk_play(rid, text)


if win.voice is not None:
    win.voice.on_chunk_play = _heard
if args.lecture:
    win.ui.settings['lecture'] = True
    win.setting('lecture', True)


def capture(name):
    win.switch_to()
    win.on_draw()
    im = Image.frombytes('RGBA', win.get_framebuffer_size(), win.ctx.screen.read(components=4)).transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB')
    im.thumbnail((1400, 1400))
    im.save(os.path.join(shots, name + '.png'))
    return len(im.resize((64, 64)).getcolors(4096) or range(4097))      # how many different colours: a black window has one


def mark(key, *text):
    if key not in first:
        first[key] = time.monotonic()
        say(*text)


def watch(_dt):
    if win.voice is not None and win.voice.ready.is_set():
        mark('voice', 'voice ready:', {k: win.voice.info.get(k) for k in ('device', 'load_s', 'warm_s')})
    if win.voice is not None and win.voice.proc.poll() is not None:
        say('FAIL the voice process ended with', win.voice.proc.returncode)
        diagnose()
        return win.close()
    if win.llm.connected:
        mark('brain', 'brain ready:', win.llm.config.get('backend'), win.llm.config.get('repo_id'))
    if 'voice' in first and 'brain' in first and not win.ctrl.intro and 'sent' not in first:
        first.setdefault('intro_over', time.monotonic())
    if 'intro_over' in first and 'sent' not in first and time.monotonic() - first['intro_over'] >= args.first_delay:
        seen['colours'] = capture('installed_1_ready')
        win.ui.field.set('二次方程式の解き方を、例を一つ使って順番に詳しく説明して。' if args.lecture else 'こんにちは、ユウカ！')
        win.ui.send()
        mark('sent', 'message sent')
    if 'sent' in first and getattr(win, '_chat_tokens', 0) > 0:
        mark('first_word', 'first word (TTFT): %.2f s after the message was sent' % (time.monotonic() - first['sent']))
    if 'sent' in first and args.lecture:
        rid = (win._lecture or {}).get('rid') or win._lecture_log.get('rid')
        done = win.voice.parts_done.get(rid, 0) if rid is not None else 0
        if done > parts_seen['n']:
            parts_seen['n'] = done
            say('lecture: part %d spoken (%d lines written so far, brain %s)' % (done, len(win._lecture_log.get('lines') or []),
                                                                                 'writing' if win.llm.busy else 'done'))
        st = win.voice.stats.get(rid) if rid is not None else None
        if st and st.get('op') == 'error':
            say('FAIL voice error:', st)
            return win.close()
        if done >= LECTURE_PARTS or (rid is not None and win._lecture is None and not win.llm.busy and done >= 1 and rid not in win.voice.requests):
            seen.update(reply='lecture', english='-', spoken={'parts': done})
            capture('installed_2_lecture')
            mark('shot2', 'lecture ok: %d parts' % done)
            win.llm.stop()
            pyglet.clock.schedule_once(lambda _d: win.close(), 1.0)
            return
    elif 'sent' in first:
        if getattr(win, '_chat_tokens', 0) > 0:
            mark('first_word', 'first word (TTFT): %.2f s after the message was sent' % (time.monotonic() - first['sent']))
        for m in (win.ui.cur or {'messages': []})['messages']:
            if m['who'] == 'yuuka' and m.get('text'):
                seen['reply'] = m['text']
                mark('reply', 'reply: %s' % m['text'])
                if m.get('english'):
                    seen['english'] = m['english']
                    mark('english', 'subtitle: %s' % m['english'])
        for rid, st in list(win.voice.stats.items()) if 'reply' in seen else ():          # (not her greeting)
            if st.get('op') == 'error':
                say('FAIL voice error:', st)
                return win.close()
            seen['spoken'] = st
            mark('spoken', 'voice finished:', {k: v for k, v in st.items() if not isinstance(v, (list, dict))})
        if 'spoken' in seen and 'english' in seen and 'shot2' not in first:
            capture('installed_2_reply')
            mark('shot2', 'done')
            if args.texting:
                pyglet.clock.schedule_once(lambda _d: texting(), 3.0)
            elif args.follow_up:
                pyglet.clock.schedule_once(lambda _d: follow_up(), args.follow_up)
            else:
                settings_tour()
            return
    if win.llm.error:
        mark('llm_error', 'brain error:', win.llm.error)
    proc = getattr(win.voice, 'proc', None)
    if 'voice' not in first and 'sent' not in first and time.monotonic() - opened > VOICE_LIMIT:
        say('FAIL her voice was not ready %d min after the window opened' % (VOICE_LIMIT // 60))
        diagnose()
        return win.close()
    if proc is not None and proc.poll() is not None and 'voice' not in first:
        say('FAIL her voice process ended with code %s before it was ready' % proc.returncode)
        diagnose()
        return win.close()
    if time.monotonic() > end:
        capture('installed_timeout')
        say('FAIL out of time; have', sorted(first), 'brain error:', win.llm.error)
        diagnose()
        return win.close()
    pyglet.clock.schedule_once(watch, 0.25)


def follow_up():
    """A second message after a pause (her quiet-time work, such as the read-back check loading, has run by then): timed the same way."""
    conv = win.ui.cur or {'messages': []}
    before = len(conv['messages'])
    win.ui.field.set('予算の話、少しだけ聞いてくれる？')
    win.ui.send()
    sent = time.monotonic()
    say('follow-up sent')

    def check(_dt):
        msgs = (win.ui.cur or {'messages': []})['messages']
        got = [m for m in msgs[before:] if m['who'] == 'yuuka' and m.get('text')]
        if got:
            say('follow-up reply after %.1f s: %s' % (time.monotonic() - sent, got[-1]['text']))
            settings_tour()
        elif time.monotonic() - sent > 120:
            say('FAIL no follow-up reply in 2 min')
            seen.pop('reply', None)
            win.close()
        else:
            pyglet.clock.schedule_once(check, 0.25)
    pyglet.clock.schedule_once(check, 0.25)


def texting():
    """Her messenger dock, as a user uses it: open it from its button, type, Enter. Her answer must come back as a text (in the
    dock's bubbles), with no voice request made for it."""
    ui = win.ui
    docks = ui.docks()
    if not docks:
        say('FAIL she has no dock')
        seen.pop('reply', None)
        return win.close()
    ui.click('dockbtn:' + docks[0].id, 0)
    d = ui.open_dock()
    before = len((ui.cur or {'messages': []})['messages'])
    voiced = set(win.voice.requests) | set(win.voice.stats)
    d.input.set('今日の予定、教えて')
    d.enter()
    sent = time.monotonic()
    say('text sent in', d.title)

    def check(_dt):
        msgs = (ui.cur or {'messages': []})['messages']
        got = [m for m in msgs[before:] if m['who'] == 'yuuka' and m.get('text')]
        if got and time.monotonic() - sent > 1.0:
            new_voice = (set(win.voice.requests) | set(win.voice.stats)) - voiced
            m = got[-1]
            say('text reply after %.1f s (%d bubbles): %s' % (time.monotonic() - sent, len(m.get('raw', '').splitlines()) or 1, m['text']))
            if m.get('via') != 'text' or new_voice:
                say('FAIL the text reply was %s, voice requests %s' % (m.get('via'), sorted(new_voice)))
                seen.pop('reply', None)
            capture('installed_5_texting')
            pyglet.clock.schedule_once(lambda _d: ledger(), 1.0)
        elif time.monotonic() - sent > 120:
            say('FAIL no text reply in 2 min')
            seen.pop('reply', None)
            win.close()
        else:
            pyglet.clock.schedule_once(check, 0.25)
    pyglet.clock.schedule_once(check, 0.25)


def ledger():
    """Her second dock, if she has one (Yuuka's ledger): one expense, and her comment on it must be spoken by her voice."""
    ui = win.ui
    docks = [d for d in ui.docks() if d.kind == 'ledger']
    if not docks:
        return settings_tour()
    ui.click('dockbtn:' + docks[0].id, 0)
    d = ui.open_dock()
    before = set(win.voice.requests) | set(win.voice.stats)
    d.amount.set('1500')
    d.note.set('Installed test')
    d.add()
    added = time.monotonic()
    say('ledger entry added; she says:', d.said)

    def check(_dt):
        new = [r for r in win.voice.stats if r not in before]
        if new:
            st = win.voice.stats[new[-1]]
            say('ledger line spoken: first sound after %.2f s' % st.get('first_chunk_s', -1) if st.get('op') == 'done' else 'FAIL ledger line: %s' % st)
            if st.get('op') != 'done':
                seen.pop('reply', None)
            d.entries = [e for e in d.entries if e.get('note') != 'Installed test']
            d._save()
            capture('installed_6_ledger')
            pyglet.clock.schedule_once(lambda _d: settings_tour(), 1.0)
        elif time.monotonic() - added > 30:
            say('FAIL her ledger line was not spoken in 30 s')
            seen.pop('reply', None)
            settings_tour()
        else:
            pyglet.clock.schedule_once(check, 0.25)
    pyglet.clock.schedule_once(check, 0.25)


def settings_tour():
    """Settings as a user opens it: Scene (menu music) and Voice & Mic (voice quality), one picture each; then close."""
    say('music playing:', os.path.basename(getattr(win.audio, 'wanted', '') or '') or None)
    steps = [('Scene', 'installed_3_scene'), ('Voice & Mic', 'installed_4_voice')]

    def step(_dt, i=0):
        if i:
            capture(steps[i - 1][1])
        if i == len(steps):
            win.ui.modal_open = False
            pyglet.clock.schedule_once(lambda _d: win.close(), 1.0)
            return
        win.ui.modal_open, win.ui.section = True, steps[i][0]
        pyglet.clock.schedule_once(lambda d: step(d, i + 1), 1.5)
    step(0)


def diagnose():
    """After a failure: the voice process's state and the ends of its log and of the launch timeline."""
    from engine import paths
    proc = getattr(win.voice, 'proc', None)
    say('voice process:', None if proc is None else 'pid %s, exit code %s' % (proc.pid, proc.poll()))
    for name in (os.path.join('voice', 'voice_server.log'), 'launch_timeline.log'):
        path = os.path.join(paths.DATA, name)
        try:
            with open(path, encoding='utf-8', errors='replace') as f:
                tail = f.read()[-6000:]
        except OSError as ex:
            tail = '(%s)' % ex
        print('----- end of %s -----\n%s\n-----' % (path, tail), flush=True)


pyglet.clock.schedule_once(watch, 0.25)
arcade.run()
want = {'reply', 'english', 'spoken'}
ok = want <= set(seen) and seen.get('colours', 0) > 20
say('PASS' if ok else 'FAIL', 'picture colours %s, missing %s' % (seen.get('colours'), sorted(want - set(seen))))
sys.stdout.flush()
os._exit(0 if ok else 1)                       # (the app's helper processes are its own business; this one only reports)
