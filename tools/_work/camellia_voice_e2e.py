"""Real window + the real voice server, her character: does Camellia's own voice come out? (isolated data dir; no brain; played silent)
Run: caffeinate -i run1.sh python3 -I tools/_work/camellia_voice_e2e.py [character]"""
import json, os, sys, tempfile, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
CHAR = next((a for a in sys.argv[1:] if not a.startswith('-')), 'camellia')
tmp = os.path.join(tempfile.gettempdir(), 'angel_voice_e2e'); os.makedirs(tmp, exist_ok=True)
os.environ['ANGEL_DATA_DIR'] = tmp
json.dump({'character': CHAR, 'skip_intro': True}, open(os.path.join(tmp, 'settings.json'), 'w'))
sys.argv = ['run.py', '--no-llm-autoload']
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(visible=True)
win.ui._save = lambda _n, _d: None
T0 = time.perf_counter(); st = {'phase': 'wait', 'rid': None, 'played': [], 'ok': 0, 'bad': 0}
def check(name, cond, extra=''):
    st['ok' if cond else 'bad'] += 1
    print(('PASS ' if cond else 'FAIL ') + name + ((' ' + str(extra)) if extra else ''), flush=True)
LINES = [('[warm 0.6] ふふ、来てくれたんだね。貴方のこと、ずっと待ってたよ。', 'warm'), ('[yandere 0.7] ……他の誰かのところに行ってなくて、よかった。', 'yandere')]
def tick(_dt):
    now = time.perf_counter()
    if st['phase'] == 'wait':
        if win.ctrl.intro: win.skip_intro()
        check_voice = win.voice is not None and win.voice.ready.is_set()
        if check_voice: st['phase'] = 'say'; print('voice ready after %.1f s: %s' % (now - T0, win.voice.info), flush=True)
        elif win.voice is not None and win.voice.proc.poll() is not None:
            check('the voice server stayed up', False, win.voice.proc.returncode); st['phase'] = 'end'
        elif now - T0 > 200: check('the voice is ready within 200 s', False); st['phase'] = 'end'
        elif win.voice is None: check('a voice service was started for her', False); st['phase'] = 'end'
    elif st['phase'] == 'say':
        st['t'] = now; st['rid'] = win.voice.say(LINES[len(st['played'])][0]); st['phase'] = 'hear'
    elif st['phase'] == 'hear':
        done = win.voice.stats.get(st['rid']) if hasattr(win.voice, 'stats') else None
        if done:
            st['played'].append((LINES[len(st['played'])][1], done, now - st['t']))
            print('line %d voiced in %.1f s: %s' % (len(st['played']), now - st['t'], json.dumps(done, ensure_ascii=False)[:230]), flush=True)
            st['phase'] = 'say' if len(st['played']) < len(LINES) else 'end'
        elif now - st['t'] > 90: check('line %d finished within 90 s' % (len(st['played']) + 1), False); st['phase'] = 'end'
    elif st['phase'] == 'end':
        check('both lines were voiced', len(st['played']) == len(LINES))
        outs = [f for f in os.listdir(os.path.join(tmp, 'voice'))] if os.path.isdir(os.path.join(tmp, 'voice')) else []
        check('audio files were written for her', len(outs) >= 1, outs[:4])
        print('\n%d passed, %d failed' % (st['ok'], st['bad'])); win.voice.ask_quit() if win.voice else None; pyglet.app.exit()
pyglet.clock.schedule_interval(tick, 0.25)
pyglet.clock.schedule_once(lambda _d: (print('HARD TIMEOUT'), pyglet.app.exit()), 400)
pyglet.app.run()
