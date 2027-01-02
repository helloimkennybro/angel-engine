"""Ask the operating system for a file (a background picture, a song) without freezing the window.
The dialog runs on a helper thread; the answer is picked up by the window's update loop (drain())."""
import os
import queue
import subprocess
import sys
import threading

_answers = queue.Queue()
_busy = False

KINDS = {'image': (('public.image',), ('png', 'jpg', 'jpeg', 'webp', 'bmp')),
         'audio': (('public.audio',), ('mp3', 'ogg', 'wav', 'flac', 'm4a')),
         'zip': (('public.zip-archive',), ('zip',))}


def pick_file(kind, prompt, done):
    """done(path or None) is called from drain(). One dialog at a time."""
    global _busy
    if _busy:
        return False
    _busy = True
    utis, exts = KINDS[kind]

    def work():
        global _busy
        path = None
        try:
            if sys.platform == 'darwin':
                types = ', '.join('"%s"' % u for u in utis)
                script = 'POSIX path of (choose file with prompt "%s" of type {%s})' % (prompt, types)
                out = subprocess.run(['osascript', '-e', script], capture_output=True, text=True, timeout=900)
                path = out.stdout.strip() or None
            else:
                import tkinter
                from tkinter import filedialog
                root = tkinter.Tk()
                root.withdraw()
                path = filedialog.askopenfilename(title=prompt, filetypes=[(kind, ' '.join('*.' + e for e in exts))]) or None
                root.destroy()
        except Exception:
            path = None
        _busy = False
        _answers.put((done, path if path and os.path.isfile(path) else None))

    threading.Thread(target=work, daemon=True).start()
    return True


def pick_folder(prompt, done):
    """done(folder or None) is called from drain(). One dialog at a time."""
    global _busy
    if _busy:
        return False
    _busy = True

    def work():
        global _busy
        path = None
        try:
            if sys.platform == 'darwin':
                out = subprocess.run(['osascript', '-e', 'POSIX path of (choose folder with prompt "%s")' % prompt],
                                     capture_output=True, text=True, timeout=900)
                path = out.stdout.strip() or None
            else:
                import tkinter
                from tkinter import filedialog
                root = tkinter.Tk()
                root.withdraw()
                path = filedialog.askdirectory(title=prompt, mustexist=True) or None
                root.destroy()
        except Exception:
            path = None
        _busy = False
        _answers.put((done, os.path.normpath(path) if path and os.path.isdir(path) else None))

    threading.Thread(target=work, daemon=True).start()
    return True


def later(fn, value):
    """Run fn(value) on the window's thread at its next update (from a helper thread)."""
    _answers.put((fn, value))


def drain():
    """Run the callbacks of finished dialogs (call from the window's update)."""
    while True:
        try:
            done, path = _answers.get_nowait()
        except queue.Empty:
            return
        done(path)
