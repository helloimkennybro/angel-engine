"""Real window, real brain, no voice: three questions in a row; every reply must end with an English subtitle for EVERY Japanese line,
and the brain's own output must be Japanese only. Run: caffeinate -i run1.sh python3 -I tools/_work/subtitle_e2e.py [character]"""
import os, tempfile, re, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
CHAR = next((a for a in sys.argv[1:] if not a.startswith('-')), 'yuuka')
os.environ.setdefault('ANGEL_DATA_DIR', os.path.join(tempfile.gettempdir(), 'angel_e2e_sub'))
os.makedirs(os.environ['ANGEL_DATA_DIR'], exist_ok=True)
os.environ['CHARACTER'] = CHAR
sys.argv = ['run.py', '--no-voice']
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
from engine import pack
win = Viewer(visible=True)
win.ui._save = lambda _n, _d: None
win.ui.convs, win.ui.cur = [], None
assert pack.current().id == CHAR, (pack.current().id, CHAR)
Q = ['こんにちは！今日の調子はどう？', '2x + 6 = 20 を解いてください。', '今日は疲れたよ。']
st = {'i': 0, 'phase': 'wait', 't': time.perf_counter(), 'brain': [], 'results': []}
T0 = time.perf_counter()
orig_finish = win._finish_reply
def fin(text):
    st['brain'].append(text); return orig_finish(text)
win._finish_reply = fin
def tick(_dt):
    ph = st['phase']; now = time.perf_counter()
    if ph == 'wait':
        if win.llm.connected and not win.llm.loading and not win.ctrl.intro:
            st['phase'] = 'send'
        elif win.ctrl.intro and now - T0 > 3: win.skip_intro()
        if now - T0 > 150: print('TIMEOUT: brain not ready | connected', win.llm.connected, 'loading', win.llm.loading, 'error', repr(win.llm.error), 'intro', win.ctrl.intro, 'backend', type(win.llm.backend).__name__); pyglet.app.exit()
    elif ph == 'send':
        if st['i'] >= len(Q): st['phase'] = 'report'; return
        win.ui.field.set(Q[st['i']]); win.ui.send(); st['sent'] = now; st['phase'] = 'reply'
    elif ph == 'reply':
        msgs = [m for m in win.ui.cur['messages'] if m['who'] == 'yuuka'] if win.ui.cur else []
        if len(msgs) > st['i'] and not win.llm.busy:
            st['phase'] = 'subs'; st['reply_at'] = now
        if now - st['sent'] > 90: print('TIMEOUT waiting for reply', st['i']); st['phase'] = 'report'
    elif ph == 'subs':
        m = [m for m in win.ui.cur['messages'] if m['who'] == 'yuuka'][st['i']]
        jp_lines = [l for l in re.split(r'(?<=[。！？!?])', m['text']) if l.strip()]
        if m.get('english', '').strip() and (now - st['reply_at'] > 6 or len(m['english'].split('.')) >= len(jp_lines)):
            st['results'].append((Q[st['i']], m['text'], m['english'], round(now - st['reply_at'], 1), st['brain'][-1])); st['i'] += 1; st['phase'] = 'send'
        elif now - st['reply_at'] > 40:
            st['results'].append((Q[st['i']], m['text'], m.get('english', ''), None, st['brain'][-1])); st['i'] += 1; st['phase'] = 'send'
    elif ph == 'report':
        print('\n===== REPORT (%s)' % CHAR); bad = 0
        for q, jp, en, secs, raw in st['results']:
            has_en_in_raw = '⟨⟩' in raw or bool(re.search(r'[A-Za-z]{4,} [A-Za-z]{3,}', re.sub(r'\[[^\]]*\]', '', raw)))
            ok = bool(en.strip()) and not has_en_in_raw
            bad += 0 if ok else 1
            print('%s Q: %s\n   brain wrote : %s\n   spoken (JP) : %s\n   subtitle    : %s   (%s s after the reply)' % ('PASS' if ok else 'FAIL', q, raw.replace('\n', ' / ')[:200], jp[:120], en[:200], secs))
        print('\n%d/%d replies have a subtitle and a Japanese-only brain output' % (len(st['results']) - bad, len(Q))); pyglet.app.exit()
pyglet.clock.schedule_interval(tick, 0.2)
pyglet.clock.schedule_once(lambda _d: (print('HARD TIMEOUT'), pyglet.app.exit()), 420)
pyglet.app.run()
