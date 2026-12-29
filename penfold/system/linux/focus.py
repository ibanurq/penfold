"""Bringing a window to the front on Linux, also when another Penfold, started while this one runs, asks for it.

GTK does it all.
"""

import sys

from gi.repository import Gtk

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"


def hand_over_focus() -> bool | None:
    """Nothing to do: GTK hands over the permission the desktop gives to whatever it starts, along with the files.

    None: there is no answer of the system for the log.
    """
    return None


def bring_to_front(window: Gtk.Window) -> None:
    """Show a window in front of those of every program, if the desktop lets it."""
    window.present()


def window_number(_window: Gtk.Window) -> int:
    """None: what signs asks the user for nothing on Linux."""
    return 0


def enable(_window: Gtk.Window) -> None:
    """Nothing to do: nothing disables it."""
