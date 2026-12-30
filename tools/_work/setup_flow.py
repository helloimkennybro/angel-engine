"""The setup window as a new user meets it: an empty ANGEL_HOME, real clicks, real downloads (her files completely; the models only for some
seconds, then Pause and go on). About a minute.    python3 tools/_work/setup_flow.py [image prefix]"""
import os
import shutil
import sys
import tempfile
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
home = tempfile.mkdtemp(prefix='angel_setup_')
os.environ['ANGEL_HOME'] = home
sys.path.insert(0, GAME)
os.chdir(GAME)
from engine.app import firstrun, seed
from engine.pkgmgr import assets, models
from engine import paths
import arcade

prefix = sys.argv[1] if len(sys.argv) > 1 else '240_setup'
bad = []


def check(name, ok, extra=''):
    print('PASS' if ok else 'FAIL', name, extra, flush=True)
    bad.append(name) if not ok else None


def click(win, name):
    b = win.buttons[name]
    win.on_mouse_press((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, 1, 0)


def frames(win, seconds=0.0, until=None):
    end = time.time() + seconds
    while True:
        win.dispatch_events(); win.on_update(1 / 60); win.on_draw(); win.flip()
        if (until and until()) or time.time() >= end:
            return
        time.sleep(0.02)


def shot(win, tag):
    frames(win, 0.2)
    win.on_draw()                                        # (read what was drawn before the flip hands the buffer over)
    arcade.get_image().convert('RGB').save(os.path.join(GAME, 'images', '%s_%s.png' % (prefix, tag)))


try:
    check('the definitions are copied into the new home', seed.seed_home() > 0)
    sys.path.insert(0, os.path.join(GAME, 'tools'))
    import publish_scan                                  # (this checkout also holds her art: keep only what an installed app ships)
    shipped = set(publish_scan.file_list())
    for base, _dirs, names in os.walk(paths.CHARACTERS):
        for n in names:
            if 'characters/' + os.path.relpath(os.path.join(base, n), paths.CHARACTERS).replace(os.sep, '/') not in shipped:
                os.remove(os.path.join(base, n))
    needs = firstrun.needs_for('yuuka') + firstrun.model_needs()
    check('it asks for her files, voice, brain and subtitles', [n[0] for n in needs] == ['yuuka', 'model:voice', 'model:brain', 'model:subtitles'], str([(n[0], round(n[2]['bytes'] / 1e6)) for n in needs]))
    win = firstrun.FirstRun(needs)
    shot(win, 'ask')
    click(win, 'go')
    frames(win, 45, lambda: win.prog['done'] > 60e6 or win.state != 'downloading')
    shot(win, 'downloading')
    check('her files are complete and the voice is arriving', 'yuuka' in win.finished and win.state == 'downloading', '%.0f MB' % (win.prog['done'] / 1e6))
    click(win, 'cancel')
    frames(win, 10, lambda: win.state == 'ask')
    part = os.path.join(paths.MODELS, 'Irodori-TTS-v4.1-Small-MF', 'model.safetensors.part')
    size = os.path.getsize(part) if os.path.isfile(part) else 0
    check('Pause keeps what arrived', win.state == 'ask' and size > 20e6, '%.0f MB' % (size / 1e6))
    check('the unfinished file does not count as there', len(models.missing_files(models.packs()[0])) >= 1)
    shot(win, 'paused')
    click(win, 'go')
    frames(win, 6, lambda: win.prog['done'] > 15e6)
    grown = os.path.getsize(part)
    check('it goes on from there', grown > size, '%.0f MB' % (grown / 1e6))
    win.cancel.set(); frames(win, 10, lambda: win.state == 'ask')
    win.report = [('model:voice', 'Irodori-TTS-v4.1-Small-MF/model.safetensors', 'could not reach huggingface.co: timed out')]
    win.state = 'error'; frames(win); shot(win, 'error')
    check('after an error she can still start without the rest', bool(win.buttons.get('less')))
    click(win, 'less'); frames(win)
    check('and does', win.state == 'done')
    win.close()
    real, models.shutil = models.shutil, type('S', (), {'disk_usage': staticmethod(lambda p: type('U', (), {'free': 3 << 30})())})
    win = firstrun.FirstRun(firstrun.model_needs()); frames(win); click(win, 'go'); shot(win, 'disk')
    check('too little disk space is said before anything starts', win.state == 'ask' and 'disk space' in win.disk, win.disk)
    models.shutil = real
    click(win, 'less'); frames(win)
    check('only models missing: she starts without them at once', win.state == 'done')
    win.close()
    check('her files are verified on disk', assets.missing('yuuka') == 0)
finally:
    shutil.rmtree(home, ignore_errors=True)
print('%d failed' % len(bad))
sys.exit(1 if bad else 0)
