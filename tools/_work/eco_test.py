"""Eco mode: detection (with fake machines), the cap on the frame rate, flat panels, the translator and the brain's window, live
in the real window. ANGEL_ECO is not set: the Settings value decides."""
import os, sys
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
sys.path.insert(0, os.path.join(G, 'tools', '_work'))
import iso_env; iso_env.isolate('yuuka', characters=False)
os.environ.pop('ANGEL_ECO', None)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
ok = fail = 0
def check(name, cond, extra=''):
    global ok, fail
    ok += cond; fail += (not cond)
    print(('PASS ' if cond else 'FAIL ') + name + ('  ' + str(extra) if extra != '' else ''), flush=True)
from engine import eco
big = dict(ram=32.0, cores=12, gpu='metal', system='macOS')
small = dict(ram=8.0, cores=8, gpu='metal', system='macOS')
old = dict(ram=16.0, cores=2, gpu='cpu', system='Windows')
check('a 32 GB / 12 core / Apple GPU machine is not a budget machine', eco.budget_reasons(big) == [])
check('an 8 GB machine is', 'memory' in ' '.join(eco.budget_reasons(small)), eco.budget_reasons(small))
check('2 cores and no GPU are', len(eco.budget_reasons(old)) == 2, eco.budget_reasons(old))
real = eco.profile()
check('Auto on this machine matches its own profile', eco.active({'eco': 'auto'}) == bool(eco.budget_reasons()), real)
check('On is always on, Off always off', eco.active({'eco': 'on'}) and not eco.active({'eco': 'off'}))
check('a made-up value falls back to Auto', eco.mode({'eco': 'banana'}) == 'auto')
check('the cycle is auto -> on -> off -> auto', [eco.next_mode({'eco': m}) for m in eco.MODES] == ['on', 'off', 'auto'])
import arcade
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import main as M
from engine.llm import translator
win = M.Viewer(); win.ui._save = lambda *_: None
if win.ctrl.intro: win.skip_intro()
for _ in range(30): win.on_update(1 / 60); win.on_draw()
ui = win.ui
ui.settings['eco'] = 'off'; ui.on_setting('eco', 'off')
check('Off: frame rate follows the slider', win.FPS > 30, win.FPS)
check('Off: glass is on', ui.gel is not None and win.llm.eco is False and translator._T.ECO is False)
ui.settings['eco'] = 'on'; ui.on_setting('eco', 'on')
for _ in range(10): win.on_update(1 / 60); win.on_draw()
check('On: frame rate capped at 30', win.FPS <= eco.ECO_FPS, win.FPS)
check('On: glass off (flat panels)', ui.gel is None)
check('On: the translator is the CPU one', translator._T.ECO is True and translator._T._pick() == 'marian' or not translator.marian_usable())
check('On: the brain window is smaller', win.llm.sampler()['context'] <= eco.ECO_CONTEXT and win.llm.sampler()['prefill_step'] == eco.ECO_PREFILL_STEP, win.llm.sampler()['context'])
for _ in range(20): win.on_update(1 / 60); win.on_draw()
img = arcade.get_image(); check('the window still draws in eco mode', img.getbbox() is not None)
ui.settings['eco'] = 'off'; ui.on_setting('eco', 'off')
for _ in range(10): win.on_update(1 / 60); win.on_draw()
check('back to Off: glass returns and the cap lifts', ui.gel is not None and win.FPS > 30, win.FPS)
check('...and the brain window is back to normal', win.llm.sampler()['context'] > eco.ECO_CONTEXT, win.llm.sampler()['context'])
ui.open_settings = None
print('RESULT %d passed, %d failed' % (ok, fail))
