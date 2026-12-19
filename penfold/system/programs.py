"""Finding the programs Penfold runs apart, such as Tesseract."""

import shutil


def find_program(name: str) -> str | None:
    """Where a program is, by its name ("tesseract") or its path; None if it is not installed."""
    return shutil.which(name)
