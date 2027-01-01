"""Runtime hardware and backend capability detection."""

import os
import platform as host_platform
import shutil
import subprocess
import sys
import importlib.util


VOICE_RESERVE_GB = 5.0
SYSTEM_RESERVE_GB = 2.0


def _ram():
    try:
        import psutil
        mem = psutil.virtual_memory()
        return mem.total / 1024 ** 3, mem.available / 1024 ** 3
    except ImportError:
        pass
    if host_platform.system() == 'Linux':
        values = {}
        try:
            with open('/proc/meminfo', encoding='ascii') as f:
                for line in f:
                    k, v = line.split(':', 1)
                    if k in ('MemTotal', 'MemAvailable'):
                        values[k] = int(v.strip().split()[0]) / 1024 ** 2
            if values:
                return values.get('MemTotal', 0), values.get('MemAvailable', 0)
        except (OSError, ValueError):
            pass
    return 0.0, 0.0


def total_ram_gb():
    """The memory this computer has, in GB (0.0 when it cannot be read). No package needed."""
    total = _ram()[0]
    if total:
        return total
    if host_platform.system() == 'Windows':
        try:
            import ctypes
            kb = ctypes.c_ulonglong(0)
            if ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kb)) and kb.value:
                return kb.value / 1024 ** 2
        except (OSError, AttributeError):
            pass
        from . import memory
        return memory.os_total_gb()
    try:
        return os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 1024 ** 3
    except (ValueError, OSError, AttributeError):
        return 0.0


def _mac_cpu():
    try:
        result = subprocess.run(['sysctl', '-n', 'machdep.cpu.brand_string'], capture_output=True,
                                text=True, timeout=1, check=False)
        return result.stdout.strip() if result.returncode == 0 else ''
    except (OSError, subprocess.SubprocessError):
        return ''


def _nvidia():
    try:
        import torch
        if torch.cuda.is_available():
            return True, torch.cuda.get_device_name(0)
    except ImportError:
        pass
    binary = shutil.which('nvidia-smi')
    if binary:
        try:
            result = subprocess.run([binary, '--query-gpu=name', '--format=csv,noheader'],
                                    capture_output=True, text=True, timeout=2, check=False)
            if result.returncode == 0 and result.stdout.strip():
                return True, result.stdout.splitlines()[0].strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return False, ''


_ACCEL = None
SOFTWARE_ADAPTERS = ('microsoft basic display', 'microsoft basic render', 'remote display', 'hyper-v', 'parsec', 'citrix',
                     'vmware svga', 'virtualbox', 'llvmpipe', 'meta virtual monitor', 'idd')


def display_adapters():
    """The names of this PC's display adapters (Windows: EnumDisplayDevices, no subprocess; elsewhere [])."""
    if host_platform.system() != 'Windows':
        return []
    import ctypes
    from ctypes import wintypes

    class DISPLAY_DEVICEW(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('DeviceName', wintypes.WCHAR * 32), ('DeviceString', wintypes.WCHAR * 128),
                    ('StateFlags', wintypes.DWORD), ('DeviceID', wintypes.WCHAR * 128), ('DeviceKey', wintypes.WCHAR * 128)]
    names, i = [], 0
    try:
        while i < 32:
            d = DISPLAY_DEVICEW()
            d.cb = ctypes.sizeof(d)
            if not ctypes.windll.user32.EnumDisplayDevicesW(None, i, ctypes.byref(d), 0):
                break
            if d.DeviceString and d.DeviceString not in names:
                names.append(d.DeviceString)
            i += 1
    except (OSError, AttributeError):
        pass
    return names


_DRIVER = None


def nvidia_driver():
    """(card name, driver version as a float like 581.57) from nvidia-smi, or ('', 0.0) without an NVIDIA card. No torch import.
    Asked once per run: nvidia-smi takes a few hundred ms on Windows, and the Settings rows asked for it several times a frame
    (clicks lagged ~1 s on an NVIDIA laptop in v1.1.0, 2027-01-01)."""
    global _DRIVER
    if _DRIVER is None:
        _DRIVER = _nvidia_driver()
    return _DRIVER


def _nvidia_driver():
    binary = shutil.which('nvidia-smi')
    if not binary and host_platform.system() == 'Windows':
        guess = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'nvidia-smi.exe')
        binary = guess if os.path.isfile(guess) else None
    if not binary:
        return '', 0.0
    try:
        kw = {'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0)} if os.name == 'nt' else {}
        r = subprocess.run([binary, '--query-gpu=name,driver_version', '--format=csv,noheader'], capture_output=True, text=True,
                           timeout=4, check=False, **kw)
        if r.returncode == 0 and r.stdout.strip():
            name, _, ver = r.stdout.splitlines()[0].rpartition(',')
            try:
                major, _, minor = ver.strip().partition('.')
                return name.strip(), float('%s.%s' % (int(major), minor or 0))
            except ValueError:
                return name.strip(), 0.0
    except (OSError, subprocess.SubprocessError):
        pass
    return '', 0.0


def accel():
    """'metal' | 'cuda' | 'gpu' (another real graphics card: llama.cpp's Vulkan build) | 'cpu' (none: OpenVINO on the processor)."""
    global _ACCEL
    if _ACCEL is None:
        system = host_platform.system()
        if system == 'Darwin':
            _ACCEL = 'metal' if host_platform.machine().lower() in ('arm64', 'aarch64') else 'cpu'
        elif nvidia_driver()[0]:
            _ACCEL = 'cuda'
        elif system == 'Windows':
            real = [n for n in display_adapters() if not any(k in n.lower() for k in SOFTWARE_ADAPTERS)]
            _ACCEL = 'gpu' if real else 'cpu'
        else:
            _ACCEL = 'gpu' if os.path.exists('/dev/dri/renderD128') else 'cpu'
    return _ACCEL


def add_runtime(name):
    """Put a runtime the app downloads (models/engine/runtime/<name>: OpenVINO GenAI, unpacked from its wheels) on the import path,
    once it is fully unpacked. True when it is there."""
    from engine import paths
    d = os.path.join(paths.MODELS, 'runtime', name)
    if not os.path.isfile(os.path.join(d, 'READY')):
        return False
    if d not in sys.path:
        sys.path.append(d)                           # (after the app's own packages: one that is installed wins)
        importlib.invalidate_caches()
    return True


def _available(module):
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def detect():
    system = host_platform.system()
    os_name = {'Darwin': 'macOS', 'Windows': 'Windows', 'Linux': 'Linux'}.get(system, system)
    arch = host_platform.machine().lower()
    total, free = _ram()
    total = total or total_ram_gb()
    try:
        from . import memory
        free = memory.reclaimable_gb() or free
    except Exception:
        pass
    apple_silicon = system == 'Darwin' and arch in ('arm64', 'aarch64')
    cpu_name = _mac_cpu() if system == 'Darwin' else host_platform.processor()
    if apple_silicon:
        gpu_name, gpu_kind = cpu_name or 'Apple Silicon', 'metal'
    else:
        nvidia, name = _nvidia()
        if nvidia:
            gpu_name, gpu_kind = name, 'cuda'
        elif system == 'Darwin':
            try:
                import torch
                mps = torch.backends.mps.is_available()
            except (ImportError, AttributeError):
                mps = False
            gpu_name, gpu_kind = ('Apple GPU', 'mps') if mps else ('CPU only', 'cpu')
        else:
            gpu_kind = 'other' if accel() == 'gpu' else 'cpu'
            real = [n for n in display_adapters() if not any(k in n.lower() for k in SOFTWARE_ADAPTERS)]
            gpu_name = (real[0] if real else 'AMD/Intel or integrated GPU') if gpu_kind == 'other' else 'CPU only'

    # What this computer can hold: its memory minus the system and the voice model. Free memory *right now* is not part
    # of it (it dips while the voice loads and never says what the machine can do); loaders check that themselves.
    budget = max(0.0, total - VOICE_RESERVE_GB - SYSTEM_RESERVE_GB)
    if total <= 0:
        recommended = 'unknown'
    elif budget < 1:
        recommended = 'under 1B (or API)'
    elif budget < 2:
        recommended = 'up to 1B'
    elif budget < 4:
        recommended = 'up to 3B'
    elif budget < 8:
        recommended = 'up to 7B'
    else:
        recommended = '7B+'

    add_runtime('openvino')                          # (a downloaded OpenVINO counts: engine/model_packs.json "openvino-runtime")
    available = {
        'mlx': apple_silicon and _available('mlx_lm'),
        'lowbit': apple_silicon and _available('mlx_lm') and _available('mlx'),
        'llamacpp_python': _available('llama_cpp'),
        'llamacpp_server': any(os.path.isfile(os.path.join(root, name)) for root in (
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                         'runtime', 'llama.cpp'),
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                         'runtime', 'llama.cpp', 'build', 'bin'),
        ) for name in ('llama-server', 'llama-server.exe')),
        'openvino': _available('openvino_genai'),
        'rapidmlx': apple_silicon and bool(shutil.which('rapid-mlx') or _available('rapid_mlx')),
        'transformers': _available('transformers') and _available('torch'),
        'openai_compat': _available('requests'),
        'anthropic': _available('requests'),
        'gemini': _available('requests'),
    }
    return {
        'os': os_name, 'system': system, 'arch': arch, 'cpu': cpu_name or 'CPU',
        'gpu': gpu_name, 'gpu_kind': gpu_kind, 'ram_total_gb': total,
        'ram_free_gb': free, 'voice_reserve_gb': VOICE_RESERVE_GB,
        'model_budget_gb': budget, 'recommended_model_size': recommended,
        'backends': available,
    }


def summary(info=None):
    info = info or detect()
    ram = f"{info['ram_total_gb']:.0f} GB" if info['ram_total_gb'] else 'RAM unknown'
    accel = {'metal': 'MLX/Metal', 'cuda': 'CUDA', 'mps': 'MPS',
             'other': info['gpu'], 'cpu': 'CPU only'}[info['gpu_kind']]
    viable = []
    if info['backends']['mlx']:
        viable.append('MLX')
    if info['backends']['lowbit']:
        viable.append('Bonsai Low-bit')
    if info['backends'].get('openvino'):
        viable.append('OpenVINO')
    if info['backends']['llamacpp_python'] or info['backends']['llamacpp_server']:
        viable.append('llama.cpp')
    if info['backends']['transformers']:
        viable.append('Transformers')
    if info['backends']['openai_compat']:
        viable.append('API')
    return f"{info['os']} · {info['cpu']} · {ram} · {accel} available" + (
        f" · {', '.join(viable)}" if viable else '')

