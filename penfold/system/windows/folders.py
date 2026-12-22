"""How Penfold writes a folder for the user to read on Windows: whole, as its File Explorer gives it."""

import sys
from pathlib import Path

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"


def shown_folder(folder: Path) -> str:
    r"""An absolute folder, whole ("C:\Users\Alex\Documents\Home"): Windows has no short name for the home folder."""
    return str(folder)
