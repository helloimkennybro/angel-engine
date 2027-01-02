"""The app: window, interface, setup window, Studio."""
import sys
import os

# pyglet checks for a GL error after EVERY GL call by default (glGetError, plus an import inside the check): ~540 calls and
# ~1.7 ms of every frame (measured 2027-01-02). It is a debugging aid; errors it would raise show up as wrong pictures anyway.
# Set before pyglet.gl is first imported (by arcade). ANGEL_DEBUG_GL=1 turns it back on.
try:
    import pyglet
    pyglet.options.debug_gl = os.environ.get('ANGEL_DEBUG_GL') == '1'
except ImportError:                  # (headless tools and CI import engine.app without the window library)
    pass


def _screens_while_asleep():
    """macOS lists no *active* display while the screen sleeps, and pyglet then cannot open a window at all (IndexError in
    get_default_screen): a test run with the screen off, or the app started then. Fall back to the online displays (a sleeping
    display is still online). With the screen on, or off macOS, nothing changes."""
    if sys.platform != 'darwin':
        return
    try:
        from ctypes import POINTER, byref, c_uint32
        from pyglet.display import cocoa
        from pyglet.libs.darwin.cocoapy import CGDirectDisplayID, quartz
    except Exception:
        return
    if getattr(cocoa.CocoaDisplay.get_screens, '_asleep_safe', False):
        return
    quartz.CGGetOnlineDisplayList.argtypes = [c_uint32, POINTER(CGDirectDisplayID), POINTER(c_uint32)]
    active = cocoa.CocoaDisplay.get_screens

    def get_screens(self):
        found = active(self)
        if found:
            return found
        ids, count = (CGDirectDisplayID * 32)(), c_uint32()
        quartz.CGGetOnlineDisplayList(32, ids, byref(count))
        return [cocoa.CocoaScreen(self, d) for d in list(ids)[:count.value]]
    get_screens._asleep_safe = True
    cocoa.CocoaDisplay.get_screens = get_screens


_screens_while_asleep()
