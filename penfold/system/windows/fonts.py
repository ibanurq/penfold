"""On Windows, the fonts Penfold draws text boxes and stamps with, Liberation Sans and Liberation Mono, come with it.

Windows does not have them, and Pango, which lays out and draws the text, only knows the fonts installed: when Penfold
starts, it is given their files, among the shared data that comes with Penfold (GLib knows where), in the folder Debian
puts them in. Pango keeps the fonts it is given in each thread apart: these are the main thread's, where Penfold lays
out all its text (rendering/text_box.py, rendering/stamp_look.py).
"""

import logging
import sys
from pathlib import Path

from gi.repository import GLib, PangoCairo

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"

logger = logging.getLogger(__name__)

# Where the fonts are among the shared data.
FONT_FOLDER = Path("fonts") / "truetype" / "liberation"
# Text boxes are written in Liberation Sans (those of other programs in Courier New, in Liberation Mono); stamps, in
# Liberation Sans Bold.
FONT_FILES = ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf", "LiberationMono-Regular.ttf")


def add_fonts() -> None:
    """Give Pango the files of the fonts Penfold draws with, in the main thread; one it cannot take is only logged.

    Without it, Pango draws the text with another font of Windows'.
    """
    font_map = PangoCairo.FontMap.get_default()
    for name in FONT_FILES:
        path = font_file(name)
        try:
            font_map.add_font_file(str(path))
        except GLib.Error:
            logger.warning("Could not use the font in %s: its text will be drawn with another one", path, exc_info=True)


def font_file(name: str) -> Path:
    """The file of a font among the shared data that comes with Penfold ("LiberationSans-Regular.ttf").

    If it is not there, the path alone, which cannot be read either.
    """
    places = (Path(folder) / FONT_FOLDER / name for folder in GLib.get_system_data_dirs())
    return next((place for place in places if place.is_file()), FONT_FOLDER / name)
