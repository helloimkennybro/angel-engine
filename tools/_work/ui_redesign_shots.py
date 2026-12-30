#!/usr/bin/env python3
"""Capture real-window UI review frames without voice or persistent data writes."""
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
sys.argv = ['run.py', '--no-voice']

import arcade
import pyglet
from PIL import Image, ImageOps

from engine.app.audio import Audio
from engine.app import ui as ui_module
from engine.app.main import Viewer

Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
win = Viewer()
win.ui._save = lambda *_args, **_kwargs: None
win.ctrl.end_intro()
output = ROOT / 'images'
output.mkdir(exist_ok=True)


def capture(name):
    win.on_draw()
    fw, fh = win.get_framebuffer_size()
    image = ImageOps.flip(Image.frombytes('RGBA', (fw, fh), win.ctx.screen.read(components=4)))
    path = output / name
    image.save(path)
    print(f'Saved {path}', flush=True)


def later(delay, callback):
    def run(_dt):
        try:
            callback()
        except BaseException:
            traceback.print_exc()
            win.close()
    pyglet.clock.schedule_once(run, delay)


def main_frame():
    capture('40b_main.png')
    win.ui.drawer_open = True
    later(0.35, drawer_frame)


def drawer_frame():
    capture('40c_drawer.png')
    win.ui.drawer_open = False
    win.ui.modal_open = True
    win.ui.section = 'Character'
    later(0.35, settings_frame)


def settings_frame():
    capture('40d_settings.png')
    win.ui.modal_open = False
    ui_module.CHAT_ENABLED = True
    win.ui.status = ('ONLINE', 'ok')
    later(0.25, chat_frame)


def chat_frame():
    capture('40e_chat_enabled.png')
    ui_module.CHAT_ENABLED = False
    win.ui.modal_open = True
    win.ui.section = 'Appearance'
    win.ui.set('accent', '#705FCE')
    later(0.3, appearance_frame)


def appearance_frame():
    capture('40f_appearance.png')
    win.close()


later(0.6, main_frame)
try:
    arcade.run()
finally:
    win._shutdown()
