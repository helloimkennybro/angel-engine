"""How long from pressing Send until she speaks? Real window + real brain + real voice server (played silent, isolated data dir).
Prints, per message: send -> first token -> reply written -> voice asked -> first sound. usage: reply_latency.py [character]"""
import json, os, shutil, sys, tempfile, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
character = sys.argv[1] if len(sys.argv) > 1 else 'yuuka'
tmp = tempfile.mkdtemp(prefix='angel_latency_')
os.environ['ANGEL_DATA_DIR'] = tmp
shutil.copy(os.path.join(GAME, 'data', 'llm.json'), os.path.join(tmp, 'llm.json'))
json.dump({'character': character, 'skip_intro': True, 'speak': True, 'lecture': False}, open(os.path.join(tmp, 'settings.json'), 'w'))
sys.argv = ['run.py']
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(visible=True); win.ui._save = lambda _n, _d: None
ev = {}
def mark(k):
    ev.setdefault(k, time.perf_counter())
o_say = win.voice.say if win.voice else None
def say(*a, **k):
    mark('voice_asked'); return o_say(*a, **k)
if win.voice: win.voice.say = say
o_play = win.ctrl.play_audio
def play(*a, **k):
    mark('first_sound'); return o_play(*a, **k)
win.ctrl.play_audio = play
o_post = win.ctrl.post
def post(kind, *a, **k):
    if kind == 'play_audio': mark('chunk_arrived')
    if kind == 'think': mark('think_posted')
    return o_post(kind, *a, **k)
win.ctrl.post = post
o_poll = win.llm.poll
def poll():
    out = o_poll()
    for kind, _v in out:
        if kind == 'token': mark('first_token')
        if kind in ('done', 'stopped'): mark('reply_done')
    return out
win.llm.poll = poll
T0 = time.perf_counter()
def step(n=1):
    for _ in range(n): win.on_update(1 / 60); win.on_draw(); time.sleep(1 / 120)
while time.perf_counter() - T0 < 300 and not (win.voice is not None and win.voice.ready.is_set() and win.llm.connected and not win.llm.loading):
    if win.ctrl.intro: win.skip_intro()
    step(6)
print('ready after %.0f s' % (time.perf_counter() - T0), flush=True)
for _ in range(20):
    step(60)                                        # 20 s: the one-time start-up work (translator load, caches) is over
for text in ('おはよう！', '今日は疲れたよ。', 'お昼ご飯、何がいいと思う？', 'ありがとう、助かった。'):
    ev.clear(); t0 = time.perf_counter(); win.ui.field.set(text); win.ui.send(); ev['send'] = t0
    while time.perf_counter() - t0 < 60 and ('first_sound' not in ev):
        step(3)
    while time.perf_counter() - t0 < 90 and (win.llm.busy or win.ctrl.state == 'SPEAKING' or win._active_chat is not None): step(6)
    d = lambda k: ('%5.2f' % (ev[k] - t0)) if k in ev else '  -  '
    msgs = [m for m in (win.ui.cur or {}).get('messages', []) if m['who'] != 'you']
    print('%-14s token %s s | written %s s | voice asked %s s | chunk in app %s s | FIRST SOUND %s s | %r' % (text[:8], d('first_token'), d('reply_done'), d('voice_asked'), d('chunk_arrived'), d('first_sound'), (msgs[-1]['text'][:26] if msgs else '')), flush=True)
    st = list(win.voice.stats.items())[-1] if win.voice.stats else None
    print('      voice server says:', st[1] if st else None, flush=True)
    step(240)
win.voice.ask_quit() if win.voice else None; win.close()
