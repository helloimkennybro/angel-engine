"""GUI tests on macOS open their window BEHIND the user's work: no Dock icon, no window on top, focus stays where it was.

pyglet activates an unbundled Python app in three places (the app delegate's applicationDidFinishLaunching_, the event loop's
start() and the window's activate()/set_visible()). For a test run: the process is an accessory app (no Dock icon), its window
is ordered to the back instead of made key and put in front, and the app that was in front gets the focus back right after
launch. The window still draws (like with the screen asleep). ANGEL_TEST_FRONT=1 shows it the normal way.
Call keep_behind() before the window is created."""
import os
import sys


def screens_while_asleep():
    """With the display asleep macOS lists no active screen, and pyglet can't make a window: fall back to the online ones."""
    if sys.platform != 'darwin':
        return
    from ctypes import POINTER, byref, c_uint32
    from pyglet.display import cocoa
    from pyglet.libs.darwin.cocoapy import CGDirectDisplayID, quartz
    if getattr(cocoa.CocoaDisplay.get_screens, '_asleep_ok', False):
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
    get_screens._asleep_ok = True
    cocoa.CocoaDisplay.get_screens = get_screens


def keep_behind():
    if sys.platform != 'darwin':
        return
    screens_while_asleep()
    if os.environ.get('ANGEL_TEST_FRONT') == '1':
        return
    try:
        import pyglet
        import pyglet.window
        import pyglet.window.key  # noqa: F401  (imported first here, the window package must be whole)
        import pyglet.window.mouse  # noqa: F401
        import pyglet.app.cocoa as app_cocoa
        import pyglet.window.cocoa as win_cocoa
        from pyglet.libs.darwin import AutoReleasePool, cocoapy
        from pyglet.window import BaseWindow
    except Exception:
        return
    front = None
    try:
        front = cocoapy.ObjCClass('NSWorkspace').sharedWorkspace().frontmostApplication()
    except Exception:
        pass

    def give_back(_dt=None):
        try:
            if front is not None:
                front.activateWithOptions_(cocoapy.NSApplicationActivateIgnoringOtherApps)
        except Exception:
            pass

    loop_init = app_cocoa.CocoaPlatformEventLoop.__init__

    def init(self, *a, **k):
        loop_init(self, *a, **k)
        if getattr(self, 'NSApp', None) is not None:
            self.NSApp.setActivationPolicy_(cocoapy.NSApplicationActivationPolicyAccessory)

    def start(self):
        with AutoReleasePool():
            if not self.NSApp.isRunning() and not self._finished_launching:
                self.NSApp.finishLaunching()                  # (no activateIgnoringOtherApps_)
                self._finished_launching = True
        give_back()
        pyglet.clock.schedule_once(give_back, 0.5)           # (the delegate's own activation, if it came late)

    def activate(self):
        if self._nswindow is not None:
            self._nswindow.orderBack_(None)

    def set_visible(self, visible=True):
        BaseWindow.set_visible(self, visible)
        if self._nswindow is not None:
            if visible:
                self.dispatch_event('_on_internal_resize', self._width, self._height)
                self.dispatch_event('on_show')
                self.dispatch_event('on_expose')
                self._nswindow.orderBack_(None)
            else:
                self._nswindow.orderOut_(None)

    app_cocoa.CocoaPlatformEventLoop.__init__ = init
    app_cocoa.CocoaPlatformEventLoop.start = start
    win_cocoa.CocoaWindow.activate = activate
    win_cocoa.CocoaWindow.set_visible = set_visible
