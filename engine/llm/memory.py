"""Memory facts the app can trust.

psutil's "available" on macOS is free + inactive only. It misses speculative and purgeable pages (file cache the system
drops on demand) and it dips while the voice model is still being loaded, so a fixed "needs 4.5 GB available" test
refused the 2 GB brain on a 16 GB Mac with every browser tab closed. These helpers count what the system can really
hand over, and wait a little for a load in progress to settle before anyone says no."""
import platform
import subprocess
import time

GB = 1024 ** 3


def _vm_stat():
    out = subprocess.run(['vm_stat'], capture_output=True, text=True, timeout=2).stdout
    page, pages = 4096, {}
    for line in out.splitlines():
        if 'page size of' in line:
            page = int(line.split('page size of')[1].split()[0])
        elif ':' in line:
            key, value = line.split(':', 1)
            try:
                pages[key.strip()] = int(value.strip().rstrip('.'))
            except ValueError:
                pass
    return page, pages


def reclaimable_gb():
    """GB the system can give to a new allocation right now (no swapping needed)."""
    try:
        if platform.system() == 'Darwin':
            page, p = _vm_stat()
            n = (p.get('Pages free', 0) + p.get('Pages inactive', 0) + p.get('Pages speculative', 0)
                 + p.get('Pages purgeable', 0))
            return n * page / GB
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    try:
        import psutil
        return psutil.virtual_memory().available / GB
    except ImportError:
        pass
    return _os_available_gb()


def _windows_status():
    import ctypes

    class _Mem(ctypes.Structure):
        _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong), ('total_phys', ctypes.c_ulonglong),
                    ('avail_phys', ctypes.c_ulonglong), ('total_page', ctypes.c_ulonglong), ('avail_page', ctypes.c_ulonglong),
                    ('total_virt', ctypes.c_ulonglong), ('avail_virt', ctypes.c_ulonglong), ('avail_ext', ctypes.c_ulonglong)]
    m = _Mem()
    m.length = ctypes.sizeof(_Mem)
    return m if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)) else None


def os_total_gb():
    """All the memory Windows can use, in GB (0.0 when it cannot be read)."""
    try:
        m = _windows_status()
        return m.total_phys / GB if m else 0.0
    except (OSError, AttributeError):
        return 0.0


def _os_available_gb():
    """Available memory straight from the OS when psutil is not installed (Windows: GlobalMemoryStatusEx; Linux: /proc/meminfo).
    A failed read says 64 GB (never block a load on a guess): the allocation itself fails loudly if there really is no room."""
    try:
        if platform.system() == 'Windows':
            m = _windows_status()
            if m:
                return m.avail_phys / GB
        elif platform.system() == 'Linux':
            with open('/proc/meminfo', encoding='utf-8') as f:
                for line in f:
                    if line.startswith('MemAvailable:'):
                        return int(line.split()[1]) * 1024 / GB
    except (OSError, ValueError, AttributeError):
        pass
    return 64.0


def free_percent():
    """The system's own memory-pressure gauge (macOS, as Activity Monitor): 100 = plenty free, low = under pressure.
    None where it can't be read."""
    if platform.system() == 'Darwin':
        try:
            return int(subprocess.run(['sysctl', '-n', 'kern.memorystatus_level'], capture_output=True, text=True,
                                      timeout=2).stdout.strip())
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
    return None


def wait_for(need_gb, timeout=30.0, on_wait=None):
    """Wait (up to timeout) until need_gb is reclaimable; True when it is. on_wait(reclaimable_gb) is called once a
    second while waiting (a load in another process is still taking its memory)."""
    end = time.monotonic() + timeout
    free = reclaimable_gb()
    while free < need_gb and time.monotonic() < end:
        if on_wait:
            on_wait(free)
        time.sleep(1.0)
        free = reclaimable_gb()
    return free >= need_gb


def roomy_enough(need_gb, free_gb):
    """Is going ahead safe even though free_gb < need_gb? macOS compresses and swaps instead of failing, so unless the
    system itself reports pressure (under 20 % free) and the shortfall is large, a load can go on."""
    if free_gb >= need_gb * 0.7:
        return True
    pct = free_percent()
    return pct is not None and pct >= 20
