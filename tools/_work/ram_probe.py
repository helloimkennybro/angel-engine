"""RAM of the real app: main window + voice process + brain, once loaded (silent: music 0, nothing is spoken).
Prints MB per process. Run via run1.sh only; one run."""
import os
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
sys.argv = ['run.py']
os.environ['CHARACTER'] = 'yuuka'
import psutil
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0
Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer

win = Viewer(visible=True)
win.FPS = 30
t0 = time.monotonic()
me = psutil.Process()


import subprocess, re
def foot(pid):
    out = subprocess.run(['footprint', '-p', str(pid)], capture_output=True, text=True).stdout
    m = re.search(r'Footprint:\s*([\d.]+)\s*(KB|MB|GB)', out)
    return float(m.group(1)) * {'KB': 1 / 1024, 'MB': 1, 'GB': 1024}[m.group(2)] if m else 0.0


def report(tag):
    rows = [('main window (+ brain, in-process)', foot(os.getpid()))]
    for ch in me.children(recursive=True):
        try:
            rows.append(((ch.cmdline() or ['?'])[-1][-34:], foot(ch.pid)))
        except psutil.Error:
            pass
    m = psutil.virtual_memory()
    print(f'--- {tag} t={time.monotonic() - t0:.0f}s  app total (footprint) {sum(r[1] for r in rows):.0f} MB '
          f'| system available {m.available / 2 ** 30:.1f} GB | pressure-free {os.popen("sysctl -n kern.memorystatus_level").read().strip()}%', flush=True)
    for n, mb in rows:
        print(f'    {mb:7.0f} MB  {n}', flush=True)


state = {'n': 0}


def tick(_dt):
    state['n'] += 1
    llm = getattr(win, 'llm', None)
    if state['n'] in (3, 8): print('  [brain] connected=%s loading=%s error=%s' % (getattr(llm, 'connected', None), getattr(llm, 'loading', None), getattr(llm, 'last_error', None) or getattr(llm, 'error', None)), flush=True)
    ready = (win.voice is not None and getattr(win.voice, 'ready', False)) and (llm and llm.connected)
    if ready or time.monotonic() - t0 > 150:
        report('ready' if ready else 'timeout')
        pyglet.clock.schedule_once(lambda _d: (report('after 6 s idle'), win.on_close()), 6.0)
        pyglet.clock.unschedule(tick)


pyglet.clock.schedule_interval(tick, 1.0)
pyglet.app.run()
