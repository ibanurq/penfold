"""The fonts Penfold draws text boxes and stamps with, Liberation Sans and Liberation Mono: the system's."""

import sys

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"


def add_fonts() -> None:
    """Nothing to tell Pango: they come with the system (Debian's fonts-liberation) or with the Flatpak's runtime."""
