"""How Penfold writes a folder for the user to read on Windows: whole, as its File Explorer gives it."""

import sys
from pathlib import Path

from gi.repository import GLib

from penfold.system.windows import folders

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"


def test_a_folder_in_the_home_folder_is_written_whole() -> None:
    home = Path(GLib.get_home_dir())
    assert folders.shown_folder(home / "Documents" / "Home") == str(home) + r"\Documents\Home"
    assert folders.shown_folder(home) == str(home)


def test_a_network_folder_is_written_whole() -> None:
    assert folders.shown_folder(Path(r"\\server\share\Invoices")) == r"\\server\share\Invoices"
