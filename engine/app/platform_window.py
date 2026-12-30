"""The OS-specific parts of the viewer window, in one place: macOS, Windows, and a fallback for anything else.

setup(window, aspect, min_size) after the window is created:
  macOS    title bar made transparent (her room fills the whole window, traffic lights stay) and Cocoa keeps the
           window at `aspect` while it is resized (NSWindow.contentAspectRatio).
  Windows  dark title bar (DWM immersive dark mode; Windows 10 20H1+ / 11, ignored elsewhere) and the window kept
           at `aspect` while it is dragged: the window procedure is subclassed and WM_SIZING's rectangle corrected,
           the same native behaviour as on macOS. A borderless window would lose Windows' own move/resize/snap, so
           the title bar stays.
  other    after a resize the window is set back to `aspect` (one correction per resize; no native hook).
Everything is best-effort: if a call is unavailable the window still works, only without that nicety."""
import ctypes
import sys


def setup(window, aspect=(16, 9), min_size=(640, 360)):
    window.set_minimum_size(*min_size)
    if sys.platform == 'darwin':
        _mac(window, aspect)
        return 'mac'
    if sys.platform == 'win32':
        return 'windows' if _windows(window, aspect) else 'fallback'
    return 'fallback'


_KEEP = []                                                   # (the native callback must outlive setup)


def on_quit(handler):
    """macOS: every quit that goes through Cocoa (Cmd-Q, the Dock's Quit, pyglet's SIGINT / SIGTERM handlers) asks
    handler() first. True: the app closes itself gracefully (Cocoa's terminate is cancelled); False: terminate now.
    Without this Cocoa ended the process straight away: the app's shutdown never ran, the voice server and the touch
    worker were orphaned and the chats were not saved. Elsewhere a no-op (the window's close event covers it)."""
    if sys.platform != 'darwin':
        return
    try:
        from pyglet.libs.darwin.cocoapy import runtime as rt

        def should_terminate(self, cmd, sender):
            try:
                return 0 if handler() else 1                 # NSTerminateCancel / NSTerminateNow
            except Exception:
                return 1
        _KEEP.append(rt.add_method(rt.get_class('_AppDelegate'), 'applicationShouldTerminate:', should_terminate,
                                   b'Q@:@'))
        from pyglet.libs.darwin import cocoapy
        app = cocoapy.ObjCClass('NSApplication').sharedApplication()
        delegate = app.delegate()                            # NSApp caches what its delegate implements when it is
        app.setDelegate_(None)                               # set: set it again, so the new method is seen
        app.setDelegate_(delegate)
    except Exception:
        pass


def fallback_size(width, height, aspect):
    """The aspect-correct size closest to (width, height): the smaller of the two corrections."""
    a = aspect[0] / aspect[1]
    if abs(width / max(height, 1) - a) < 0.01:
        return None
    by_w = (width, round(width / a))
    by_h = (round(height * a), height)
    return by_w if abs(by_w[1] - height) <= abs(by_h[0] - width) else by_h


# ---- macOS ------------------------------------------------------------------------------------------------------

def _mac(window, aspect):
    ns = getattr(window, '_nswindow', None)                  # pyglet's Cocoa NSWindow (absent offscreen)
    if ns is None:
        return
    try:
        # NSFullSizeContentViewWindowMask = 1 << 15: content under the (transparent) title bar
        ns.setTitlebarAppearsTransparent_(True)
        ns.setTitleVisibility_(1)                            # NSWindowTitleHidden
        ns.setStyleMask_(ns.styleMask() | (1 << 15))
        ns.setMovableByWindowBackground_(True)
    except Exception:
        pass
    try:
        from pyglet.libs.darwin.cocoapy import NSMakeSize
        ns.setContentAspectRatio_(NSMakeSize(*aspect))
    except Exception:
        pass


# ---- Windows ----------------------------------------------------------------------------------------------------

WM_SIZING = 0x0214
WMSZ_LEFT, WMSZ_RIGHT, WMSZ_TOP, WMSZ_TOPLEFT, WMSZ_TOPRIGHT, WMSZ_BOTTOM, WMSZ_BOTTOMLEFT, WMSZ_BOTTOMRIGHT = range(1, 9)
GWLP_WNDPROC = -4
DWMWA_USE_IMMERSIVE_DARK_MODE = 20


def _windows(window, aspect):
    hwnd = getattr(window, '_hwnd', None)                    # pyglet's Win32 window handle
    if not hwnd:
        return False
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    try:                                                     # dark title bar
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), DWMWA_USE_IMMERSIVE_DARK_MODE,
                                                   ctypes.byref(on), ctypes.sizeof(on))
    except Exception:
        pass
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    set_proc = getattr(user32, 'SetWindowLongPtrW', None) or user32.SetWindowLongW
    set_proc.restype = ctypes.c_void_p
    set_proc.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    user32.CallWindowProcW.restype = LRESULT
    user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    a = aspect[0] / aspect[1]

    def frame():
        """Border + title bar thickness: outer window size minus client size."""
        wr, cr = wintypes.RECT(), wintypes.RECT()
        user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(wr))
        user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(cr))
        return (wr.right - wr.left) - (cr.right - cr.left), (wr.bottom - wr.top) - (cr.bottom - cr.top)

    def proc(h, msg, wparam, lparam):
        if msg == WM_SIZING and lparam:
            try:
                r = ctypes.cast(lparam, ctypes.POINTER(wintypes.RECT)).contents
                fw, fh = frame()
                cw, ch = (r.right - r.left) - fw, (r.bottom - r.top) - fh
                if wparam in (WMSZ_TOP, WMSZ_BOTTOM):        # height dragged: width follows
                    r.right = r.left + round(ch * a) + fw
                else:                                        # width dragged (or a corner): height follows
                    ch = round(cw / a)
                    if wparam in (WMSZ_TOP, WMSZ_TOPLEFT, WMSZ_TOPRIGHT):
                        r.top = r.bottom - ch - fh
                    else:
                        r.bottom = r.top + ch + fh
            except Exception:
                pass                                         # pyglet's own WM_SIZING handling still runs below
        return user32.CallWindowProcW(window._aspect_prev_proc, h, msg, wparam, lparam)

    window._aspect_proc = WNDPROC(proc)                      # kept on the window: must outlive it (no GC)
    prev = set_proc(wintypes.HWND(hwnd), GWLP_WNDPROC, ctypes.cast(window._aspect_proc, ctypes.c_void_p))
    if not prev:
        return False
    window._aspect_prev_proc = prev
    return True
