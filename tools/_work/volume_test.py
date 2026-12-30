"""Real window: do the Music and Voice volume sliders change what the player actually plays? (isolated data dir; no voice, no brain)"""
import os, sys, tempfile, wave, struct
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import json, shutil
tmp = tempfile.mkdtemp(prefix='angel_vol_'); os.environ['ANGEL_DATA_DIR'] = tmp
json.dump({'character': os.environ.get('CHAR', 'yuuka')}, open(os.path.join(tmp, 'settings.json'), 'w'))
import arcade, pyglet
from engine.app import main as M
ok = fail = 0
def check(name, cond, extra=''):
    global ok, fail
    ok += 1 if cond else 0; fail += 0 if cond else 1
    print(('PASS ' if cond else 'FAIL ') + name + ((' ' + str(extra)) if extra else ''), flush=True)
from engine.app.audio import Audio
Audio.MUSIC_VOLUME = 0.002        # (the test is silent: the music at a whisper, the tone a hair above zero)
win = M.Viewer()
win.ui._save = lambda _n, _d: None
def later(t, fn): pyglet.clock.schedule_once(lambda dt: fn(), t)
def step1():
    ui = win.ui; a = win.audio
    check('the window has an audio engine', a is not None)
    ui.modal_open = True; ui.section = 'Voice & Mic'; ui.modal_p = 1.0
    later(0.4, step2)
def step2():
    ui, a = win.ui, win.audio
    def slide(key, frac):
        x0, x1 = ui.sliders[key]
        x = x0 + (x1 - x0) * frac
        rect = next(r for r, n, _ in reversed(ui.hits) if n == 'slider:' + key)
        y = (rect[1] + rect[3]) / 2
        win.on_mouse_press(x * ui.scale, y * ui.scale, arcade.MOUSE_BUTTON_LEFT, 0)
        win.on_mouse_release(x * ui.scale, y * ui.scale, arcade.MOUSE_BUTTON_LEFT, 0)
    slide('music', 0.5); slide('voice', 0.25)
    check('the music slider reaches the audio engine', abs(a.music_gain - 0.5) < 0.06, a.music_gain)
    check('the voice slider reaches the audio engine', abs(a.voice_gain - 0.25) < 0.06, a.voice_gain)
    # a real speech file played through the engine: the player's volume follows the slider, now and when it moves mid-speech
    path = os.path.join(tmp, 'tone.wav')
    with wave.open(path, 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
        w.writeframes(b''.join(struct.pack('<h', int(60 * __import__('math').sin(i / 8))) for i in range(22050 * 2)))
    check('a speech file plays', a.voice(path))
    pyglet.clock.schedule_once(lambda dt: step3(path), 0.3)
def step3(path):
    ui, a = win.ui, win.audio
    v1 = a.voice_player.volume
    check('the playing voice is at the slider level', abs(v1 - 0.25) < 0.06, v1)
    a.voice_gain = 1.0; a.update(0.016)
    check('moving the voice slider changes the playing voice at once', abs(a.voice_player.volume - 1.0) < 0.01, a.voice_player.volume)
    a.voice_gain = 0.0; a.update(0.016)
    check('voice volume 0 silences it', a.voice_player.volume == 0.0, a.voice_player.volume)
    a.stop_voice()
    has_music = bool(win.audio.music.source) if hasattr(win.audio.music, 'source') else False
    print('music source present:', has_music)
    a.music_gain = 0.0; a.update(0.016); check('music volume 0 is silent', a.music.volume == 0.0, a.music.volume)
    a.music_gain = 1.0; a.fade_t = 99; a.level = 0.002; a.update(0.0); check('music volume 100% is the base level', abs(a.music.volume - 0.002) < 0.0006, a.music.volume)
    print('\n%d passed, %d failed' % (ok, fail)); win.close()
pyglet.clock.schedule_once(lambda dt: step1(), 0.5)
arcade.run()
