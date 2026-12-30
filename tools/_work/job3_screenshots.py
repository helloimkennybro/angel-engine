"""Capture the Job 3 real-window screen review set with voice muted."""

import os
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']

import arcade
import pyglet
from PIL import Image, ImageOps

from engine.app.audio import Audio
from engine.app.main import Viewer

Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
win = Viewer()
win.ui._save = lambda *_args, **_kwargs: None
win.ctrl.end_intro()
out = ROOT / 'images'
out.mkdir(exist_ok=True)


def capture(name):
    win.on_draw()
    fw, fh = win.get_framebuffer_size()
    image = ImageOps.flip(Image.frombytes('RGBA', (fw, fh), win.ctx.screen.read(components=4)))
    path = out / name
    image.save(path)
    print('Saved', path.relative_to(ROOT), flush=True)


def later(delay, callback):
    def run(_dt):
        try:
            callback()
        except BaseException:
            traceback.print_exc()
            win.close()
    pyglet.clock.schedule_once(run, delay)


def main_idle():
    capture('50a_idle.png')
    now = time.time()
    win.ui.cur = {
        'id': 'job3-real-chat', 'title': '予算の相談',
        'created': now - 180, 'updated': now,
        'messages': [
            {'who': 'you', 'text': '先生、今日は疲れたけど、予算の確認をお願いできますか？',
             't': now - 150},
            {'who': 'yuuka', 'text': '[happy 0.6] 先生、もちろんです。まずは必要な項目を一つずつ整理しましょう。',
             't': now - 145},
            {'who': 'you', 'text': 'Long English follow-up: can we keep the total under budget and still fund the next event?',
             't': now - 120},
            {'who': 'yuuka', 'text': '[curious 0.6] はい。優先順位を決めれば、予算内に収められます。\n[happy 0.7] 詳細を確認しましょう。',
             't': now - 115},
        ],
    }
    win.ui.convs = [win.ui.cur] + win.ui.convs
    win.ui.view_, win.ui.drawer_open, win.ui.drawer_p = 'thread', True, 1.0
    win.ui.thread_scroll = 0.0
    later(0.25, drawer_chat)


def drawer_chat():
    capture('50b_drawer_real_chat.png')
    win.ui.drawer_open, win.ui.drawer_p = False, 0.0
    win.ui.modal_open, win.ui.modal_p, win.ui.section = True, 1.0, 'General'
    later(0.25, general)


def general():
    capture('50c_settings_general.png')
    win.ui.section = 'Appearance'
    later(0.25, appearance)


def appearance():
    capture('50d_settings_appearance.png')
    win.ui.section = 'Voice & Mic'
    later(0.25, voice)


def voice():
    capture('50e_settings_voice_mic.png')
    win.ui.section = 'Character'
    later(0.25, character)


def character():
    capture('50f_settings_character.png')
    win.ui.section = 'Model'
    later(0.25, model)


def model():
    capture('50g_settings_model.png')
    win.ui.section = 'About'
    later(0.25, about)


def about():
    capture('50h_settings_about.png')
    win.ui.modal_open, win.ui.modal_p = False, 0.0
    win.ui.card_text = '[happy 0.7] 先生、予算について話しましょう。優先順位を決めれば整理できます。'
    win.ui.card_until = time.perf_counter() + 30
    win.ui.card_p = 1.0
    win.llm.backend = type('Connected', (), {'loaded': True})()
    later(0.25, chat_card)


def chat_card():
    capture('50i_chat_speech_card.png')
    win.llm.backend = None
    win.switch_character('yuuka_pajama')
    later(0.25, pajama)


def pajama():
    win.ui.modal_open, win.ui.modal_p = True, 1.0
    win.ui.section = 'Character'
    capture('50j_pajama_outfit.png')
    win.ui.modal_open, win.ui.modal_p = False, 0.0
    win.switch_character('yuuka')
    win.ui.card_text = 'こんにちは、先生。セミナーの帳簿でも確認しますか？'
    win.ui.card_english = 'Hello, Sensei. Shall we check the Seminar accounts?'
    win.ui.settings['subtitles'] = 'Both'
    win.ui.card_until = time.perf_counter() + 30
    win.ui.card_p = 1.0
    later(0.25, subtitles)


def subtitles():
    capture('50k_subtitles.png')
    win.close()


later(0.6, main_idle)
try:
    arcade.run()
finally:
    win._shutdown()
