"""Real-window no-voice checks for queued startup messages and per-line Yuuka expressions."""

import os
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
MODE_ARGS = sys.argv[1:]
sys.path.insert(0, GAME)
os.chdir(GAME)
sys.argv = ['run.py', '--no-voice']
sys.path.insert(0, os.path.join(GAME, 'tools', '_work'))
import iso_env
iso_env.isolate('yuuka', characters=False)          # (her expressions are Yuuka's: never the character that happens to be saved in the user's settings)

from PIL import Image
import arcade
import pyglet

from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer

STARTUP_ONLY = '--startup' in MODE_ARGS
win = Viewer(visible=True)
win.FPS = 30
win.ui._save = lambda _name, _data: None
win.ui.convs, win.ui.cur = [], None
if win.audio:
    win.audio.voice_gain = 0.0
    win.audio.music_gain = 0.0

started = time.monotonic()
sent = []
send_states = []
replies = []
shots = []
shot_count = 0
result_ok = False
second_scheduled = False
third_scheduled = False
observed = 0
original_submit = win.llm.submit
original_poll = win.llm.poll
original_finish = win._finish_reply
original_add = win.ui.add


def traced_submit(messages, extra=None):
    result = original_submit(messages, extra)
    print('TRACE llm.submit connected=', win.llm.connected, 'loading=', win.llm.loading,
          'result=', result, 'error=', win.llm.error)
    return result


def traced_poll():
    events = original_poll()
    for kind, value in events:
        if kind == 'token':
            continue
        print('TRACE llm.poll', kind, repr(value)[:220])
    return events


def traced_finish(text):
    print('TRACE _finish_reply raw=', repr(text))
    return original_finish(text)


def traced_add(who, text, *args, **kwargs):
    print('TRACE ui.add', who, repr(text), 'pending=', win.ui.pending,
          'waiting=', win.ui.waiting, 'controller=', win.ctrl.state, 'intro=', win.ctrl.intro)
    return original_add(who, text, *args, **kwargs)


win.llm.submit = traced_submit
win.llm.poll = traced_poll
win._finish_reply = traced_finish
win.ui.add = traced_add


def capture(path, label):
    global shot_count
    win.switch_to()
    win.on_draw()
    width, height = win.get_framebuffer_size()
    image = Image.frombytes('RGBA', (width, height), win.ctx.screen.read(components=4))
    image.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(path)
    weights = {name: round(state[0], 2) for name, state in win.ctrl.expr.emotions.items()}
    print('TRACE screenshot', label, 'dominant=', win.ctrl.expr.dominant,
          'weights=', weights, 'face=', win.ctrl.expr.face_layer(), 'state=', win.ctrl.state)
    shot_count += 1


def send_at(delay, text, label):
    def send(_dt):
        win.ui.field.set(text)
        print('TRACE send', label, 't=', round(time.monotonic() - started, 2),
              'connected=', win.llm.connected, 'loading=', win.llm.loading,
              'pending=', win.ui.pending, 'controller=', win.ctrl.state, 'intro=', win.ctrl.intro)
        win.ui.send()
        sent.append((label, text))
        send_states.append((label, win.llm.loading, win.ctrl.intro, win.ui.waiting))
        print('TRACE after send', label, 'waiting=', win.ui.waiting,
              'messages=', [(m['who'], m['text']) for m in win.ui.cur['messages']])
    pyglet.clock.schedule_once(send, delay)


def schedule_face_shots(index, label):
    paths = (f'60{chr(ord("a") + index * 2)}_{label}_1.png',
             f'60{chr(ord("a") + index * 2 + 1)}_{label}_2.png')
    for delay, name in zip((1.1, 1.8), paths):
        pyglet.clock.schedule_once(
            lambda _dt, n=name, l=label: capture(os.path.join(GAME, 'images', n), l), delay)
    shots.append(index)


def observe(_dt):
    global observed, result_ok, second_scheduled, third_scheduled
    conv = win.ui.cur or {'messages': []}
    new_replies = [m for m in conv['messages'] if m['who'] == 'yuuka']
    if len(new_replies) > observed:
        reply = new_replies[observed]
        replies.append(reply)
        observed = len(new_replies)
        print('TRACE reply', len(replies), 'emotion=', reply.get('emotion'),
              'raw=', repr(reply.get('raw')), 'face=', win.ctrl.expr.face_layer())
        if not STARTUP_ONLY:
            index = len(replies) - 1
            labels = ('scolding', 'compliment', 'worry')
            schedule_face_shots(index, labels[index])
            if len(replies) == 1:
                if not second_scheduled:
                    second_scheduled = True
                    win.ui.new_chat()
                    observed = 0
                    send_at(2.2, 'ユウカの髪、きれいだね', 'compliment')
            elif len(replies) == 2 and not third_scheduled:
                third_scheduled = True
                win.ui.new_chat()
                observed = 0
                send_at(2.2, '明日の試験、自信ない……', 'worry')
        elif len(replies) == 1 and len(sent) == 2:
            if not shots:
                capture(os.path.join(GAME, 'images', '60_startup_reply.png'), 'startup-reply')

    done = (not win.llm.busy and not win._active_chat and not win._chat_queue
            and win._chat_face is None and (win.voice is None or win._voice_chat_rid is None))
    if STARTUP_ONLY and len(replies) >= 2 and len(sent) == 2 and done:
        result_ok = (send_states[0][1] and send_states[1][2]
                     and [item['text'] for item in replies[:2]] != ['', ''])
        print(('PASS' if result_ok else 'FAIL'), 'startup replies',
              'send_states=', send_states,
              'messages=', [(m['who'], m['text']) for c in win.ui.convs for m in c['messages']],
              'replies=', [item.get('raw') for item in replies])
        win.close()
        return
    if not STARTUP_ONLY and len(replies) >= 3 and len(sent) == 3 and done and len(shots) == 3 \
            and shot_count == 6:
        records = [(item.get('emotion'), item.get('raw')) for item in replies[:3]]
        print('PASS held-out mood generations; send_states=', send_states,
              'replies=', records, 'screenshots=', shots)
        result_ok = True
        win.close()
        return
    if time.monotonic() - started > 120:
        print('FAIL timeout mode=', 'startup' if STARTUP_ONLY else 'moods',
              'connected=', win.llm.connected, 'loading=', win.llm.loading, 'busy=', win.llm.busy,
              'active=', bool(win._active_chat), 'queue=', len(win._chat_queue),
              'face_script=', bool(win._chat_face), 'controller=', win.ctrl.state, 'intro=', win.ctrl.intro,
              'sent=', sent, 'replies=', [item.get('raw') for item in replies])
        win.close()
        return
    pyglet.clock.schedule_once(observe, 0.1)


if STARTUP_ONLY:
    send_at(0.1, 'ただいま', 'first-message-within-1s')
    send_at(1.5, '何してるの？', 'message-during-opening')
    pyglet.clock.schedule_once(
        lambda _dt: capture(os.path.join(GAME, 'images', '60_loading_ellipsis.png'), 'loading-ellipsis'),
        0.7)
else:
    send_at(0.1, '昨日、徹夜でゲームしてた', 'scolding')
pyglet.clock.schedule_once(observe, 0.2)
arcade.run()
if not result_ok:
    raise SystemExit(1)
