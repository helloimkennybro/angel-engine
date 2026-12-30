"""Frame times in the real window while the brain writes a long reply. usage: lag_with_brain.py <character> [--noload]
Prints idle frames (brain loaded, not writing) against frames while it writes (and the median of the brain's own tokens/s)."""
import os, sys, time, statistics as st
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
sys.path.insert(0, os.path.join(G, 'tools', '_work'))
character = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith('-') else 'yuuka'
import iso_env; iso_env.isolate(character, characters=False)
sys.argv = ['run.py', '--no-voice']
import arcade
if os.environ.get('SWITCH'): sys.setswitchinterval(float(os.environ['SWITCH']))
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import main as M
win = M.Viewer(); win.ui._save = lambda *_: None
win.ui.convs, win.ui.cur = [], None
if win.ctrl.intro: win.skip_intro()
def step(n=1):
    out = []
    for _ in range(n):
        t = time.perf_counter(); win.on_update(1 / 60); win.on_draw(); out.append((time.perf_counter() - t) * 1000)
    return out
t0 = time.time()
while win.llm.loading or not win.llm.connected:
    step(); time.sleep(0.01)
    if time.time() - t0 > 240: print('brain did not load'); sys.exit(2)
print('brain ready after %.1f s' % (time.time() - t0), flush=True)
if os.environ.get('PRELOAD_MARIAN'):
    from engine.llm import translator as TR
    TR._T._start(); TR._T.q.put(('load', 'marian'))
    while 'marian' not in TR._T.engines: step(); time.sleep(0.01)
    print('marian loaded', flush=True)
for _ in range(120): step()
idle = step(300)
win.send('Please tell me about your day, in a long, detailed way, with several paragraphs.')
t1 = time.time(); writing = []; toks0 = None
import cProfile, pstats
pr = cProfile.Profile() if os.environ.get('PROF') else None
if pr: pr.enable()
while win.llm.busy and time.time() - t1 < 40:
    writing += step(3)
if pr:
    pr.disable(); ps = pstats.Stats(pr); ps.sort_stats('cumulative').print_callers('core_model_loading|from_pretrained|translator')
def s(a): a = sorted(a); return 'median %.1f  p95 %.1f  p99 %.1f  worst %.1f ms (n=%d)' % (st.median(a), a[int(len(a) * .95)], a[int(len(a) * .99)], a[-1], len(a))
print('idle    ', s(idle)); print('writing ', s(writing) if writing else 'no frames')
print('reply: %d chars in %.1f s' % (sum(len(m.get('text','')) for m in win.ui.convs[-1:] for _ in [0]) if False else len(getattr(win.llm, 'last_text', '') or ''), time.time() - t1))
