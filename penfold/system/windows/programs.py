"""Finding the programs Penfold runs apart, such as Tesseract, and starting them, on Windows."""

import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from penfold.system.windows.installation import installed_folder

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"


def find_program(name: str) -> str | None:
    """Where a program is, by its name ("tesseract") or its path; None if it is not installed.

    For the Penfold installed, only the one that comes with it: Windows would look for it first in the folder Penfold
    is started in, which is that of the document double-clicked.
    """
    folder = installed_folder()
    if folder is None:
        return shutil.which(name)
    program = folder / f"{name}.exe"
    return str(program) if program.is_file() else None


def tessdata_folder() -> Path | None:
    """Where the languages that come with Tesseract are, for the Penfold installed; None if Tesseract finds them.

    Installed in the user's own folder, whose name may have any letter, Tesseract may not find them by itself.
    """
    folder = installed_folder()
    return None if folder is None else folder / "share" / "tessdata"


def start_program(arguments: Sequence[str], folder: Path | None = None) -> subprocess.Popen[bytes]:
    """Start a program apart (the program first, then its arguments), with what it writes and its errors to be read.

    It runs in a folder, if given (Penfold's own, if not).

    Without a window: Windows would open one, black, for a program of the console such as Tesseract, as Penfold has
    no console of its own to lend it. For the same reason, with nothing to read as its input.

    Raises:
        OSError: it cannot be started.
    """
    return subprocess.Popen(
        arguments,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
        cwd=folder,
    )
