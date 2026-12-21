"""Finding the programs Penfold runs apart, such as Tesseract, on Windows."""

import shutil
import sys

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"


def find_program(name: str) -> str | None:
    """Where a program is, by its name ("tesseract") or its path; None if it is not installed."""
    return shutil.which(name)
