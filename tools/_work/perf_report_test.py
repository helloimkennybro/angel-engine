"""perf_report's Windows GPU choice with a stand-in registry (runs anywhere): the GPU version on a hybrid laptop asks for the
NVIDIA card once; it leaves a user's own choice alone, never touches the CPU version, and does nothing when the card already draws."""
import os, sys, types
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from engine.app import perf_report as P
store = {}


class Key:
    def __enter__(self): return self
    def __exit__(self, *a): return False


fake = types.SimpleNamespace(HKEY_CURRENT_USER=1, REG_SZ=1, CreateKey=lambda *a: Key(),
                             QueryValueEx=lambda k, n: (store[n], 1) if n in store else (_ for _ in ()).throw(FileNotFoundError()),
                             SetValueEx=lambda k, n, r, t, v: store.__setitem__(n, v))
sys.modules['winreg'] = fake
toasts = []
win = types.SimpleNamespace(ui=types.SimpleNamespace(toast=lambda m, *a: toasts.append(m)))
r = P.PerfReport(win)
ok = []
real = os.name
try:
    os.name = 'nt'
    os.environ['ANGEL_BUILD'] = 'gpu'
    a = r._gpu_preference('NVIDIA GeForce RTX 4060 Laptop GPU', 'Intel(R) UHD Graphics')
    ok.append(('GPU version, window on the built-in chip: asks for the NVIDIA card', store.get(os.path.abspath(sys.executable)) == 'GpuPreference=2;' and 'asked Windows' in a))
    ok.append(('and tells the user once', len(toasts) == 1))
    store[os.path.abspath(sys.executable)] = 'GpuPreference=1;'
    b = r._gpu_preference('NVIDIA GeForce RTX 4060 Laptop GPU', 'Intel(R) UHD Graphics')
    ok.append(("a choice already there is left alone", store[os.path.abspath(sys.executable)] == 'GpuPreference=1;' and 'left as it is' in b))
    store.clear()
    ok.append(('the card already draws: nothing', 'on the NVIDIA card' in r._gpu_preference('NVIDIA RTX', 'NVIDIA GeForce RTX 4060/PCIe/SSE2') and not store))
    os.environ['ANGEL_BUILD'] = 'cpu'
    ok.append(('CPU version: nothing', 'CPU version' in r._gpu_preference('NVIDIA RTX', 'Intel(R) UHD Graphics') and not store))
    ok.append(('no NVIDIA card: nothing', r._gpu_preference('', 'Intel(R) UHD Graphics') == 'not needed' and not store))
finally:
    os.name = real
for n, g in ok:
    print('PASS' if g else 'FAIL', n)
print('%d/%d passed' % (sum(g for _, g in ok), len(ok)))
sys.exit(0 if all(g for _, g in ok) else 1)
