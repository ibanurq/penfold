"""How Penfold writes a folder for the user to read on Linux: with the home folder as "~", as GNOME does."""

import sys
from pathlib import Path

from gi.repository import GLib

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"


def shown_folder(folder: Path) -> str:
    """An absolute folder with the home folder as "~" ("~/Documents/Home"); whole if it is outside it."""
    home = Path(GLib.get_home_dir())
    if folder == home:
        return "~"
    if folder.is_relative_to(home):
        return str(Path("~") / folder.relative_to(home))
    return str(folder)
