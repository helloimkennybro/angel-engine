"""Where the app is allowed to write.

The rule of the editors (Studio, Settings): they change DATA, never the engine. Every write an editor makes goes through
here, and only these are accepted:
  * a path inside  characters/<id>/  or  data/  (not the engine folder, not tools, not the project root)
  * with an extension that is plain data (json, text, csv, an audio file, an image)
Anything else (a .py file, a path that climbs out with .., a file in engine/) raises PermissionError and nothing is
written. The engine's own caches (models, repacked weights) are written by the engine itself, not through here."""
import os
import shutil

from engine import paths

DATA_EXT = {'.json', '.txt', '.csv', '.md', '.ogg', '.mp3', '.wav', '.flac', '.m4a', '.png', '.jpg', '.jpeg', '.webp',
            '.bak', '.tmp'}
ROOTS = (paths.CHARACTERS, paths.DATA)


def check(path):
    """The absolute path if an editor may write it, else PermissionError."""
    full = os.path.realpath(os.path.abspath(path))
    if not any(full == r or full.startswith(os.path.realpath(r) + os.sep) for r in ROOTS):
        raise PermissionError(f'{path}: editors only write inside characters/ and data/')
    base = full[:-4] if full.endswith('.tmp') else full
    ext = os.path.splitext(base)[1].lower()
    if ext not in DATA_EXT:
        raise PermissionError(f'{path}: "{ext}" is not a data file (editors never write code)')
    return full


def write_text(path, text):
    full = check(path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    tmp = full + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp, full)
    return full


def write_bytes(path, data):
    full = check(path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    tmp = full + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(data)
    os.replace(tmp, full)
    return full


def copy_in(src, dst):
    """Copy a file the user picked into a data folder."""
    full = check(dst)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    shutil.copy2(src, full)
    return full


def remove(path):
    full = check(path)
    if os.path.isfile(full):
        os.remove(full)
        return True
    return False


def prune(folder, stop):
    """Remove `folder` and its parents while they are empty, never `stop` itself or anything outside it."""
    full, top = check_dir(folder), check_dir(stop)
    while full != top and full.startswith(top + os.sep) and os.path.isdir(full) and not os.listdir(full):
        os.rmdir(full)
        full = os.path.dirname(full)


def check_dir(path):
    full = os.path.realpath(os.path.abspath(path))
    if not any(full == r or full.startswith(os.path.realpath(r) + os.sep) for r in ROOTS):
        raise PermissionError(f'{path}: editors only write inside characters/ and data/')
    return full


# ---- soft delete: a removed user file goes to <root>/.trash/ so an undo can bring it back -------------------------------
TRASH = '.trash'


def stash(path, root):
    """Move a file into root/.trash/<same relative path> instead of deleting it. False if there is no such file."""
    full, top = check(path), check_dir(root)
    if not os.path.isfile(full):
        return False
    dst = check(os.path.join(top, TRASH, os.path.relpath(full, top)))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    os.replace(full, dst)
    return True


def unstash(rel, root):
    """Bring root/<rel> back from the trash (never over a file that exists)."""
    top = check_dir(root)
    src, dst = check(os.path.join(top, TRASH, rel)), check(os.path.join(top, rel))
    if not os.path.isfile(src) or os.path.exists(dst):
        return False
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    os.replace(src, dst)
    return True


def empty_trash(root):
    """Forget what was soft-deleted (a new editing session starts with an empty trash)."""
    top = check_dir(os.path.join(root, TRASH))
    if os.path.isdir(top):
        shutil.rmtree(top, ignore_errors=True)
