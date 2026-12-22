"""Opening a file with the application Windows has for its type, and the private folders for the copies opened."""

import os
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from gi.repository import Gtk

from penfold.system.shared import copies
from penfold.system.windows.installation import without_own_variables

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"


def open_with_system(path: Path, window: Gtk.Window, on_failed: Callable[[], None]) -> None:  # noqa: ARG001
    """Open a file as a double click in the File Explorer does; on_failed, if it cannot.

    Without an application for its type, Windows itself asks which one. The window is not needed on Windows.
    """
    try:
        with without_own_variables():
            os.startfile(path)
    except OSError:
        on_failed()


def folder_for_opening() -> Path:
    """A new folder, only the user's, for the copy of one file opened, in the user's temporary folder.

    They are all removed when Penfold stops; Windows never empties that folder, so those left by a Penfold that did not
    stop properly are removed when the first one is made.
    """
    return copies.folder_for_opening(_place_for_copies)


def _place_for_copies() -> Path:
    place = Path(tempfile.gettempdir())
    copies.remove_left_copies(place)
    return place
