"""Start the app:  python3 run.py [--character <id>] [--no-voice]   (characters/<id>/, default yuuka)"""
import os
import sys

if sys.stdin is None:                          # a windowed program has no input either: read as an empty one (not a crash at .isatty())
    sys.stdin = open(os.devnull, 'r', encoding='utf-8')
if sys.stdout is None or sys.stderr is None:   # a windowed program with no output (Windows AngelEngine.exe): print() goes nowhere,
    _null = open(os.devnull, 'w', encoding='utf-8')          # and the helpers it starts (voice, touch) inherit the same, not a broken pipe
    sys.stdout, sys.stderr = sys.stdout or _null, sys.stderr or _null
    if os.name == 'nt':
        import ctypes, msvcrt
        for _which in (-11, -12):                             # STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
            ctypes.windll.kernel32.SetStdHandle(_which, msvcrt.get_osfhandle(_null.fileno()))

from engine.app import timeline       # first import: t+0 of the launch timeline (ANGEL_TIMELINE=1)

from engine.app import home_place
home_place.clean_up()                 # a finished move of her files: the old copy goes now, before anything opens it

from engine.app import seed
seed.seed_home()                      # a packaged app: the characters' definitions go to the user's own folder (once; nothing is overwritten)

if '--no-assets' in sys.argv:         # skip the check for files a character's json says to download
    sys.argv.remove('--no-assets')
else:
    from asset_downloader import ensure_for_launch
    ensure_for_launch()               # asks, then downloads what the character about to start is missing

from engine.app.main import main

if __name__ == '__main__':
    main()
