"""Lecture mode, end to end in the real window with the real model and voice: ask for a lecture, time everything, measure the window's
frame times while she writes and speaks, then (optionally) stop her mid-lecture. Audio is muted; timing is real.

    caffeinate -i python3 tools/_work/lecture_e2e.py [stop]       (a model and the voice must be installed)"""
import os, statistics, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
STOP = 'stop' in sys.argv[1:]
NORMAL = 'normal' in sys.argv[1:]            # the same question as an ordinary reply (lecture mode off): the frame-time baseline
sys.argv = ['run.py']
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(visible=True)
win.ui._save = lambda _n, _d: None
win.ui.convs, win.ui.cur = [], None
ui = win.ui
T0 = time.perf_counter()
now = lambda: round(time.perf_counter() - T0, 2)
ev, frames, st = [], [], {'phase': 'wait', 'sent_at': None, 'last_frame': None, 'first_tok': None, 'tokens': 0, 'speaking': False}
def mark(what): ev.append((now(), what)); print('  %6.2f  %s' % (now(), what), flush=True)

orig_poll = win.llm.poll
def poll():
    out = orig_poll()
    for kind, value in out:
        if kind == 'token':
            st['tokens'] += 1
            if st['first_tok'] is None: st['first_tok'] = time.perf_counter(); mark('first token (%.2f s after sending)' % (st['first_tok'] - st['sent_at']))
        elif kind in ('done', 'stopped'): mark('model %s (%d tokens, %d chars)' % (kind, st['tokens'], len(win._chat_response)))
    return out
win.llm.poll = poll
orig_send = win._lecture_send
def lsend(group, final):
    mark('part %d -> voice%s: %s' % (win._lecture['n'], ' (final)' if final else '', group.replace('\n', ' / ')[:70]))
    return orig_send(group, final)
win._lecture_send = lsend
orig_chunk = win._on_chunk_play
def cplay(rid, text):
    mark('chunk starts playing: %s' % text[:40]); st.setdefault('en', []).append(bool(win._card_english(text))); return orig_chunk(rid, text)
win._on_chunk_play = cplay
if win.voice is not None: win.voice.on_chunk_play = cplay

def frame(_dt):
    t = time.perf_counter()
    if st['last_frame'] is not None and st['phase'] == 'lecture': frames.append((t - st['last_frame']) * 1000)
    elif st['last_frame'] is not None and st['phase'] == 'idle': st.setdefault('base', []).append((t - st['last_frame']) * 1000)
    st['last_frame'] = t
orig_draw = win.on_draw
def drawn():
    frame(0); return orig_draw()
win.on_draw = drawn
import wave
durs = []                                            # length of each chunk, in the order they arrive (= the order they play)
orig_play = win.ctrl.play_audio
def pa(name, transcript=None, queued=False, last=False, feel=None, on_start=None):
    try:
        if not queued: raise OSError        # (a queued chunk comes back here when its turn comes: counted once, on arrival)
        with wave.open(name) as w: durs.append((time.perf_counter() - T0, w.getnframes() / w.getframerate()))
    except Exception: pass
    return orig_play(name, transcript, queued, last, feel, on_start)
win.ctrl.play_audio = pa

def tick(_dt):
    ph = st['phase']
    if ph == 'wait':
        ready = win.voice is not None and win.voice.ready.is_set() and win.llm.connected and not win.llm.loading
        if ready and not win.ctrl.intro:
            mark('everything ready'); st['phase'] = 'idle'; st['t'] = time.perf_counter()
        elif win.ctrl.intro and time.perf_counter() - T0 > 3: win.skip_intro()
        if time.perf_counter() - T0 > 150: print('TIMEOUT waiting for the model and voice'); pyglet.app.exit()
    elif ph == 'idle' and time.perf_counter() - st['t'] > 4.0:
        ui.settings['lecture'] = not NORMAL; ui.settings['speak'] = True
        ui.field.set('分数の足し算を、簡単に教えてください。' if NORMAL else '分数の足し算を、例を入れて丁寧に講義してください。'); st['sent_at'] = time.perf_counter(); st['phase'] = 'lecture'
        mark('send: lecture request'); ui.send()
    elif ph == 'lecture':
        speaking = win.ctrl.state == 'SPEAKING'
        if speaking and not st['speaking']: st['speaking'] = True; st['spoke_at'] = time.perf_counter(); mark('SPEAKING begins (%.2f s after sending)' % (st['spoke_at'] - st['sent_at']))
        if STOP and speaking and time.perf_counter() - st['spoke_at'] > 5 and 'stopped' not in st:
            st['stopped'] = time.perf_counter(); mark('--- Cmd+. pressed (model still writing: %s, voice rid pending: %s)' % (win.llm.busy, win._voice_chat_rid is not None)); win.stop_speaking()
        if st['speaking'] and not speaking and win._lecture is None and not win.llm.busy and (win._voice_chat_rid is None or win._voice_chat_rid in win.voice.stats) \
                and time.perf_counter() - st['spoke_at'] > 2:
            mark('SPEAKING ended'); st['phase'] = 'done'; st['t'] = time.perf_counter()
        if time.perf_counter() - st['sent_at'] > 240: print('TIMEOUT: lecture did not finish'); st['phase'] = 'done'; st['t'] = 0
    elif ph == 'done' and time.perf_counter() - st['t'] > 1.0:
        report(); pyglet.app.exit()
pyglet.clock.schedule_interval(tick, 0.1)

def pct(a, p): a = sorted(a); return a[min(len(a) - 1, int(len(a) * p))]
def report():
    print('\n===== REPORT')
    msg = [m for m in (ui.cur or {'messages': []})['messages'] if m['who'] == 'yuuka']
    rid = win._lecture_log['rid']; stats = win.voice.stats.get(rid, {}) if win.voice else {}
    print('lines spoken:', len(win._lecture_log['lines']), '| voice done:', {k: stats.get(k) for k in ('chunks', 'sentences', 'first_chunk_s', 'audio_s', 'total_s', 'cancelled')})
    if msg: print('chat message: %d chars Japanese, %d chars English' % (len(msg[-1]['text']), len(msg[-1].get('english', ''))))
    base, lec = st.get('base', []), frames
    for name, a in (('idle  ', base), ('lecture', lec)):
        if a: print('%s frames: n=%d median %.1f ms  p95 %.1f  p99 %.1f  max %.1f  | over 50 ms: %d' % (name, len(a), statistics.median(a), pct(a, .95), pct(a, .99), max(a), sum(1 for x in a if x > 50)))
    parts = [e for e in ev if 'part' in e[1]]; plays = [e for e in ev if 'chunk starts' in e[1]]
    if plays and st.get('sent_at'):
        print('first audio %.2f s after sending; %d parts, %d chunks played' % (plays[0][0] - (st['sent_at'] - T0), len(parts), len(plays)))
        stalls = [max(0.0, b[0] - (a[0] + d[1])) for a, b, d in zip(plays, plays[1:], durs)]
        print('chunk lengths (s):', [round(d[1], 1) for d in durs])
        print('silence between chunks (s): %s  | total %.2f, worst %.2f' % ([round(v, 2) for v in stalls], sum(stalls), max(stalls) if stalls else 0))
    en = st.get('en', []); print('subtitle already there when the line started playing: %d of %d chunks' % (sum(en), len(en)))
    print('state now:', win.ctrl.state, '| _lecture:', win._lecture, '| voice rid:', win._voice_chat_rid)
pyglet.clock.schedule_once(lambda _d: (print('HARD TIMEOUT'), pyglet.app.exit()), 420)
pyglet.app.run()
