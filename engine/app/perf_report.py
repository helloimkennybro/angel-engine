"""data/performance.txt: what draws the window and how smooth it is, for a user to send when the app lags.

Written once when the window is up (the graphics chip that draws it, the window size, glass / eco / edge smoothing) and then
rewritten every WRITE_EVERY seconds with the frame times of the last stretch and of the worst one so far. Per frame it only
appends two floats; the file is a few lines, written from the main thread twice a minute.

Windows, GPU version, with an NVIDIA card: if the window is NOT drawn by that card (hybrid laptops draw every app on the built-in
chip unless told otherwise, and no driver profile knows our program), Windows is asked, for this user only, to run our
AngelEngine.exe (the program Python runs inside) on the high-performance GPU (the same setting as Settings > System > Display > Graphics). It takes effect from the
next start; the report says so. Nothing is changed when the user already set a preference for it."""
import os
import platform
import sys
import time

from engine import paths

WRITE_EVERY = 30.0
PREF_KEY = r'Software\Microsoft\DirectX\UserGpuPreferences'


def _pct(xs, p):
    if not xs:
        return 0.0
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * len(xs)))]


class PerfReport:
    def __init__(self, win):
        self.win = win
        self.static = None
        self.dts, self.works = [], []
        self.since = time.perf_counter()
        self.worst = None                            # (p95 frame interval, lines) of the worst stretch so far
        self.path = os.path.join(paths.DATA, 'performance.txt')

    # ------------------------------------------------------------------ once
    def _static(self):
        w = self.win
        lines = ['Angel Engine performance report (send this file with a lag report)', '']
        try:
            from engine.version import VERSION
        except Exception:
            VERSION = '?'
        lines.append('version      %s  (%s build)' % (VERSION, os.environ.get('ANGEL_BUILD', 'mac' if sys.platform == 'darwin' else 'cpu')))
        lines.append('system       %s %s, %s, %d cores' % (platform.system(), platform.release(), platform.machine(), os.cpu_count() or 0))
        renderer = ''
        try:
            info = w.ctx.info
            renderer = str(info.RENDERER)
            ver = '.'.join(str(v) for v in (getattr(w.ctx, 'gl_version', None) or ()))
            lines.append('drawn by     %s  (%s, OpenGL %s)' % (renderer, info.VENDOR, ver or '?'))
        except Exception as ex:
            lines.append('drawn by     unknown (%s)' % type(ex).__name__)
        try:
            from engine.llm.platform import nvidia_driver
            card, drv = nvidia_driver()
            lines.append('NVIDIA card  %s' % ('%s, driver %s' % (card, drv) if card else 'none'))
        except Exception:
            card = ''
        try:
            s = w.ui.settings if w.ui is not None else {}
            from engine import eco
            lines.append('window       %dx%d points, %dx%d pixels, edge smoothing %s' % (
                w.get_size() + w.get_framebuffer_size() + ('%dx' % w.MSAA if w.MSAA else 'off',)))
            lines.append('settings     glass %s, eco %s' % ('on' if s.get('glass', True) else 'off', eco.describe(s) if s else '?'))
        except Exception as ex:
            lines.append('settings     unknown (%s)' % type(ex).__name__)
        lines.append('gpu choice   ' + self._gpu_preference(card, renderer))
        return lines

    def _gpu_preference(self, card, renderer):
        """Windows hybrid laptops: ask for the NVIDIA card to draw our window too (see the module doc). Returns what was done."""
        if os.name != 'nt' or not card:
            return 'not needed'
        if 'nvidia' in renderer.lower():
            return 'the window is on the NVIDIA card'
        if os.environ.get('ANGEL_BUILD') != 'gpu':
            return 'window on %s (the CPU version leaves the choice to Windows)' % (renderer or 'another chip')
        try:
            import winreg
            exe = os.path.abspath(sys.executable)
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, PREF_KEY) as k:
                try:
                    old = winreg.QueryValueEx(k, exe)[0]
                    return 'window on %s; Windows already has a choice for this app (%s): left as it is' % (renderer, old)
                except FileNotFoundError:
                    pass
                winreg.SetValueEx(k, exe, 0, winreg.REG_SZ, 'GpuPreference=2;')
            if self.win.ui is not None:
                self.win.ui.toast('Angel Engine asked Windows to draw it on your NVIDIA card: smoother from the next start.', 7.0)
            return 'window on %s: asked Windows to use the NVIDIA card for it from the next start' % renderer
        except Exception as ex:
            return 'window on %s; could not ask Windows for the NVIDIA card (%s)' % (renderer, type(ex).__name__)

    # ------------------------------------------------------------------ per frame
    def frame(self, dt, work):
        self.dts.append(dt)
        self.works.append(work)
        now = time.perf_counter()
        if now - self.since < WRITE_EVERY:
            return
        self.since = now
        try:
            if self.static is None:
                self.static = self._static()
            stretch = self._stretch(self.dts, self.works)
            if self.worst is None or _pct(self.dts, 0.95) > self.worst[0]:
                self.worst = (_pct(self.dts, 0.95), stretch)
            self.dts, self.works = [], []
            lines = self.static + ['', 'last %d s:' % WRITE_EVERY] + stretch + ['', 'worst %d s so far:' % WRITE_EVERY] + self.worst[1]
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(lines) + '\n')
        except Exception:
            self.dts, self.works = [], []            # a report must never break the app

    @staticmethod
    def _stretch(dts, works):
        n = len(dts)
        secs = sum(dts) or 1.0
        return ['  %d frames, %.0f fps' % (n, n / secs),
                '  time between frames: median %.1f ms, p95 %.1f, worst %.1f; over 33 ms: %d, over 100 ms: %d' % (
                    1000 * _pct(dts, 0.5), 1000 * _pct(dts, 0.95), 1000 * max(dts or [0]),
                    sum(d > 0.033 for d in dts), sum(d > 0.1 for d in dts)),
                '  app work per frame: median %.1f ms, p95 %.1f, worst %.1f' % (
                    1000 * _pct(works, 0.5), 1000 * _pct(works, 0.95), 1000 * max(works or [0]))]
