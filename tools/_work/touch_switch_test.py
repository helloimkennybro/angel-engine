"""Head-pat lines with her real voice, in the real window (opened behind the user's work).
1. Pat until she starts a line, switch outfit (Yuuka -> Pajama Yuuka) while it is being made, then pat again: every line shown must
   be a different one, each shown once (user report 2027-01-02: after a switch mid-line, the same line came over and over).
2. Spam her head (a click every 0.12 s for 25 s): lines must not pile up (user report: spamming queued up every line), so at
   most one touch line is ever waiting in her voice at a time.
usage: touch_switch_test.py   (needs her voice installed; lowest priority: taskpolicy -b nice -n 20)"""
import os, sys, time
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
sys.path.insert(0, os.path.join(G, 'tools', '_work')); sys.path.insert(0, os.path.join(G, 'tools'))
ok = fail = 0


def check(n, c, extra=''):
    global ok, fail
    ok += bool(c); fail += (not c); print(('PASS ' if c else 'FAIL ') + n + ((' ' + str(extra)) if extra else ''), flush=True)


import iso_env; iso_env.isolate('yuuka')
from behind import keep_behind; keep_behind()
sys.argv = ['run.py', '--no-llm-autoload']
import arcade
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import main as M

win = M.Viewer(); win.ui._save = lambda *_: None
t0 = time.perf_counter()
requested, shown, spoken = [], [], []            # (time, text)
last_speech = [None]
orig_add = win.ui.add


def add(who, text, *a, **k):
    if who != 'user':
        shown.append((round(time.perf_counter() - t0, 1), text))
    return orig_add(who, text, *a, **k)


win.ui.add = add


def wrap_touch():
    say = win.touch.say

    def logged(line):
        rid = say(line)
        requested.append((round(time.perf_counter() - t0, 1), line, rid))
        return rid
    win.touch.say = logged


def frames(n):
    for _ in range(n):
        win.on_update(1 / 60); win.on_draw()
        sp = win.ctrl.speech
        key = sp.get('rid') if sp else None
        if key is not None and key != last_speech[0]:
            spoken.append((round(time.perf_counter() - t0, 1), key))
        last_speech[0] = key


def head_point():
    w, h = win.get_size()
    pts = [(x, y) for x in range(0, w, 8) for y in range(0, h, 8)
           if win.model.touch_region(*win.to_skeleton(x, y)) == 'head' and win.ui.target(x, y)[0] is None]
    return pts[len(pts) // 2]


def pat(px, py, every=0.4):
    win.on_mouse_motion(px, py, 0, 0)
    win.on_mouse_press(px, py, arcade.MOUSE_BUTTON_LEFT, 0); frames(max(1, int(every * 30)))
    win.on_mouse_release(px, py, arcade.MOUSE_BUTTON_LEFT, 0); frames(max(1, int(every * 30)))


if win.ctrl.intro:
    win.skip_intro()
frames(60)
VOICE_WAIT = float(os.environ.get('VOICE_WAIT') or 180)      # a slow PC (CI's 2 cores) needs longer
PAT_SECONDS = float(os.environ.get('PAT_SECONDS') or 75)
while win.voice is not None and not win.voice.ready.is_set() and time.perf_counter() - t0 < VOICE_WAIT:
    frames(10); time.sleep(0.05)
check('her voice is ready', win.voice is not None and win.voice.ready.is_set())
wrap_touch()
DELAY = float(os.environ.get('VOICE_DELAY') or 0)      # act like a slow PC: each line reaches her voice this many s late
if DELAY and win.voice is not None:
    import threading
    real_say = win.voice.say
    def slow_say(text, *a, **k):
        if k.get('think', True):
            return real_say(text, *a, **k)
        rid = win.ctrl.new_response()
        k['rid'] = rid
        win.voice.requests[rid] = ('neutral', 0.6, [])      # (asked for: it counts as waiting in her voice from now)
        threading.Timer(DELAY, lambda: None if rid in cancelled else real_say(text, *a, **k)).start()
        return rid
    cancelled = set()
    real_cancel = win.voice.cancel
    def cancel(rid):
        cancelled.add(rid)
        win.voice.requests.pop(rid, None)
        return real_cancel(rid)
    win.voice.say, win.voice.cancel = slow_say, cancel
px, py = head_point()
# ---- 1. a switch while a line is being made
t = time.perf_counter()
while not requested and time.perf_counter() - t < max(90, PAT_SECONDS):
    pat(px, py)
check('a head-pat line was asked for', bool(requested), len(requested))
if os.environ.get('SWITCH_WHEN') == 'speaking':     # mid-line: while she is saying it, not while it is being made
    t = time.perf_counter()
    while win.ctrl.speech is None and time.perf_counter() - t < max(30, PAT_SECONDS):
        frames(2)
    frames(20)
    check('switched while she was saying the line', win.ctrl.speech is not None)
win.switch_character('yuuka_pajama')
if win.ctrl.intro:
    win.skip_intro()
wrap_touch()
frames(60)
px, py = head_point()
n_before = len(requested)
t = time.perf_counter()
while time.perf_counter() - t < PAT_SECONDS:
    pat(px, py)
after = [s for s in shown if s[0] >= requested[n_before - 1][0]]
texts = [s[1] for s in after]
print('asked for:', [(r[0], r[2], r[1][:30]) for r in requested])
print('shown:', [(s[0], s[1][:30]) for s in shown])
print('spoken rids:', spoken)
check('after the switch she kept talking (lines shown)', len(texts) >= 2, len(texts))
check('no line shown twice', len(texts) == len(set(texts)), texts)
# ---- 2. spam
req0, t = len(requested), time.perf_counter()
worst = 0
while time.perf_counter() - t < 25:
    pat(px, py, every=0.06)
    waiting = [r for r in win.voice.requests if r not in win.ctrl.retired and not (win.ctrl.speech and win.ctrl.speech.get('rid') == r)] \
        if win.voice is not None else []
    if len(waiting) > worst:
        print('  %.1f s: waiting in her voice %s, playing %s' % (time.perf_counter() - t0, waiting,
              win.ctrl.speech.get('rid') if win.ctrl.speech else None), flush=True)
    worst = max(worst, len(waiting))
frames(300)
print('spam: lines asked for', len(requested) - req0, ' most waiting in her voice at once', worst)
check('spam: at most one line waiting in her voice at a time', worst <= 1, worst)
print('RESULT %d passed, %d failed' % (ok, fail))
win.close()
sys.stdout.flush(); os._exit(1 if fail else 0)
