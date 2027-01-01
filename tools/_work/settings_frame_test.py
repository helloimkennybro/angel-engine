"""Settings builds every section's rows each frame. On a Windows PC with an NVIDIA card (the GPU installer) v1.1.0 ran
nvidia-smi 12 times per frame from those rows (the CUDA brain pack checks the driver): ~1 s per click on a real laptop
(2027-01-01). Simulated here with a 250 ms nvidia-smi: it must run at most once, and later frames must be quick."""
import sys, time, types
sys.path.insert(0, '.')
from engine.llm import platform as pl
from engine.pkgmgr import models
calls = {'smi': 0}


def slow():
    calls['smi'] += 1
    time.sleep(0.25)
    return ('NVIDIA GeForce RTX 3050 Laptop GPU', 581.57)


pl._nvidia_driver, pl._DRIVER, pl._ACCEL = slow, None, 'cuda'
models.here, models.BUILD, models.accel = (lambda: 'windows'), 'gpu', (lambda: 'cuda')
from engine.app import ui
U = object.__new__(ui.AssistantUI)
U.section, U.settings, U.confirm_until, U.info = 'Appearance', {}, 0, {'voice': 'vulkan'}
U.mic = types.SimpleNamespace(name='')
U.win = types.SimpleNamespace(llm=types.SimpleNamespace(config={'provider': 'local', 'repo_id': 'Qwen/Qwen3-8B-GGUF'}))
U._vneed = (time.time() + 1e9, (0, False))
U._rows()
worst = 0.0
for _ in range(30):
    t = time.perf_counter()
    U._rows()
    worst = max(worst, time.perf_counter() - t)
ok = [('nvidia-smi ran at most once (%d)' % calls['smi'], calls['smi'] <= 1),
      ('later frames under 20 ms (worst %.1f ms)' % (worst * 1000), worst < 0.02)]
for name, good in ok:
    print('PASS' if good else 'FAIL', name)
print('%d/%d passed' % (sum(g for _n, g in ok), len(ok)))
sys.exit(0 if all(g for _n, g in ok) else 1)
