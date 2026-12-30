"""The touch logic's own process (touch.py: TouchLogic), so its work and timers never share the render loop.

    python touch_worker.py [seed]      started by touch.Touch(process=True); JSON lines on stdin / stdout

Events come in with the app's time.monotonic() (system-wide on macOS and Windows), so a late delivery still lands
at the right moment; between events the clock ticks every TICK s for the grace, holds, heat and lines. Only the
standard library and the engine's touch module are imported: it starts in a few tens of ms.
"""
import json
import os
import queue
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))   # the project root
from engine import pack  # noqa: E402
from engine.behavior import touch  # noqa: E402
from engine.behavior.touch import TouchLogic  # noqa: E402

TICK = 0.01


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] else None
    touch.configure(pack.current())                  # the app's character (CHARACTER in the environment)
    logic = TouchLogic(seed, now=time.monotonic())
    inbox = queue.Queue()

    def read():
        for line in sys.stdin:
            inbox.put(line)
        inbox.put(None)                              # the app closed the pipe

    threading.Thread(target=read, daemon=True).start()
    while True:
        try:
            line = inbox.get(timeout=TICK)
        except queue.Empty:
            line = ''
        while line is not None:
            if line.strip():
                ev = json.loads(line)
                if ev[0] == 'quit':
                    return
                try:
                    logic.handle(ev)
                except Exception as e:               # a bad event is reported, never takes touch down
                    print('touch worker: %r on %r' % (e, ev), file=sys.stderr, flush=True)
            try:
                line = inbox.get_nowait()
            except queue.Empty:
                break
        if line is None:
            return
        logic.tick(time.monotonic())
        out = logic.take()
        if out:
            sys.stdout.write(json.dumps(out) + '\n')
            sys.stdout.flush()


if __name__ == '__main__':
    main()
