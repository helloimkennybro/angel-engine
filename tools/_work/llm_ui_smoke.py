"""Real-window, no-voice smoke: connect the downloaded model, send via AssistantUI, capture two frames."""

import os
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
sys.argv = ['run.py', '--no-voice']

from PIL import Image
import arcade
import pyglet

from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer


win = Viewer(visible=True)
win.FPS = 30
win.ui._save = lambda _name, _data: None
if win.audio:
    win.audio.voice_gain = 0.0
    win.audio.music_gain = 0.0
win.llm.config['params'].update({
    'temperature': 0.5, 'top_p': 0.85, 'repetition_penalty': 1.15,
    'max_tokens': 120, 'context': 2048,
})
started = time.monotonic()
sent = False


def screenshot(path):
    win.switch_to()
    win.on_draw()
    width, height = win.get_framebuffer_size()
    image = Image.frombytes('RGBA', (width, height), win.ctx.screen.read(components=4))
    image.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(path)
    print('Saved', os.path.relpath(path, GAME))


def poll(_dt):
    global sent
    if not win.llm.connected:
        if win.llm.error:
            print('FAIL local model load:', win.llm.error[:120])
            win.close()
            return
        if time.monotonic() - started > 20:
            print('FAIL local model did not connect within 20 seconds')
            win.close()
            return
        pyglet.clock.schedule_once(poll, 0.1)
        return

    if not sent:
        win.ui.modal_open, win.ui.modal_p, win.ui.section = True, 1.0, 'Model'
        screenshot(os.path.join(GAME, 'images', '41b_model_settings.png'))
        win.ui.modal_open = False
        win.ui.field.set('こんにちは')
        win.ui.send()
        sent = True
        pyglet.clock.schedule_once(poll, 0.1)
        return

    replies = [m for m in win.ui.cur['messages'] if m['who'] == 'yuuka']
    if replies and not win.llm.busy:
        win.ui.drawer_open, win.ui.drawer_p = True, 1.0
        win.ui.view_ = 'thread'
        screenshot(os.path.join(GAME, 'images', '41a_chat.png'))
        print('PASS UI send path produced an assistant message.')
        win.close()
        return
    if time.monotonic() - started > 40:
        print('FAIL chat reply timed out; llm busy=', win.llm.busy,
              'error=', win.llm.error, 'messages=', 
              [(m['who'], m['text']) for m in (win.ui.cur or {'messages': []})['messages']])
        win.close()
        return
    pyglet.clock.schedule_once(poll, 0.1)


pyglet.clock.schedule_once(poll, 0.5)
arcade.run()
