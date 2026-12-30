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
import mlx_lm.tokenizer_utils as _TU, threading as _th, traceback as _tb
_orig_init = _TU.TokenizerWrapper.__init__
def _traced(self, *a, **k):
    t = time.perf_counter(); _orig_init(self, *a, **k)
    print('TOKENIZER-WRAPPER built in %.0f ms on thread %s by: %s' % ((time.perf_counter() - t) * 1000, _th.current_thread().name,
          ' < '.join('%s:%s' % (os.path.basename(f.filename), f.name) for f in reversed(_tb.extract_stack()[-6:-1]))), flush=True)
_TU.TokenizerWrapper.__init__ = _traced
from engine.llm.mlx import MLXBackend as _MB
_orig_reuse = _MB._reuse
def _dbg(self, ids):
    t = time.perf_counter(); r = _orig_reuse(self, ids)
    print('CACHE: prompt %d tokens, reused %d, to feed %d (%.0f ms)' % (len(ids), r[2], len(r[1]), (time.perf_counter() - t) * 1000), flush=True); return r
_MB._reuse = _dbg
if os.environ.get('FAKE_BRAIN'):
    def _fake(self, messages, params):
        time.sleep(0.25)                                        # the prefill
        for w in ('[happy] ', 'おはよう、', '先生。', '今日は、', 'いい天気ですね。', 'お仕事、', 'がんばりましょう。') * 6:
            time.sleep(0.05); yield w
    _MB.stream_chat = _fake
_calls = []
def _wrap(obj, name, label=None):
    f = getattr(obj, name); lab = label or ('%s.%s' % (getattr(obj, '__name__', type(obj).__name__), name))
    def w(*a, **k):
        t = time.perf_counter()
        try: return f(*a, **k)
        finally: _calls.append((lab, t, time.perf_counter() - t))
    setattr(obj, name, w)
for _n in ('on_update', 'draw', '_llm_events', '_dispatch_chat_queue', '_chat_messages', '_start_chat', '_sync_chat_waiting', 'save_chats'):
    if hasattr(M.Viewer, _n): _wrap(M.Viewer, _n)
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
import cProfile, pstats
import threading, collections, traceback
_main_samples = []
def _sampler():
    main = threading.main_thread().ident
    t_end = time.perf_counter() + 3.0
    while time.perf_counter() < t_end:
        fr = sys._current_frames().get(main)
        if fr is not None:
            st = [f for f in traceback.extract_stack(fr) if any(k in f.filename for k in ('/Game/', 'mlx_lm', 'transformers', 'torch', 'tokenizers', 'arcade', 'pyglet'))]
            _main_samples.append((time.perf_counter(), tuple('%s:%s' % (os.path.basename(f.filename), f.name) for f in st[-4:])))
        time.sleep(0.002)
threading.Thread(target=_sampler, daemon=True).start()
def _inst(obj, names):
    for n in names:
        if hasattr(obj, n): _wrap(obj, n, '%s.%s' % (type(obj).__name__, n))
import types
_names = [n for n in dir(win.ui) if not n.startswith('__') and isinstance(getattr(type(win.ui), n, None), types.FunctionType)]
_inst(win.ui, _names)
try:
    _txt = getattr(__import__('engine.app.ui', fromlist=['Txt']), 'Txt')
    for _n in ('__init__', 'set', 'draw', 'measure', 'width'):
        if hasattr(_txt, _n) and isinstance(getattr(_txt, _n), types.FunctionType): _wrap(_txt, _n, 'Txt.' + _n)
except Exception as exc: print('no Txt', exc)
_inst(win.ctrl, ('update', 'feel', 'think', 'set_state'))
import faulthandler, tempfile
_fh = open(os.path.join(tempfile.gettempdir(), 'lag_stacks.txt'), 'w')
send_t = time.perf_counter()
win.send(os.environ.get('LAGQ', 'Please tell me about your day, in a long, detailed way, with several paragraphs.'))
t1 = time.time(); writing = []; log = []; frames = []
while (win.llm.busy or win._active_chat is not None or win._chat_queue) and time.time() - t1 < 40:
    faulthandler.dump_traceback_later(0.06, exit=False, file=_fh)
    t = time.perf_counter(); win.on_update(1 / 60); win.on_draw(); ms = (time.perf_counter() - t) * 1000
    faulthandler.cancel_dump_traceback_later()
    writing.append(ms); log.append((time.perf_counter() - send_t, ms, win._chat_tokens, win.ctrl.state)); frames.append((t, time.perf_counter(), ms))
def s(a): a = sorted(a); return 'median %.1f  p95 %.1f  p99 %.1f  worst %.1f ms (n=%d)' % (st.median(a), a[int(len(a) * .95)], a[int(len(a) * .99)], a[-1], len(a))
print('idle    ', s(idle)); print('writing ', s(writing) if writing else 'no frames')
for (t0f, t1f, ms) in sorted(frames, key=lambda f: -f[2])[:4]:
    print('SLOW FRAME %.0f ms:' % ms)
    for lab, ts, dur in sorted((c for c in _calls if t0f <= c[1] <= t1f and c[2] > 0.012), key=lambda c: -c[2])[:9]:
        print('      %6.1f ms  %s' % (dur * 1000, lab))
worst = sorted(log, key=lambda r: -r[1])[:8]
print('worst frames (s after send, ms, tokens so far, state):')
for r in worst: print('   %6.2f s  %6.1f ms  tok=%3d  %s' % r)
first = next((r[0] for r in log if r[2] > 0), None); print('first token %.2f s after send' % (first or -1))
print('reply: %d chars in %.1f s' % (sum(len(m.get('text','')) for m in win.ui.convs[-1:] for _ in [0]) if False else len(getattr(win.llm, 'last_text', '') or ''), time.time() - t1))

_fh.flush()
