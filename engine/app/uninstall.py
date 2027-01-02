"""Removing Angel Engine from a Mac (Settings > Advanced). Windows has its uninstaller (tools/installer_windows.iss), which asks the
same question.

Two choices:
  keep_data=True   the app goes; the user's folder stays (~/Library/Application Support/Angel Engine: chats, settings, characters,
                   downloaded models), so installing again picks everything up without downloading 10 GB again.
  keep_data=False  the app and that folder go, and the app's own caches and saved window state.

Only an installed copy can remove itself: the app must run from an "Angel Engine.app" bundle with ANGEL_HOME at the standard place.
A source checkout (a developer's folder) is never touched. The deleting is done by a small detached shell script that waits for the
app to quit first (a running program cannot remove its own files cleanly), then deletes exactly the paths listed here.
"""
import os
import shlex
import subprocess
import sys
import tempfile

BUNDLE_ID = 'app.angelengine.AngelEngine'
APP_NAME = 'Angel Engine'


def _standard_home():
    return os.path.join(os.path.expanduser('~'), 'Library', 'Application Support', APP_NAME)


def _is_ours(app):
    """An Angel Engine .app: its launcher is Contents/MacOS/Angel Engine (1.1.2 on) or AngelEngine (before)."""
    return any(os.path.isfile(os.path.join(app, 'Contents', 'MacOS', n)) for n in ('Angel Engine', 'AngelEngine'))


def bundle():
    """The running app's bundle (.../Angel Engine.app), or '' when this is not an installed Mac app."""
    if sys.platform != 'darwin':
        return ''
    path = os.path.realpath(sys.executable)
    while path and path != os.path.dirname(path):
        if path.endswith('.app') and _is_ours(path):
            return path
        path = os.path.dirname(path)
    return ''


def available():
    """'' when this copy can remove itself, else why not (shown in Settings)."""
    if sys.platform != 'darwin':
        return 'Use Windows Settings > Apps, or the uninstaller.'
    if not bundle():
        return 'This copy runs from its source folder; only the installed app removes itself.'
    home = os.environ.get('ANGEL_HOME', '')
    if not home or os.path.realpath(home) != os.path.realpath(_standard_home()):
        return 'Its files are in an unusual place (%s); remove them by hand.' % (home or '?')
    return ''


def app_copies():
    """Every installed copy of the app to remove: the running bundle (unless it runs from the disk image or a translocated copy, which
    are not the installed one) and the copies in /Applications and ~/Applications."""
    out = []
    here = bundle()
    if here and not here.startswith('/Volumes/') and '/AppTranslocation/' not in here:
        out.append(here)
    for base in ('/Applications', os.path.join(os.path.expanduser('~'), 'Applications')):
        p = os.path.join(base, APP_NAME + '.app')
        if _is_ours(p) and p not in out:
            out.append(p)
    return out


def targets(keep_data):
    """The exact paths that will be deleted."""
    home = os.path.expanduser('~')
    out = app_copies()
    out += [os.path.join(home, 'Library', 'Caches', BUNDLE_ID),
            os.path.join(home, 'Library', 'Saved Application State', BUNDLE_ID + '.savedState'),
            os.path.join(home, 'Library', 'Preferences', BUNDLE_ID + '.plist'),
            os.path.join(home, 'Library', 'Logs', APP_NAME)]
    if not keep_data:
        out.append(_standard_home())
        from engine import paths
        if paths.HOME and os.path.realpath(paths.HOME) != os.path.realpath(_standard_home()):
            out.append(paths.HOME)                     # her files, moved to another folder (engine/app/home_place.py)
    return [p for p in out if _safe(p)]


def _safe(path):
    """Never anything but the app's own bundle and folders: no home folder, no system folder, nothing short."""
    p = os.path.realpath(path)
    home = os.path.realpath(os.path.expanduser('~'))
    if p in ('/', home, '/Applications', os.path.join(home, 'Applications'), os.path.join(home, 'Library')):
        return False
    name = os.path.basename(p)
    return name in (APP_NAME + '.app', APP_NAME, BUNDLE_ID, BUNDLE_ID + '.savedState', BUNDLE_ID + '.plist')


def size_of(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def start(keep_data):
    """Start the remover (it waits for this process to end) and return the paths it will delete. The caller then quits the app."""
    why = available()
    if why:
        raise RuntimeError(why)
    paths = targets(keep_data)
    script = os.path.join(tempfile.gettempdir(), 'angel_engine_uninstall.sh')
    lines = ['#!/bin/sh',
             '# Angel Engine is removing itself (Settings > Advanced). Waits for the app to quit, then deletes these paths.',
             'while kill -0 %d 2>/dev/null; do sleep 0.3; done' % os.getpid(),
             'sleep 1']
    lines += ['rm -rf %s' % shlex.quote(p) for p in paths]
    lines += ['rm -f "$0"']
    with open(script, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    os.chmod(script, 0o700)
    subprocess.Popen(['/bin/sh', script], start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    return paths
