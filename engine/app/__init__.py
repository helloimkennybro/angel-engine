"""The app: window, interface, setup window, Studio."""
import sys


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
