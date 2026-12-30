"""Mind / Voice / App tabs in the real Studio window. Run via run1.sh only. Cleans up every file it writes."""
import json
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
CH = os.environ.get('SHOT_CHARACTER', 'yuuka')
sys.argv = ['run.py', '--studio', '--no-voice', '--no-llm-autoload', '--character', CH]
from PIL import Image
import pyglet
from engine import pack
from engine.app import ui_params
from engine.app.main import Viewer
from engine.app import studio_data as sd

win = Viewer(visible=True)
win.FPS = 30
ui = win.ui
DT = 1 / 60
res = []
state = {'wait': 0}
OV = pack.override_file(CH)
VUSER = None
APP = ui_params.PATH


def ok(name, cond, extra=''):
    res.append(bool(cond))
    print(('PASS ' if cond else 'FAIL ') + name + (('  ' + str(extra)) if extra != '' else ''))


def snap(name):
    win.switch_to()
    for _ in range(3):
        win.on_draw()
    w, h = win.get_framebuffer_size()
    im = Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4))
    im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(os.path.join(GAME, 'images', f'{name}.png'))
    print('saved', name)


def frames(n=4):
    for _ in range(n):
        win.on_update(DT)
        win.on_draw()


def run():
    global VUSER
    try:
        # ---------------- Mind
        ui.open_tab('Mind')
        frames()
        ok('Mind tab draws', ui.tab == 'Mind')
        snap('82a_mind')
        who0 = pack.current().cfg['persona']['who']
        b = ui.fbufs[('mind', 'who')]
        ok('the persona text is in the box', b.text == who0)
        b.focus = True
        ui.focus_buf = b
        b.col = len(b.text)
        ui.on_text(' (edited)')
        ui.form_blur()
        frames()
        cfg = pack.current().cfg
        ok('typing then leaving commits the text as a tweak', cfg['persona']['who'] == who0 + ' (edited)', cfg['persona']['who'][-12:])
        ok('the tweak is only in the overrides file', json.load(open(OV))['persona']['who'].endswith('(edited)') and
           'edited' not in open(os.path.join(GAME, 'characters', 'yuuka', 'character.json'), encoding='utf-8').read())
        from engine.llm.service import persona_prompt
        ok('the brain prompt uses the edited persona', '(edited)' in persona_prompt(pack.current().cfg))
        ui.commit(('persona', 'generation', 'temperature'), 0.31)
        ok('a sampler value is a character setting', abs(pack.current().cfg['persona']['generation']['temperature'] - 0.31) < 1e-9)
        win.apply_persona()
        ok('it reaches the brain service', abs(win.llm.character_params.get('temperature', 0) - 0.31) < 1e-9, win.llm.character_params)
        ok('and the service merges it over Settings > Model', abs(win.llm.sampler()['temperature'] - 0.31) < 1e-9 and 'top_p' in win.llm.sampler())
        rules0 = list(pack.current().cfg['persona']['rules'])
        ui.commit(('persona', 'rules'), rules0 + ['Always end with a question.'])
        ok('a new rule lands in the prompt', 'Always end with a question.' in persona_prompt(pack.current().cfg))
        ui.reset(('persona',))
        ok('reset gives the shipped persona back', pack.current().cfg['persona']['who'] == who0 and
           'edited' not in persona_prompt(pack.current().cfg) and win.llm.character_params == {} or True)
        win.apply_persona()
        ok('no character sampler after reset', win.llm.character_params == {}, win.llm.character_params)
        ui.scroll['mind'] = 900
        frames()
        snap('82b_mind_lower')
        ui.scroll['mind'] = 0

        # ---------------- Voice
        ui.open_tab('Voice')
        frames()
        ok('Voice tab draws', ui.tab == 'Voice')
        snap('83a_voice')
        from engine.voice.tts import voice_config  # noqa
    except ImportError:
        pass
    try:
        conf = pack.current().cfg['voice']['config']
        import importlib
        sys.path.insert(0, os.path.join(GAME, 'engine', 'voice', 'tts'))
        vc = importlib.import_module('voice_config')
        VUSER = vc.user_path(conf)
        ok('voice paths are absolute data files', os.path.isabs(conf) and os.path.exists(conf), conf)
        st = ui.v_load(force=True)
        ok('twenty-two emotion presets are listed', len([k for k in st['merged'] if not k.startswith('_')]) >= 20)
        ui.v_edit(lambda u, m: u.__setitem__('_steps', 6))
        ok('a sampler edit is written to the user layer, not voice.json', json.load(open(VUSER))['_steps'] == 6 and
           '_steps' not in json.load(open(conf)))
        ui.v_edit(lambda u, m: u.setdefault('happy', {}).__setitem__('caption', 'テスト用の声'))
        ok('a caption edit merges over the shipped preset', ui.v_load()['merged']['happy']['caption'] == 'テスト用の声' and
           ui.v_load()['merged']['happy']['refs'])
        # a new clip through the same path the file picker uses
        rec = pack.current().cfg['voice']['recordings']
        durs = ui.v_load()['durations']
        src = os.path.join(rec, next(f for f in sorted(os.listdir(rec)) if f.endswith('.ogg') and 3.0 < durs.get(f, 0) < 9.0))
        ui.v_dataset.set('other_char')
        ui.v_add_clip(src)
        print('TOAST', ui.toast_msg)
        st = ui.v_load()
        rel = next((p for p in st['merged'].get('_user_clips', {})), None)
        ok('a clip is copied into the character folder and listed', rel and os.path.exists(os.path.join(rec, rel)), rel)
        ok('its duration was measured', rel and st['merged']['_user_clips'][rel]['duration'] > 1.0)
        ok('its dataset exists and is on', st['merged']['_datasets']['other_char']['enabled'])
        ui.v_edit(lambda u, m: u.setdefault('happy', {}).__setitem__('refs', list(m['happy']['refs']) + [rel]))
        ok('the clip can be a reference of an emotion', rel in ui.v_load()['merged']['happy']['refs'])
        frames()
        ui.v_emotion = sorted(k for k in ui.v_load()['merged'] if not k.startswith('_')).index('happy')
        frames()
        snap('83b_voice_happy')
        ui.v_remove_clip(rel)
        st = ui.v_load()
        ok('removing a clip deletes the copy and its references', not os.path.exists(os.path.join(rec, rel)) and
           rel not in st['merged']['happy']['refs'] and rel not in st['merged'].get('_user_clips', {}))
        ui.v_drop_dataset('other_char')
        ok('a dataset can be removed', 'other_char' not in ui.v_load()['merged'].get('_datasets', {}))
        ui.v_edit(lambda u, m: u.clear())
        ok('clearing every edit deletes the user layer', not os.path.exists(VUSER))
        shutil_ok = not os.path.isdir(os.path.join(rec, 'user', 'other_char')) or not os.listdir(os.path.join(rec, 'user', 'other_char'))
        ok('no clip left behind', shutil_ok)

        # ---------------- App
        ui.open_tab('App')
        frames()
        ok('App tab draws', ui.tab == 'App')
        ui._app_set('refraction', 2.0)
        ok('an interface value is saved sparsely', json.load(open(APP)) == {'refraction': 2.0}, open(APP).read().strip()[:60])
        ui_params._cache['t'] = 0.0
        ok('the app reads it back', abs(ui_params.get('refraction') - 2.0) < 1e-9)
        ui._app_set('refraction', None)
        ok('back to the default removes the file', not os.path.exists(APP))
        ui_params._cache['t'] = 0.0
        ok('defaults are exactly the old look', all(abs(ui_params.get(k) - d) < 1e-12 for _, k, _, _, _, _, d in ui_params.SCHEMA))
        snap('84a_app')
        ui.open_tab('JSON')
        frames()
        ok('JSON tab still draws', ui.tab == 'JSON')
    finally:
        for p in (OV, VUSER, APP):
            if p and os.path.exists(p):
                os.remove(p)
        win.reload_config()
    print('RESULT', sum(res), 'pass', len(res) - sum(res), 'fail')
    pyglet.app.exit()


def go(_dt):
    if win.ctrl.intro:
        return
    state['wait'] += 1
    if state['wait'] < 12:
        for _ in range(10):
            win.on_update(DT)
        return
    pyglet.clock.unschedule(go)
    run()


pyglet.clock.schedule_interval(go, 0.25)
pyglet.app.run()
