"""Studio frame time per tab (ms per on_update+on_draw), and a profile of the slowest. Real window, no voice, writes
nothing. Run via run1.sh (low priority inflates absolute numbers; compare tabs and before/after)."""
import cProfile
import io
import os
import pstats
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
CH = os.environ.get('SHOT_CHARACTER', 'yuuka')
sys.argv = ['run.py', '--studio', '--no-voice', '--no-llm-autoload', '--character', CH]
import pyglet
from engine.app.main import Viewer

win = Viewer(visible=True)
win.FPS = 60
ui = win.ui
state = {'wait': 0}


def frame():
    win.on_update(1 / 60)
    win.on_draw()
    win.ctx.finish()


def measure(n=30):
    for _ in range(4):
        frame()
    t0 = time.perf_counter()
    for _ in range(n):
        frame()
    return (time.perf_counter() - t0) / n * 1000


def run():
    rows = []
    for tab in [t[0] for t in sys.modules['engine.app.studio'].TABS]:
        ui.open_tab(tab)
        rows.append((tab, measure()))
    base = 0
    print('ms per frame by tab:')
    for tab, ms in rows:
        print(f'  {tab:<11}{ms:7.1f}')
    worst = max(rows, key=lambda r: r[1])[0]
    only = os.environ.get('PROFILE_TAB') or worst
    ui.open_tab(only)
    for _ in range(4):
        frame()
    pr = cProfile.Profile()
    pr.enable()
    for _ in range(20):
        frame()
    pr.disable()
    out = io.StringIO()
    pstats.Stats(pr, stream=out).sort_stats('cumulative').print_stats(22)
    print('profile of', only)
    print('\n'.join(l[:150] for l in out.getvalue().splitlines() if l.strip())[:5200])
    # scrolling: a wheel burst in the current tab's list
    t0 = time.perf_counter()
    for i in range(30):
        ui.on_mouse_scroll(win.get_size()[0] - 200, 400, -2.0 if i % 2 else 2.0)
        frame()
    print('scroll burst: %.1f ms per frame' % ((time.perf_counter() - t0) / 30 * 1000))
    ui.open_tab('Pose')
    for _ in range(4):
        frame()
    key = ui._active_list()
    ui.on_mouse_scroll(win.get_size()[0] - 200, 400, -3.0)
    seq = []
    for _ in range(14):
        frame()
        seq.append(round(ui.scroll.get(key, 0.0), 1))
    print('eased scroll after one wheel step (30 pt each):', seq)
    ui.on_mouse_scroll(win.get_size()[0] - 200, 400, 99.0)
    for _ in range(30):
        frame()
    print('scrolled far up -> offset', ui.scroll.get(key, 0.0), '(never below 0)')


def go(_dt):
    if win.ctrl.intro:
        return
    state['wait'] += 1
    if state['wait'] < 8:
        for _ in range(20):
            win.on_update(1 / 60)
        return
    pyglet.clock.unschedule(go)
    try:
        run()
    finally:
        pyglet.app.exit()


pyglet.clock.schedule_interval(go, 0.25)
pyglet.app.run()
