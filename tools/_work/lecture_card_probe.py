"""Real window + the real brain + a FAKE voice server (silent audio, real delays): a normal reply, then Lecture mode switched on in Settings,
then a question. Records the speech card every frame and reports: did the PREVIOUS reply's card come back, and did she rant (how many parts).
usage: lecture_card_probe.py [character]"""
import os, sys, time
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
sys.path.insert(0, os.path.join(G, 'tools', '_work'))
character = sys.argv[1] if len(sys.argv) > 1 else 'yuuka'
VARIANT = sys.argv[2] if len(sys.argv) > 2 else 'A'       # A: lecture switched on after the reply is done; B: switched on while a reply is being written
import iso_env; iso_env.isolate(character, characters=False)
sys.argv = ['run.py', '--no-voice']
import arcade
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import main as M
import fake_voice
win = M.Viewer(); ui = win.ui; ui._save = lambda *_: None
ui.convs, ui.cur = [], None
if win.ctrl.intro: win.skip_intro()
fake_voice.install(win)
ui.settings['speak'] = True; ui.settings['lecture'] = False
rows = []
def frame():
    win.on_update(1 / 60); win.on_draw()
    thinking = (ui.waiting or ui.pending is not None) and ui.state == 'THINKING'
    rows.append((time.perf_counter(), ui.card_p, '' if thinking else ui.card_text, bool(ui.waiting), ui.pending is not None, win.ctrl.state))   # (the text as DRAWN)
    time.sleep(max(0.0, 1 / 60 - 0.004))
def run_until(pred, limit):
    t = time.time()
    while time.time() - t < limit:
        frame()
        if pred(): return True
    return False
t0 = time.time()
while not win.llm.connected and time.time() - t0 < 200: frame()
print('brain ready after %.1f s' % (time.time() - t0), flush=True)
def ask(text):
    ui.field.set(text); ui.send()
def settled(): return not win.llm.busy and win._lecture is None and win.ctrl.state in ('IDLE', 'LISTENING') and not ui.waiting and win._active_chat is None
# 1) an ordinary reply
ask('Hi!'); run_until(lambda: win.ctrl.state == 'SPEAKING', 60); run_until(settled, 60)
first = ui.card_text
for _ in range(60 * 8): frame()                                        # the card fades away
print('first reply on the card: %r  card_p now %.2f' % (first[:30], ui.card_p), flush=True)
# 2) Lecture mode ON, in the settings
parts = []
orig = win._lecture_send
def lsend(group, final): parts.append(group); return orig(group, final)
win._lecture_send = lsend
if VARIANT == 'A':
    ui.settings['lecture'] = True; ui.on_setting('lecture', True)
    for _ in range(60): frame()
    mark = len(rows)
    ask('Tell me about your day, I want to hear all of it.')
else:
    mark = len(rows)
    ask('Tell me about your day, I want to hear all of it.')           # sent with lecture mode still OFF ...
    for _ in range(40): frame()
    ui.modal_open = True
    for _ in range(30): frame()
    ui.settings['lecture'] = True; ui.on_setting('lecture', True)      # ... and switched on in the settings while she is thinking
    for _ in range(30): frame()
    ui.modal_open = False
run_until(lambda: win.ctrl.state == 'SPEAKING' and win._lecture is None and not win.llm.busy, 150)
run_until(settled, 120)
stale = [(round(t - rows[mark][0], 2), round(p, 2), s) for t, p, s, wt, pd, st in rows[mark:] if p > 0.05 and s and s == first]
print('lecture parts sent: %d   (a rant is many lines)' % len(parts), flush=True)
print('frames where the PREVIOUS reply was on the card after the question was sent: %d' % len(stale), flush=True)
if stale: print('   first/last:', stale[0], stale[-1], flush=True)
ev = []
last = None
for t, p, s, wt, pd, st in rows[mark:]:
    key = (round(p, 1) > 0.05, s[:14], wt, pd, st)
    if key != last: ev.append('%5.1fs p=%.2f %-16r waiting=%d pending=%d %s' % (t - rows[mark][0], p, s[:14], wt, pd, st)); last = key
print('card timeline after the question:'); print('\n'.join('   ' + e for e in ev[:40]))
