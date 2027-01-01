"""After the first-run window has closed, the app's own window must keep running (it used to be told to exit in its first frame).
Opens two small windows, downloads nothing.    python3 tools/_work/firstrun_handoff_test.py    (Linux without a screen: xvfb-run -a ...)"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from behind import keep_behind  # noqa: E402
keep_behind()
import arcade
import pyglet

from engine.app import firstrun

firstrun.assets.fetch = lambda *a, **k: {'failed': [], 'nolink': [], 'cancelled': False, 'ok': []}
firstrun.assets.missing = lambda c: 0
status = {'bytes': 1, 'missing': 1, 'hosts': ['test'], 'license': ''}
assert firstrun.run([('test', 'Test', status)], auto=True) is True, 'the first run did not complete'
window = arcade.Window(320, 200, 'main window')
start = time.time()
pyglet.clock.schedule_once(lambda dt: arcade.exit(), 2)
arcade.run()
ran = time.time() - start
window.close()
assert ran > 1.5, 'the main window was closed after %.2f s' % ran
print('PASS: the main window kept running (%.1f s)' % ran)
