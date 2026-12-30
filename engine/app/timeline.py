"""Opt-in launch timeline: ANGEL_TIMELINE=1 appends "t+seconds event" lines to data/launch_timeline.log.

t+0 is this module's import (the app's first line of code) on time.perf_counter(), which macOS keeps across
processes: the voice server inherits ANGEL_TIMELINE_T0 through the environment and writes the same zero, so its
load phases land on the app's own timeline. Off: one environment lookup at import, mark() returns at once."""
import os
import time

ENABLED = os.environ.get('ANGEL_TIMELINE') == '1'
ROOT = not os.environ.get('ANGEL_TIMELINE_T0')                   # the app itself, not a helper it spawned
T0 = float(os.environ['ANGEL_TIMELINE_T0']) if not ROOT else time.perf_counter()
PATH = os.path.join(os.environ.get('ANGEL_DATA_DIR') or (os.path.join(os.environ['ANGEL_HOME'], 'data') if os.environ.get('ANGEL_HOME') else
                    os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'data')), 'launch_timeline.log')
if ENABLED and ROOT:                                             # children (voice server) share this zero
    os.environ['ANGEL_TIMELINE_T0'] = repr(T0)


def mark(event):
    """One timeline line. A no-op unless ANGEL_TIMELINE=1; never raises (a log must not break a launch)."""
    if not ENABLED:
        return
    try:
        with open(PATH, 'a', encoding='utf-8') as f:
            f.write('t+%.3f %s\n' % (time.perf_counter() - T0, event))
    except OSError:
        pass


if ENABLED and ROOT:
    try:
        open(PATH, 'w', encoding='utf-8').close()                # one launch = one file
    except OSError:
        pass
    mark('process start')
