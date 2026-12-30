"""Real first-run window: screenshots of ask / downloading / error / done, then a REAL download of a character into an empty folder
(set ANGEL_CHARACTERS_DIR before running). Run via run1.sh. Args: prefix."""
import os, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME); os.chdir(GAME)
from engine import paths
from engine.app import firstrun
import arcade
prefix = sys.argv[1] if len(sys.argv) > 1 else '71_firstrun'
cid = os.environ.get('CID', 'yuuka_pajama')
needs = firstrun.needs_for(cid)
print('needs:', [(c, n, st['missing'], st['bytes']) for c, n, st in needs])
win = firstrun.FirstRun(needs)
def frames(n=3):
    for _ in range(n): win.on_update(1 / 60); win.on_draw(); win.flip()
def shot(tag):
    frames(2); arcade.get_image().convert('RGB').save(os.path.join(GAME, 'images', '%s_%s.png' % (prefix, tag))); print('saved', tag, flush=True)
shot('ask')
win.on_mouse_motion(*[(b[0] + b[2]) / 2 for b in [win.buttons['go']]], *[(win.buttons['go'][1] + win.buttons['go'][3]) / 2] * 1, 0, 0) if False else None
x = (win.buttons['go'][0] + win.buttons['go'][2]) / 2; y = (win.buttons['go'][1] + win.buttons['go'][3]) / 2
win.on_mouse_motion(x, y, 0, 0); win.on_mouse_press(x, y, 1, 0)            # a real click on the button
t0 = time.time(); shown = False
while win.state == 'downloading' and time.time() - t0 < 120:
    frames(1)
    if not shown and win.prog['done'] > 0.35 * win.prog['total']:
        shot('downloading'); shown = True
    time.sleep(0.02)
print('state after download:', win.state, 'report:', win.report[:3], 'in %.1fs' % (time.time() - t0))
frames(2); shot('done' if win.state == 'done' else 'error')
from engine.pkgmgr import assets
print('missing now:', {c: assets.missing(c) for c, _n, _s in needs})
