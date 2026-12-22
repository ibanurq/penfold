"""Handing over the focus, from a Penfold started while another one runs to that one, on Windows.

Windows only lets a program put a window in front of the others if it is the one in use or was started from it. A PDF
double-clicked in the File Explorer starts a Penfold that may, but hands the PDF over to the Penfold running, which may
not: its window would stay behind the File Explorer.
"""

import ctypes
import sys
from ctypes import wintypes

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"

# AllowSetForegroundWindow: any program, as GApplication does not say which one is the Penfold running.
ASFW_ANY = 0xFFFFFFFF

user32 = ctypes.WinDLL("user32")
user32.AllowSetForegroundWindow.argtypes = (wintypes.DWORD,)
user32.AllowSetForegroundWindow.restype = wintypes.BOOL


def hand_over_focus() -> None:
    """Let the Penfold running put its window in front, until the user does something else.

    If this one may not do it either (the user is already at something else), nothing changes: Windows makes the button
    of the window blink in the taskbar.
    """
    user32.AllowSetForegroundWindow(ASFW_ANY)
