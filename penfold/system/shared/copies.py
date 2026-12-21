"""The private folders for the copies of the files opened with another application, as every system makes them."""

import atexit
import itertools
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

# The start of the name of the folder of the copies opened.
OPENED_PREFIX = "penfold-opened-"
_opened_folder: Path | None = None
_opened_numbers = itertools.count(1)


def folder_for_opening(place: Callable[[], Path | None]) -> Path:
    """A new folder, only the user's, for the copy of one file opened; they are all removed when Penfold stops.

    Not before: the application that opened a copy may still be reading it when the document is closed. They are all in
    a folder of their own, made in place, which is asked for once, when the first one is needed (None: the system's
    temporary folder).
    """
    global _opened_folder  # noqa: PLW0603 (one folder for the whole application, made when first needed)
    if _opened_folder is None:
        _opened_folder = Path(tempfile.mkdtemp(prefix=OPENED_PREFIX, dir=place()))
        atexit.register(shutil.rmtree, _opened_folder, ignore_errors=True)
    folder = _opened_folder / str(next(_opened_numbers))
    folder.mkdir()
    return folder


def remove_left_copies(place: Path) -> None:
    """Remove the copies left in place by a Penfold that did not stop properly: only one Penfold runs at a time."""
    for left in place.glob(f"{OPENED_PREFIX}*"):
        shutil.rmtree(left, ignore_errors=True)
