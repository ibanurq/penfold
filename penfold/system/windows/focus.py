"""Bringing a window to the front on Windows, also when another Penfold, started while this one runs, asks for it.

Windows only lets a program put a window in front of the others if it is the one in use or was started from it. A PDF
double-clicked in the File Explorer starts a Penfold that may, but hands the PDF over to the Penfold running, which may
not: its window would stay behind the File Explorer. So the one started lets the other do it, and the other asks Windows
for it: GTK alone does not seem to. The log keeps what Windows answers to both.
"""

import ctypes
import logging
import sys
from ctypes import wintypes

from gi.repository import Gdk, Gtk

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"

logger = logging.getLogger(__name__)

# AllowSetForegroundWindow: any program, as GApplication does not say which one is the Penfold running.
ASFW_ANY = 0xFFFFFFFF
# GTK's own library, already loaded: only its C functions say which window of Windows is one of GTK's.
LIBGTK = "libgtk-4-1.dll"

user32 = ctypes.WinDLL("user32")
user32.AllowSetForegroundWindow.argtypes = (wintypes.DWORD,)
user32.AllowSetForegroundWindow.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.GetForegroundWindow.argtypes = ()
user32.GetForegroundWindow.restype = wintypes.HWND
user32.EnableWindow.argtypes = (wintypes.HWND, wintypes.BOOL)
user32.EnableWindow.restype = wintypes.BOOL

libgtk = ctypes.CDLL(LIBGTK)
libgtk.gdk_win32_surface_get_handle.argtypes = (ctypes.c_void_p,)
libgtk.gdk_win32_surface_get_handle.restype = wintypes.HWND


def hand_over_focus() -> bool | None:
    """Let the Penfold running put its window in front, until the user does something else; return whether Windows does.

    It does not if this one may not do it either: the user is already at something else.
    """
    return bool(user32.AllowSetForegroundWindow(ASFW_ANY))


def bring_to_front(window: Gtk.Window) -> None:
    """Show a window in front of those of every program.

    If Windows does not let Penfold do it, it makes the button of the window blink in the taskbar.
    """
    window.present()
    surface = window.get_surface()
    if surface is None:
        return
    handle = window_handle(surface)
    already = user32.GetForegroundWindow() == handle
    allowed = bool(user32.SetForegroundWindow(handle))
    logger.info(
        "A window to bring to the front: there already, %s; Windows lets it, %s; there now, %s",
        already,
        allowed,
        user32.GetForegroundWindow() == handle,
    )


def window_handle(surface: Gdk.Surface) -> int | None:
    """What Windows knows a window of GTK by (its HWND)."""
    # The hash of an object of PyGObject is the address of the C object, which is what the function takes.
    handle: int | None = libgtk.gdk_win32_surface_get_handle(hash(surface))
    return handle


def window_number(window: Gtk.Window) -> int:
    """What another process knows a window by, to ask the user for something on top of it; 0 if it is not shown."""
    surface = window.get_surface()
    return 0 if surface is None else window_handle(surface) or 0


def enable(window: Gtk.Window) -> None:
    """Let the user use a window again.

    Whoever asks for something on top of a window disables it meanwhile: if that process is ended, nobody enables it.
    """
    number = window_number(window)
    if number:
        user32.EnableWindow(number, True)
