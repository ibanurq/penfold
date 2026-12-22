"""The fonts Penfold lays out and draws its own text with, Liberation Sans and Liberation Mono: the system's.

They come with the system (Debian's fonts-liberation) or with the Flatpak's runtime, and Pango draws them with FreeType
and fontconfig, as Poppler draws them from the PDF saved.
"""

import sys

from gi.repository import Pango, PangoCairo

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"


def font_map() -> Pango.FontMap:
    """The map of fonts Penfold lays out and draws its own text with in this thread: Pango's, the one GTK uses too."""
    return PangoCairo.FontMap.get_default()


def use_interface_font() -> None:
    """Leave the interface in the font of the desktop, which GTK already uses."""
