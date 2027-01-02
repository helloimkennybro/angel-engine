"""Where her files are kept (chats, settings, characters, downloaded models: many GB), and moving them to another folder or drive.

The installed app's launcher always points ANGEL_HOME at the standard folder (macOS ~/Library/Application Support/Angel Engine,
Windows %LOCALAPPDATA%\\Angel Engine). After a move that folder keeps only a pointer (place.json, and place.txt for the Windows
uninstaller) saying where the files went; engine/paths.py follows it, in the app and in every helper it starts.

A move copies every file (reading works on files that are open), then switches the pointer and restarts the app. The old copy is
deleted at the next start, before anything opens it (Windows cannot delete open files). On a Mac, a move on the same disk is a rename.
Only an installed copy (ANGEL_HOME set) can move its files; a source checkout keeps them beside the code."""
import json
import os
import shutil
import subprocess
import sys
import threading

from engine import paths

NAME = 'Angel Engine'
SKIP = ('cache', 'place.json', 'place.txt')        # rebuilt by themselves / the pointer: not moved
SPARE = 1 << 30                                      # keep 1 GB free on the new drive


def movable():
    """'' when this copy can move its files, else why not (shown in Settings)."""
    if not paths.BASE:
        return 'This copy runs from its source folder; its files stay beside the code.'
    return ''


def current():
    return paths.HOME


def target_for(folder):
    """The folder the files go in: an "Angel Engine" folder inside the chosen one (so picking D:\\ does not spill into it)."""
    folder = os.path.abspath(folder)
    return folder if os.path.basename(folder) == NAME else os.path.join(folder, NAME)


def free_bytes(path):
    p = os.path.abspath(path)
    while p and not os.path.isdir(p):
        parent = os.path.dirname(p)
        if parent == p:
            return 0
        p = parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return 0


def _entries(home):
    try:
        return [n for n in os.listdir(home) if n not in SKIP]
    except OSError:
        return []


def used_bytes(home=None):
    total = 0
    home = home or paths.HOME
    for n in _entries(home):
        for root, _dirs, files in os.walk(os.path.join(home, n)):
            for f in files:
                try:
                    total += os.lstat(os.path.join(root, f)).st_size
                except OSError:
                    pass
    return total


def _ours(home):
    return any(os.path.isdir(os.path.join(home, n)) for n in ('data', 'models', 'characters'))


def check(new_home):
    """'' if the files can go to new_home, else why not."""
    why = movable()
    if why:
        return why
    old = os.path.realpath(paths.HOME)
    new = os.path.realpath(new_home)
    if new == old:
        return 'Her files are already there.'
    if new.startswith(old + os.sep) or old.startswith(new + os.sep):
        return 'Pick a folder outside the one her files are in now.'
    if os.path.isdir(new) and _entries(new) and not _ours(new):
        return 'That folder already has other files in it: pick an empty one.'
    parent = os.path.dirname(new)
    if not os.path.isdir(parent) or not os.access(parent, os.W_OK):
        return 'Angel Engine cannot write there.'
    if not (os.path.isdir(new) and _ours(new)) and free_bytes(new) < used_bytes() + SPARE:
        return 'Not enough free space there (%.1f GB needed).' % ((used_bytes() + SPARE) / 1e9)
    return ''


def _write_place(home, cleanup):
    """The pointer in the standard folder: place.json (the app) and place.txt (one line, for the Windows uninstaller)."""
    base = paths.BASE
    os.makedirs(base, exist_ok=True)
    if os.path.realpath(home) == os.path.realpath(base) and not cleanup:
        for n in ('place.json', 'place.txt'):
            try:
                os.remove(os.path.join(base, n))
            except OSError:
                pass
        return
    with open(os.path.join(base, 'place.json'), 'w', encoding='utf-8') as f:
        json.dump({'home': home, 'cleanup': cleanup}, f, ensure_ascii=False, indent=1)
    with open(os.path.join(base, 'place.txt'), 'w', encoding='utf-8-sig') as f:
        f.write(home + '\n')


def move(new_home, progress=None):
    """Copy (or, on a Mac on the same disk, rename) every file to new_home, then point the app there. progress(done, total) in
    bytes. Returns '' or the error. The app must restart afterwards (modules keep the old paths)."""
    why = check(new_home)
    if why:
        return why
    old = paths.HOME
    os.makedirs(new_home, exist_ok=True)
    if _ours(new_home):                                            # her files are already there (an earlier move): use them as they are
        _write_place(new_home, [])
        return ''
    names = _entries(old)
    same_disk = sys.platform == 'darwin' and os.stat(old).st_dev == os.stat(new_home).st_dev
    try:
        if same_disk:
            for n in names:
                os.rename(os.path.join(old, n), os.path.join(new_home, n))
            cleanup = []
        else:
            total, done = used_bytes(old) or 1, 0
            for n in names:
                src = os.path.join(old, n)
                if os.path.isdir(src):
                    for root, dirs, files in os.walk(src):
                        dst = os.path.join(new_home, os.path.relpath(root, old))
                        os.makedirs(dst, exist_ok=True)
                        for f in files:
                            s = os.path.join(root, f)
                            if os.path.islink(s):
                                continue
                            shutil.copy2(s, os.path.join(dst, f))
                            done += os.path.getsize(s)
                            if progress:
                                progress(done, total)
                else:
                    shutil.copy2(src, os.path.join(new_home, n))
                    done += os.path.getsize(src)
            cleanup = [os.path.join(old, n) for n in names]
    except OSError as err:
        return 'Could not move her files: %s' % err
    _write_place(new_home, cleanup)
    return ''


def _wait_for(pid, seconds=30.0):
    """Until the process pid has ended (the copy of the app that moved the files and is closing), at most `seconds`."""
    import time
    end = time.monotonic() + seconds
    if os.name == 'nt':
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x00100000, False, pid)                  # SYNCHRONIZE (os.kill(pid, 0) would END it on Windows)
        if h:
            k.WaitForSingleObject(h, int(seconds * 1000))
            k.CloseHandle(h)
        return
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.2)


def clean_up():
    """At start, before anything opens them: delete the old copy a finished move left behind (kept in place.json until done)."""
    pid = os.environ.pop('ANGEL_WAIT_PID', '')
    if pid.isdigit():
        _wait_for(int(pid))
    if not paths.BASE:
        return
    p = os.path.join(paths.BASE, 'place.json')
    try:
        with open(p, encoding='utf-8') as f:
            place = json.load(f)
    except (OSError, ValueError):
        return
    left = []
    for path in place.get('cleanup') or []:
        if os.path.basename(path) not in ('data', 'models', 'characters', 'logs') or os.path.realpath(path).startswith(
                os.path.realpath(paths.HOME) + os.sep):
            continue                                              # (only the files' own folders, never the new copy)
        shutil.rmtree(path, ignore_errors=True)
        if os.path.exists(path):
            left.append(path)
    place['cleanup'] = left
    if os.path.realpath(place.get('home', '')) == os.path.realpath(paths.BASE) and not left:
        _write_place(paths.BASE, [])
        return
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(place, f, ensure_ascii=False, indent=1)


def restart():
    """Start a fresh copy of the app (the same program and arguments); the caller then closes this one."""
    env = dict(os.environ, ANGEL_WAIT_PID=str(os.getpid()))        # (it waits for this one to close before it starts)
    subprocess.Popen([sys.executable] + sys.argv, cwd=os.getcwd(), close_fds=True, env=env)


def move_async(new_home, progress, done):
    """move() on a helper thread; done(error or '') is called from that thread."""
    threading.Thread(target=lambda: done(move(new_home, progress)), name='move-files', daemon=True).start()
