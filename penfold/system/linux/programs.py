"""Finding the programs Penfold runs apart, such as Tesseract, and starting them."""

import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"


def find_program(name: str) -> str | None:
    """Where a program is, by its name ("tesseract") or its path; None if it is not installed."""
    return shutil.which(name)


def tessdata_folder() -> Path | None:
    """Where the languages that come with Tesseract are, if it has to be told: None, it finds them."""
    return None


def start_program(arguments: Sequence[str], folder: Path | None = None) -> subprocess.Popen[bytes]:
    """Start a program apart (the program first, then its arguments), with what it writes and its errors to be read.

    It runs in a folder, if given (Penfold's own, if not).

    Raises:
        OSError: it cannot be started.
    """
    return subprocess.Popen(arguments, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=folder)
