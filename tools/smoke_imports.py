"""Import every module named on the command line; print what failed (as a GitHub annotation on Actions) and exit 1 if any did.
    python tools/smoke_imports.py numpy PIL arcade ...        (run with the Python being tested)"""
import sys

bad = []
for name in sys.argv[1:]:
    try:
        __import__(name)
    except Exception as exc:                           # (a missing module, a wrong binary, a failing import-time check)
        bad.append('%s: %s: %s' % (name, type(exc).__name__, str(exc)[:200]))
if bad:
    import os
    text = ' | '.join(bad)
    print(text)
    if os.environ.get('GITHUB_ACTIONS'):
        print('::error title=import smoke test failed::' + text[:1800].replace('%', '%25').replace('\n', '%0A'))
    sys.exit(1)
print('imports ok:', ', '.join(sys.argv[1:]))
