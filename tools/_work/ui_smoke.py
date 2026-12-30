import math
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import iso_env; iso_env.isolate(characters=True)   # a throw-away data folder with her pinned: the test must not depend on the user's chosen character
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']

import arcade
import pyglet
from types import SimpleNamespace

from engine.app.audio import Audio
from engine.app.main import Viewer
from engine import pack
from engine.app import ui as ui_module

Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
win = Viewer()
win.FPS = 30
win.ui._save = lambda _name, _data: None
errors = []
checks = []


def guarded(name, callback):
    def run(*args):
        try:
            callback(*args)
        except BaseException:
            errors.append(name)
            print(f'FAIL {name} exception:')
            traceback.print_exc()
            win.close()
        return pyglet.event.EVENT_HANDLED
    return run


win.push_handlers(
    on_draw=guarded('on_draw', win.on_draw),
    on_update=guarded('on_update', win.on_update),
)


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    checks.append(message)
    print(f'PASS {message}')


def click(name):
    hit = next(((rect, hit_name) for rect, hit_name, _ in reversed(win.ui.hits)
                if hit_name == name), None)
    if hit is None:
        raise AssertionError(f'no current hit target named {name!r}')
    rect, _ = hit
    x, y = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    actual, _ = win.ui.target(x, y)
    if actual != name:
        raise AssertionError(f'click at {name!r} is intercepted by {actual!r}')
    win.on_mouse_press(x, y, arcade.MOUSE_BUTTON_LEFT, 0)
    win.on_mouse_release(x, y, arcade.MOUSE_BUTTON_LEFT, 0)
    return x, y


def later(delay, callback):
    def run(_dt):
        try:
            callback()
        except BaseException:
            errors.append('test')
            print('FAIL scripted UI assertion:')
            traceback.print_exc()
            win.close()
    pyglet.clock.schedule_once(run, delay)


def intro_checks():
    check(win.ctrl.intro, 'opening intro active at startup')
    check(ui_module.BLUE == ui_module.parse_hex_color(win.ui.settings['accent']),
          'saved accent is applied when the UI initializes')
    win.on_draw()
    check(bool(win.ui.hits), 'the UI is drawn and clickable while the opening plays')
    bar_center = ((win.ui.r_bar[0] + win.ui.r_bar[2]) / 2, (win.ui.r_bar[1] + win.ui.r_bar[3]) / 2)
    names_off = [name for _rect, name, _cursor in win.ui.hits]
    check('bar' not in names_off and 'field' not in names_off and 'bar_off' in names_off,
          'with chat off the bar is a "set up" bar: no text field, but it can be clicked')
    win.llm.config = dict(win.llm.config, provider='local')      # in memory only: the saved choice may be an API
    win.llm.backend = SimpleNamespace(loaded=True, unload=lambda: None)
    win.on_draw()
    enabled_hits = [name for _rect, name, _cursor in win.ui.hits]
    check(all(name in enabled_hits for name in ('bar', 'field', 'mic', 'send')),
          'chat controls remain available when chat is enabled')
    win.llm.backend = None
    win.on_draw()
    names_off = [name for _rect, name, _cursor in win.ui.hits]
    check(not any(n in names_off for n in ('bar', 'field', 'mic', 'send')) and 'bar_off' in names_off,
          'chat controls disappear again when chat is disabled (the set-up bar stays)')
    check(win.ui.target(*bar_center)[0] == 'bar_off' and win.ui.on_mouse_press(*bar_center, arcade.MOUSE_BUTTON_LEFT)
          and win.ui.modal_open and win.ui.section == 'Model',
          'clicking the off bar opens Settings > Model')
    win.ui.modal_open = win.ui.drawer_open = False
    win.ui.modal_p = win.ui.drawer_p = 0.0               # settled closed (the controls behind it take clicks again)
    if hasattr(win.ui, 'modal_s'):
        win.ui.modal_s = 0.0
    if hasattr(win.ui, 'drawer_s'):
        win.ui.drawer_s = 0.0
    x, y = click('menu')
    check(win.ui.drawer_open, 'menu opens during intro')
    win.on_mouse_motion(x, y, 0, 0)
    check(win.ui.hover == 'menu', 'hover target updates during intro')
    later(0.15, settings_checks)


def settings_checks():
    click('gear')
    check(win.ui.modal_open, 'gear opens settings during intro')
    later(0.15, nav_model)


def nav_model():
    click('nav:Model')
    check(win.ui.section == 'Model', 'Model settings section opens')
    later(0.12, nav_appearance)


def nav_appearance():
    click('nav:Appearance')
    check(win.ui.section == 'Appearance', 'settings navigation changes section')
    later(0.12, toggle_background)


def toggle_background():
    old = win.ui.settings['background']
    click('toggle:background')
    check(win.ui.settings['background'] is not old, 'settings toggle changes value during intro')
    win.zoom = 2.0
    win.focus = [0.0, 0.0]
    click('btn:reset')
    check(win.zoom == 1.0 and win.focus == list(win.CENTER), 'camera reset button restores the view')
    old_accent = win.ui.settings['accent']
    preset, preset_color = next((name, color) for name, color in ui_module.ACCENT_PRESETS
                                if color.lower() != old_accent.lower())
    saved_settings = []
    win.ui._save = lambda name, data: saved_settings.append((name, data.copy()))
    click('accent:preset:' + preset)
    check(win.ui.settings['accent'] == preset_color and
          ui_module.BLUE == ui_module.parse_hex_color(preset_color),
          'accent preset applies a live palette update')
    check(any(name == 'settings.json' and data.get('accent') == preset_color
              for name, data in saved_settings), 'accent preset is persisted through settings')
    preset_accent = win.ui.settings['accent']
    wx, wy, wr = win.ui.sliders['accent:wheel']
    for label, dx, dy in (('right', 0.8, 0.0), ('top', 0.0, 0.8)):
        px, py = wx + dx * wr, wy + dy * wr
        check(win.ui.target(px, py)[0] == 'accent:wheel', 'the colour wheel is a click target (%s)' % label)
        win.on_mouse_press(px, py, arcade.MOUSE_BUTTON_LEFT, 0)
        win.on_mouse_release(px, py, arcade.MOUSE_BUTTON_LEFT, 0)
        r_, g_, b_ = ui_module.parse_hex_color(win.ui.settings['accent'])
        want = (r_ > g_ and r_ > b_) if label == 'right' else (g_ > r_ and g_ > b_)       # right = red hue, top = green-ish (hue 0.25)
        check(want, 'the wheel picks the hue where you press (%s: %s)' % (label, win.ui.settings['accent']))
    win.on_mouse_press(wx + 0.5 * wr, wy, arcade.MOUSE_BUTTON_LEFT, 0)
    for k in range(1, 5):                                     # a drag round the wheel keeps updating the accent
        ang = k * 1.4
        win.on_mouse_drag(wx + 0.6 * wr * math.cos(ang), wy + 0.6 * wr * math.sin(ang), 0, 0, arcade.MOUSE_BUTTON_LEFT, 0)
    win.on_mouse_release(wx, wy, arcade.MOUSE_BUTTON_LEFT, 0)
    check(win.ui.settings['accent'] != preset_accent and
          ui_module.BLUE == ui_module.parse_hex_color(win.ui.settings['accent']),
          'dragging on the wheel updates the accent palette')
    win.ui.set('accent', old_accent)
    click('nav:Voice & Mic')
    check(win.ui.section == 'Voice & Mic', 'Voice & Mic settings section opens')
    later(0.12, slider_voice)


def slider_voice():
    click('slider:voice')
    check(win.ui.settings['voice'] == 0.5, 'voice slider updates its setting')
    click('close')
    check(not win.ui.modal_open, 'close button closes settings during intro')
    later(0.18, escape_settings)


def escape_settings():
    win.ctrl.end_intro()
    check(not win.ctrl.intro, 'opening intro can be ended for post-intro checks')
    later(0.18, reopen_gear_during_fade)


def reopen_gear_during_fade():
    click('gear')
    check(win.ui.modal_open, 'gear can reopen settings during the close animation')
    win.on_key_press(arcade.key.ESCAPE, 0)
    check(not win.ui.modal_open, 'Escape closes reopened settings')
    later(0.65, open_outfit_settings)


def open_outfit_settings():
    click('gear')
    later(0.15, select_character_section)


def select_character_section():
    click('nav:Character')
    check(win.ui.section == 'Character', 'Character settings section opens after intro')
    later(0.12, switch_outfit)


def switch_outfit():
    before = pack.current().id
    other = next(cid for cid, _name, _thumb in win.ui.outfits() if cid != before)
    check(not any(n.startswith('outfit:') for _r, n, _ in win.ui.hits), 'the Character section does not repeat the outfits (they are in the Library)')
    win.ui.set('character', other)                      # what a Library card does
    check(pack.current().id == other, f'choosing an outfit switches character to {other}')
    check(win.ctrl.intro, 'character switch starts its opening intro')
    later(0.15, post_switch_settings)


def post_switch_settings():
    check(win.ui.modal_open, 'settings remains usable after character switch')
    click('nav:General')
    check(win.ui.section == 'General', 'settings navigation works during switched character intro')
    win.on_key_press(arcade.key.ESCAPE, 0)
    check(not win.ui.modal_open, 'Escape closes settings during switched character intro')
    later(0.65, post_switch_gear)


def post_switch_gear():
    click('gear')
    check(win.ui.modal_open, 'gear opens after character switch during intro')
    later(0.15, post_switch_navigation)


def post_switch_navigation():
    click('nav:General')
    check(win.ui.section == 'General', 'settings navigation still works after character switch')
    win.on_key_press(arcade.key.ESCAPE, 0)
    check(not win.ui.modal_open, 'Escape closes settings after character switch')
    win.ctrl.end_intro()
    later(0.65, drawer_scroll)


def drawer_scroll():
    win.ui.convs = [
        {'id': str(i), 'title': f'test chat {i}', 'created': time.time(), 'updated': time.time(),
         'messages': [{'who': 'you', 'text': f'message {i}', 't': time.time()}]}
        for i in range(12)
    ]
    if win.ui.drawer_open:
        click('menu')
        later(0.65, open_drawer_for_scroll)
    else:
        open_drawer_for_scroll()


def open_drawer_for_scroll():
    click('menu')
    later(0.15, scroll_drawer)


def scroll_drawer():
    hit = next(((rect, name) for rect, name, _ in reversed(win.ui.hits) if name == 'area'), None)
    if hit is None:
        raise AssertionError('drawer list scroll area was not drawn')
    rect, _ = hit
    x, y = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    before = win.ui.list_scroll
    win.on_mouse_scroll(x, y, 0, -3)
    goal = win.ui.scroll_goal.get('list_scroll', (win.ui.list_scroll, 0))[0]      # the wheel sets a goal the list glides to (scroll_ease_test checks the glide)
    check(goal > before or win.ui.list_scroll > before, 'drawer list scroll responds after character switch')
    click('menu')
    before = win.model.show_bg
    win.on_key_press(arcade.key.B, 0)
    check(win.model.show_bg is not before, 'B shortcut works after intro and character switch')
    check(not errors, 'on_draw and on_update raised no exceptions')
    win.close()


later(0.3, intro_checks)
try:
    arcade.run()
finally:
    win._shutdown()

if errors:
    raise SystemExit(1)
