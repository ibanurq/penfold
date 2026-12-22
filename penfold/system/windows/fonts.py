"""On Windows, Penfold lays out and draws its own text with FreeType and fontconfig, as on Linux, and with its fonts.

Its own text is that of its text boxes (callouts too) and stamps, on the page and saved in the PDF, and the box where a
text box is written (rendering/text_box.py, rendering/stamp_look.py, ui/text_box_editor.py). GTK lays out the rest of
Penfold's text with Windows' own fonts (DirectWrite). With them, Pango draws a character the font asked for lacks as a
box with its code, and draws the letters otherwise than Poppler, with FreeType, draws them from the PDF saved. With
FreeType, what a font lacks is drawn with another one of Windows', as on Linux with another of the system's, and the
screen shows what is saved. fontconfig reads the fonts of Windows the first time and keeps a list of them for the next
ones (its cache).

The fonts Penfold draws with, Liberation Sans and Liberation Mono, come with it: Windows does not have them. Each map is
given their files, among the shared data that comes with Penfold (GLib knows where), in the folder Debian puts them in.
A map is used by one thread only: each thread that lays out text gets one of its own, as with Pango's own maps.
"""

import logging
import sys
import threading
from pathlib import Path

from gi.repository import GLib, Pango, PangoCairo
from gi.repository import cairo as cairo_types  # type: ignore[attr-defined]  # GObject's cairo, which has no types

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"

logger = logging.getLogger(__name__)

# Where the fonts are among the shared data.
FONT_FOLDER = Path("fonts") / "truetype" / "liberation"
# Text boxes are written in Liberation Sans (those of other programs in Courier New, in Liberation Mono); stamps, in
# Liberation Sans Bold.
FONT_FILES = ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf", "LiberationMono-Regular.ttf")

# Each thread's map, once made.
_maps = threading.local()


def font_map() -> Pango.FontMap:
    """The map of fonts Penfold lays out and draws its own text with in this thread: FreeType's, with its fonts.

    It is made the first time the thread asks for it.
    """
    found: Pango.FontMap | None = getattr(_maps, "font_map", None)
    if found is None:
        found = _maps.font_map = _new_font_map()
    return found


def font_file(name: str) -> Path:
    """The file of a font among the shared data that comes with Penfold ("LiberationSans-Regular.ttf").

    If it is not there, the path alone, which cannot be read either.
    """
    places = (Path(folder) / FONT_FOLDER / name for folder in GLib.get_system_data_dirs())
    return next((place for place in places if place.is_file()), FONT_FOLDER / name)


def _new_font_map() -> Pango.FontMap:
    """A map of FreeType's with the fonts Penfold draws with; a font it cannot take is only logged.

    Without FreeType (a Pango built without it), the thread's map of Windows' own fonts, given Penfold's.
    """
    made = PangoCairo.FontMap.new_for_font_type(cairo_types.FontType.FT)
    if made is None:
        logger.warning("Pango cannot use FreeType: Penfold's text is laid out with Windows' own fonts")
        made = PangoCairo.FontMap.get_default()
    for name in FONT_FILES:
        path = font_file(name)
        try:
            made.add_font_file(str(path))
        except GLib.Error:
            logger.warning("Could not use the font in %s: its text will be drawn with another one", path, exc_info=True)
    return made
