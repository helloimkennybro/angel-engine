"""Eco mode: the cheaper way to run Angel Engine on a computer with little memory or a weak processor.

Settings > Advanced > Eco mode is Auto / On / Off (settings.json 'eco'). Auto turns it on when this computer is on the budget side
(see `budget_reasons`). Nothing here is ever required for correctness: eco only trades speed and polish for lower load.

What it changes (every number is a constant below, so a packager or a user can tune it):
  frame rate         capped at ECO_FPS
  glass panels       off (flat translucent panels instead: the blur and refraction need a GPU pass and video memory)
  subtitle engine    the small CPU translator only (never the MLX one, which keeps 380 MB resident)
  brain              a smaller context window and the shorter prefill chunks
  idle unloading     the translator and other idle models are let go sooner
"""
import os

ECO_FPS = 30
ECO_CONTEXT = 2048
ECO_PREFILL_STEP = 128
ECO_IDLE_UNLOAD_S = 45.0

LOW_RAM_GB = 12.0                # less than this much memory is a budget machine (an 8 GB MacBook Air, a 8 GB laptop ...)
LOW_CORES = 4                    # this few processor cores or fewer too

MODES = ('auto', 'on', 'off')

_profile = {}


def profile():
    """What this computer is (cached): memory in GB, processor cores, the GPU kind, the operating system."""
    if _profile:
        return _profile
    ram, kind, system = 0.0, 'cpu', ''
    try:
        from engine.llm.platform import detect
        d = detect()
        ram = float(d.get('ram_total_gb') or d.get('total_ram_gb') or 0.0) if isinstance(d, dict) else float(getattr(d, 'ram_total_gb', 0) or 0)
        kind = (d.get('gpu_kind') if isinstance(d, dict) else getattr(d, 'gpu_kind', '')) or 'cpu'
        system = (d.get('os') if isinstance(d, dict) else getattr(d, 'os', '')) or ''
    except Exception:
        pass
    if ram <= 0:
        try:
            ram = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 1024 ** 3
        except (ValueError, OSError, AttributeError):
            ram = 0.0
    _profile.update(ram=round(ram, 1), cores=os.cpu_count() or 1, gpu=kind, system=system)
    return _profile


def budget_reasons(p=None):
    """Why this computer counts as budget (an empty list: it does not)."""
    p = p or profile()
    why = []
    if 0 < p['ram'] < LOW_RAM_GB:
        why.append('%.0f GB of memory' % p['ram'])
    if p['cores'] <= LOW_CORES:
        why.append('%d processor cores' % p['cores'])
    if p['gpu'] in ('cpu', 'other'):
        why.append('no dedicated or Apple GPU')
    return why


def mode(settings):
    value = (settings or {}).get('eco', 'auto')
    return value if value in MODES else 'auto'


def active(settings):
    """True when eco mode is on for these settings (On, or Auto on a budget computer)."""
    if os.environ.get('ANGEL_ECO') in ('0', '1'):
        return os.environ['ANGEL_ECO'] == '1'
    m = mode(settings)
    return m == 'on' or (m == 'auto' and bool(budget_reasons()))


def describe(settings):
    """One line for Settings: what mode it is in and why."""
    m = mode(settings)
    why = budget_reasons()
    if m == 'on':
        return 'On (you turned it on)'
    if m == 'off':
        return 'Off' + ('  (this computer: ' + ', '.join(why) + ')' if why else '')
    return 'Auto: on (' + ', '.join(why) + ')' if why else 'Auto: off (this computer is fast enough)'


def next_mode(settings):
    return MODES[(MODES.index(mode(settings)) + 1) % len(MODES)]


def cap_fps(fps, settings):
    return min(int(fps), ECO_FPS) if active(settings) else int(fps)
