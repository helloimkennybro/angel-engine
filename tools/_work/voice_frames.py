"""Real window: frame times while her voice makes sentences (no brain), against the same window idle.
    ANGEL_VOICE_ENGINE=speechcpp|torch nice -n 20 python3 -I tools/_work/voice_frames.py
Waits for the opening and the voice, records 8 s idle, then asks for three sentences and records until they are all made."""
import os, statistics, sys, tempfile, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
os.environ.setdefault('ANGEL_DATA_DIR', os.path.join(tempfile.gettempdir(), 'angel_voice_frames')); os.makedirs(os.environ['ANGEL_DATA_DIR'], exist_ok=True)
sys.argv = ['run.py', '--no-llm-autoload']
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(visible=True); win.ui._save = lambda _n, _d: None
T0 = time.perf_counter(); frames = []; last = [None]; st = {'phase': 'wait'}
orig_draw = win.on_draw
def drawn():
    t = time.perf_counter()
    if last[0] is not None and st['phase'] in ('idle', 'voice'):
        frames.append((st['phase'], (t - last[0]) * 1000))
    last[0] = t
    return orig_draw()
win.on_draw = drawn
TEXT = '[neutral]こんにちは、先生。今日も頑張ってくださいね。[happy 0.6]その書類なら、もう机の上に置いておきました。[stern 0.6]先生、また無駄遣いしましたね？領収書、ちゃんと見せてください。'
def stats(name):
    f = sorted(ms for ph, ms in frames if ph == name)
    if not f:
        return '%s: no frames' % name
    return '%-5s n=%4d median %5.1f ms  p95 %5.1f  p99 %5.1f  max %6.1f | >33 ms %3d  >50 ms %3d  >100 ms %3d' % (
        name, len(f), statistics.median(f), f[int(len(f) * .95)], f[int(len(f) * .99)], f[-1],
        sum(x > 33 for x in f), sum(x > 50 for x in f), sum(x > 100 for x in f))
def tick(_dt):
    now = time.perf_counter() - T0
    v = getattr(win, 'voice', None)
    if st['phase'] == 'wait' and not win.ctrl.intro and v is not None and v.ready.is_set():
        st['phase'], st['t'] = 'idle', now
        print('voice ready at %.1f s (engine %s)' % (now, os.environ.get('ANGEL_VOICE_ENGINE', 'auto')), flush=True)
    elif st['phase'] == 'idle' and now - st['t'] > 8:
        st['phase'], st['t'] = 'voice', now
        st['rid'] = v.say(TEXT, audit=False, think=False)
    elif st['phase'] == 'voice':
        if st['rid'] in v.stats:                     # 'done': all three made (she may still be speaking)
            print('made in %.2f s:' % (now - st['t']), v.stats[st['rid']], flush=True)
            end()
        elif now - st['t'] > 40:
            print('voice did not finish in 40 s'); end()
    if now > 150:
        print('TIMEOUT'); end()
def end():
    print(stats('idle')); print(stats('voice'), flush=True)
    worst = sorted((ms for ph, ms in frames if ph == 'voice'), reverse=True)[:8]
    print('worst voice frames (ms):', [round(x) for x in worst], flush=True)
    os._exit(0)
pyglet.clock.schedule_interval(tick, 0.05)
pyglet.app.run()
