"""One-shot voice-server startup profile (same launch pattern as engine/voice/voice_worker.py).

Run ONLY as: OMP_NUM_THREADS=1 taskpolicy -b nice -n 20 python voice_ready_profile.py <label>
Starts voice_server once, waits for its ready line, sends quit; no audio playback.
"""
import json
import os
import subprocess
import sys
import time

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(GAME, 'engine', 'voice', 'voice_server.py')
LABEL = sys.argv[1] if len(sys.argv) > 1 else 'run'
LOG = os.path.join(HERE, f'voice_ready_profile_{LABEL}.log')
OUT = os.path.join(HERE, f'voice_ready_profile_{LABEL}.json')

env = dict(os.environ)
env.setdefault('CHARACTER', 'yuuka_pajama')
with open(LOG, 'w', encoding='utf-8') as log:
    started = time.perf_counter()
    proc = subprocess.Popen(
        [sys.executable, SERVER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=log, text=True, encoding='utf-8', bufsize=1, cwd=GAME, env=env)
    ready = None
    ready_wall = None
    lines = []
    try:
        while True:
            line = proc.stdout.readline()
            if not line:
                break
            lines.append(line.rstrip('\n'))
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get('op') == 'ready':
                ready = msg
                ready_wall = time.perf_counter() - started
                break
        if ready is not None:
            try:
                proc.stdin.write(json.dumps({'op': 'quit'}) + '\n')
                proc.stdin.flush()
            except (BrokenPipeError, OSError):
                pass
        try:
            code = proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            code = proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    wall = time.perf_counter() - started

summary = {
    'label': LABEL,
    'ready': ready,
    'ready_wall_seconds': round(ready_wall, 3) if ready_wall is not None else None,
    'exit_code': code,
    'total_wall_seconds': round(wall, 3),
    'protocol_lines': lines,
    'stderr_tail': open(LOG, encoding='utf-8', errors='replace').read()[-2000:],
}
with open(OUT, 'w', encoding='utf-8') as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)
print(json.dumps(summary, ensure_ascii=False, indent=2))
