"""How Penfold writes a folder for the user to read on Linux: with the home folder as "~", as GNOME does."""

import sys
from pathlib import Path

from gi.repository import GLib

from penfold.system.linux import folders

# Only for Linux (tests/conftest.py leaves this folder out on Windows): checking the types for Windows skips the rest
# of this file.
assert sys.platform != "win32"


def test_the_home_folder_is_written_as_a_tilde() -> None:
    home = Path(GLib.get_home_dir())
    assert folders.shown_folder(home / "Documents" / "Home") == "~/Documents/Home"
    assert folders.shown_folder(home) == "~"


def test_a_folder_outside_the_home_folder_is_written_whole() -> None:
    home = Path(GLib.get_home_dir())
    assert folders.shown_folder(Path("/media/usb")) == "/media/usb"
    # Its name only begins as the home folder's.
    beside = home.parent / f"{home.name}-old"
    assert folders.shown_folder(beside) == str(beside)
