"""Runtime hardware and backend capability detection."""

import os
import platform as host_platform
import shutil
import subprocess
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
            gpu_name = 'AMD/Intel or integrated GPU' if arch else 'CPU only'
            gpu_kind = 'other' if gpu_name != 'CPU only' else 'cpu'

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
    if info['backends']['llamacpp_python'] or info['backends']['llamacpp_server']:
        viable.append('llama.cpp')
    if info['backends']['transformers']:
        viable.append('Transformers')
    if info['backends']['openai_compat']:
        viable.append('API')
    return f"{info['os']} · {info['cpu']} · {ram} · {accel} available" + (
        f" · {', '.join(viable)}" if viable else '')

