"""ANGEL_HOME: every user file (settings, characters, models, voice output) resolves under it, nothing under the program folder; unset, nothing moves.
Real window; settings really saved. Run: python3 -I tools/_work/home_test.py"""
import os, sys, tempfile, json, subprocess
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
ok = fail = 0
def check(name, cond, extra=''):
    global ok, fail
    ok += 1 if cond else 0; fail += 0 if cond else 1
    print(('PASS ' if cond else 'FAIL ') + name + ((' ' + str(extra)) if extra else ''), flush=True)
if len(sys.argv) > 1 and sys.argv[1] == 'child':
    sys.path.insert(0, GAME); os.chdir(GAME); sys.argv = ['run.py', '--no-voice', '--no-llm-autoload', '--no-assets']
    from engine import paths
    from engine.llm import LLM_DIR
    from engine.voice.tts import character_files as cf
    home = os.environ['ANGEL_HOME']
    for name, p in (('DATA', paths.DATA), ('CHARACTERS', paths.CHARACTERS), ('MODELS', paths.MODELS), ('LLM_DIR', LLM_DIR), ('voice MODELS', cf.MODELS),
                    ('voice OUTPUT', cf.OUTPUT), ('voice CHARACTER', cf.CHARACTER)):
        check('%s is under ANGEL_HOME' % name, os.path.abspath(p).startswith(os.path.abspath(home)), p.replace(home, '<HOME>'))
    import arcade, pyglet
    from engine.app.audio import Audio
    Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
    from engine.app.main import Viewer
    win = Viewer(visible=True)
    check('the character loaded from ANGEL_HOME', win.model is not None)
    win.ui.settings['music'] = not win.ui.settings.get('music', True); win.ui._save('settings.json', win.ui.settings)
    def done(_dt):
        saved = os.path.join(home, 'data', 'settings.json')
        check('settings were saved under ANGEL_HOME/data', os.path.isfile(saved), saved.replace(home, '<HOME>'))
        pyglet.app.exit()
    pyglet.clock.schedule_once(done, 2.0); pyglet.clock.schedule_once(lambda _d: pyglet.app.exit(), 30)
    pyglet.app.run()
    print('\n%d passed, %d failed' % (ok, fail)); sys.exit(1 if fail else 0)
home = tempfile.mkdtemp(prefix='angel_home_')
os.symlink(os.path.join(GAME, 'characters'), os.path.join(home, 'characters'))          # the characters' files stay where they are: not copied
os.makedirs(os.path.join(home, 'models')); os.symlink(os.path.join(GAME, 'models', 'llm'), os.path.join(home, 'models', 'llm'))
env = dict(os.environ, ANGEL_HOME=home); env.pop('ANGEL_DATA_DIR', None); env.pop('ANGEL_CHARACTERS_DIR', None)
before = open(os.path.join(GAME, 'data', 'settings.json'), 'rb').read()
r = subprocess.run([sys.executable, '-I', os.path.abspath(__file__), 'child'], env=env, capture_output=True, text=True, timeout=120)
print(r.stdout[-2500:]); print(r.stderr[-300:] if r.returncode else '')
after = open(os.path.join(GAME, 'data', 'settings.json'), 'rb').read()
check('the program folder\'s own data/settings.json was not touched', before == after)
check('the child run passed', r.returncode == 0)
print('\n%d passed, %d failed (parent)' % (ok, fail))
