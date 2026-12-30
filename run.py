"""Start the app:  python3 run.py [--character <id>] [--no-voice]   (characters/<id>/, default yuuka)"""
import sys

from engine.app import timeline       # first import: t+0 of the launch timeline (ANGEL_TIMELINE=1)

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
