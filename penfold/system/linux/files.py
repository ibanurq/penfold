"""Putting a file just written in the place of another, as saving does, on Linux."""

import sys
from io import BufferedReader
from pathlib import Path

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"


def replace_file(new: Path, target: Path) -> None:
    """Put a new file in the place of another, in one step; the target may not exist.

    Whatever program has the target open goes on reading the file it opened.

    Raises:
        OSError: it cannot be put there; the new file is left as it is.
    """
    new.replace(target)


def open_to_read(path: Path) -> BufferedReader:
    """Open a file to read it, whatever other programs have it open.

    Raises:
        OSError: it cannot be read.
    """
    return path.open("rb")
