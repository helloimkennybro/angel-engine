"""Real window: frame times while the opening plays, with the brain, translator and voice loading beside it (default) or not ('bare').
    caffeinate -i python3 -I tools/_work/intro_lag.py [bare]"""
import os, statistics, sys, tempfile, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
BARE = 'bare' in sys.argv[1:]
os.environ.setdefault('ANGEL_DATA_DIR', os.path.join(tempfile.gettempdir(), 'angel_intro_lag')); os.makedirs(os.environ['ANGEL_DATA_DIR'], exist_ok=True)
sys.argv = ['run.py'] + (['--no-voice', '--no-llm-autoload'] if BARE else (['--no-voice'] if 'novoice' in sys.argv[1:] else []) + (['--no-llm-autoload'] if 'nollm' in sys.argv[1:] else []))
LABEL = ' '.join(a for a in ('bare', 'novoice', 'nollm') if a in sys.argv[1:]) or 'everything loading'
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
from engine.app import timeline
win = Viewer(visible=True); win.ui._save = lambda _n, _d: None
import threading, collections, traceback
samples = collections.Counter()
def sampler():
    main = threading.main_thread().ident
    while time.perf_counter() - T0 < 4:
        t = time.perf_counter() - T0
        for tid, fr in sys._current_frames().items():
            if tid == main: continue
            fn = os.path.basename(fr.f_code.co_filename)
            if fn in ('threading.py', 'intro_lag.py') or fr.f_code.co_name in ('_relay', 'wait'): continue
            chain, f = [], fr
            while f is not None and len(chain) < 4:
                chain.append('%s:%s:%d' % (os.path.basename(f.f_code.co_filename), f.f_code.co_name, f.f_lineno)); f = f.f_back
            name = [x.name for x in threading.enumerate() if x.ident == tid]
            samples[(round(t * 4) / 4, name[0] if name else tid, ' < '.join(chain))] += 1
        time.sleep(0.005)
st = {}
T0 = time.perf_counter(); frames = []
threading.Thread(target=sampler, daemon=True).start(); last = [None]; marks = []
orig_draw = win.on_draw
def drawn():
    t = time.perf_counter()
    if last[0] is not None and win.ctrl.intro: frames.append(((t - T0), (t - last[0]) * 1000))
    last[0] = t
    return orig_draw()
win.on_draw = drawn
def tick(_dt):
    now = time.perf_counter() - T0
    if not win.ctrl.intro and now > 2 and 'ended' not in st:
        st['ended'] = now; print('the opening ended at %.1f s' % now)
    if 'ended' in st and (win.llm.connected or BARE or now - st['ended'] > 40):
        print('brain ready %.1f s after the opening ended' % (now - st['ended']) if win.llm.connected else 'brain NOT ready'); report(); pyglet.app.exit()
    if now > 45: print('TIMEOUT'); report(); pyglet.app.exit()
def report():
    f = [x[1] for x in frames]
    if not f: print('no intro frames'); return
    srt = sorted(f)
    print('%s: intro frames n=%d  median %.1f ms  p95 %.1f  p99 %.1f  max %.1f  | over 33 ms: %d  over 50 ms: %d  over 100 ms: %d' % ('bare' if BARE else 'everything loading', len(f), statistics.median(f), srt[int(len(f) * .95)], srt[int(len(f) * .99)], max(f), sum(x > 33 for x in f), sum(x > 50 for x in f), sum(x > 100 for x in f)))
    pass
    agg = collections.Counter()
    for (tb, th, stack), v in samples.items():
        if tb <= 2.0: agg[(th, stack.split(' < ')[0] + ' < ' + stack.split(' < ')[1] if ' < ' in stack else stack)] += v
    print('busy loader frames in the first 2 s:'); [print('   ', v, k) for k, v in agg.most_common(10)]
    worst = sorted(frames, key=lambda x: -x[1])[:6]; print('worst frames (t s, ms):', [(round(a, 1), round(b)) for a, b in worst])
    try: print('timeline:', [(round(t, 1), n) for t, n in timeline.marks()][:20])
    except Exception as e: print('timeline n/a', e)
pyglet.clock.schedule_interval(tick, 0.2)
pyglet.app.run()
