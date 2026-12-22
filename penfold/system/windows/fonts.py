"""On Windows, Penfold lays out and draws its own text with FreeType and fontconfig, as on Linux, and with its fonts.

Its own text is that of its text boxes (callouts too) and stamps, on the page and saved in the PDF, and the box where a
text box is written (rendering/text_box.py, rendering/stamp_look.py, ui/text_box_editor.py). GTK lays out the rest of
Penfold's text, the interface, as Windows does (DirectWrite). That way, Pango draws a character the font asked for
lacks as a box with its code, and draws the letters otherwise than Poppler, with FreeType, draws them from the PDF
saved. With FreeType, what a font lacks is drawn with another one of Windows', as on Linux with another of the
system's, and the screen shows what is saved. fontconfig reads the fonts of Windows the first time and keeps a list of
them for the next ones (its cache).

The fonts Penfold draws with, Liberation Sans and Liberation Mono, come with it: Windows does not have them. Each map is
given their files, among the shared data that comes with Penfold (GLib knows where), in the folder Debian puts them in.
A map is used by one thread only: each thread that lays out text gets one of its own, as with Pango's own maps.

The interface is in GNOME's font, Adwaita Sans, which comes with Penfold too: its windows are GNOME's, made for it.
"""

import functools
import logging
import sys
import threading
from pathlib import Path

from gi.repository import GLib, Gtk, Pango, PangoCairo
from gi.repository import cairo as cairo_types  # type: ignore[attr-defined]  # GObject's cairo, which has no types

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"

logger = logging.getLogger(__name__)

# Where the fonts are among the shared data: those Penfold draws with, and that of the interface.
FONT_FOLDER = Path("fonts") / "truetype" / "liberation"
INTERFACE_FONT_FOLDER = Path("fonts") / "truetype" / "adwaita"
# Text boxes are written in Liberation Sans (those of other programs in Courier New, in Liberation Mono); stamps, in
# Liberation Sans Bold.
FONT_FILES = ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf", "LiberationMono-Regular.ttf")
# The font of the interface, with a file for each style (build-aux/windows/install-fonts.sh); some text is in italics,
# also in bold (a bookmark can be).
INTERFACE_FONT = "Adwaita Sans"
INTERFACE_FONT_FILES = (
    "AdwaitaSans-Regular.ttf",
    "AdwaitaSans-Bold.ttf",
    "AdwaitaSans-Italic.ttf",
    "AdwaitaSans-BoldItalic.ttf",
)
INTERFACE_FONT_STYLES = ("Regular", "Bold", "Italic", "Bold Italic")
# How much bigger than Windows' font it is: the interface is made for 11 points, GNOME's size, and Windows' is 9.
INTERFACE_FONT_SCALE = 11 / 9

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


def use_interface_font() -> None:
    """Show the interface in GNOME's font, once GTK has started, in the thread it runs in.

    It is bigger if Windows' own is, for whoever needs it so, and Windows' font stays after it, for the letters it lacks
    (Arabic, Hebrew). If it cannot be used, the interface stays in Windows' font, at its own size.
    """
    settings = Gtk.Settings.get_default()
    if settings is None:
        return
    font = Pango.FontDescription.from_string(settings.get_property("gtk-font-name"))
    windows_family = font.get_family() or ""
    family = _interface_family()
    if family is None or windows_family.startswith(f"{family},"):
        return  # It cannot be used, or it already is: it must not grow again.
    font.set_family(f"{family},{windows_family}")
    font.set_size(round(font.get_size() * INTERFACE_FONT_SCALE))
    settings.set_property("gtk-font-name", font.to_string())


def font_file(name: str, fonts: Path = FONT_FOLDER) -> Path:
    """The file of a font among the shared data that comes with Penfold ("LiberationSans-Regular.ttf"), in its folder.

    If it is not there, the path alone, which cannot be read either.
    """
    places = (Path(folder) / fonts / name for folder in GLib.get_system_data_dirs())
    return next((place for place in places if place.is_file()), fonts / name)


@functools.cache
def _interface_family() -> str | None:
    """Give GTK's map GNOME's font, once; the name of the family Windows has it in, or None if it cannot be used.

    Windows tells the fonts of a family apart by their weight, width and slant only. Whatever else sets them apart, such
    as the size they are drawn for, goes into the name of the family, which may not be the font's own ("Adwaita Sans
    Text"): it is looked for among the families that come with its files.
    """
    font_map = PangoCairo.FontMap.get_default()
    before = _family_names(font_map)
    if not all(_add_font(font_map, font_file(name, INTERFACE_FONT_FOLDER)) for name in INTERFACE_FONT_FILES):
        return None
    # Its own name too, for whoever has it installed: then it comes with nothing new.
    families = {name for name in _family_names(font_map) if name not in before or name.startswith(INTERFACE_FONT)}
    # The shortest name first: the others have a weight in theirs.
    for family in sorted(families, key=lambda name: (len(name), name)):
        if _has_every_style(font_map, family, families):
            return family
    logger.warning(
        "Could not use GNOME's font: the interface stays in Windows'. The families that came with it: %s",
        ", ".join(sorted(families)) or "none",
    )
    return None


def _family_names(font_map: Pango.FontMap) -> set[str]:
    """The names of the families of fonts in a map."""
    return {family.get_name() for family in font_map.list_families()}


def _has_every_style(font_map: Pango.FontMap, family: str, families: set[str]) -> bool:
    """Whether Pango finds in a family every style the interface uses, and not in one other than these.

    Its bold letters must be laid out wider too: those of a font with every weight in one file are drawn bold, but as
    close together as the regular ones.
    """
    context = font_map.create_context()
    for style in INTERFACE_FONT_STYLES:
        asked = Pango.FontDescription.from_string(f"{family}, {style} 11")
        loaded = font_map.load_font(context, asked)
        if loaded is None:
            return False
        found = loaded.describe()
        if found.get_family() not in families:
            return False
        if (found.get_weight(), found.get_style()) != (asked.get_weight(), asked.get_style()):
            return False
    return all(
        _text_width(context, f"{family}, {bold}") > _text_width(context, f"{family}, {regular}")
        for regular, bold in (("Regular", "Bold"), ("Italic", "Bold Italic"))
    )


def _text_width(context: Pango.Context, font: str) -> int:
    """How wide some text is in a font, at a size big enough for its letters to differ whatever is rounded."""
    layout = Pango.Layout.new(context)
    layout.set_font_description(Pango.FontDescription.from_string(f"{font} 100"))
    layout.set_text(INTERFACE_FONT, -1)
    return layout.get_size()[0]


def _new_font_map() -> Pango.FontMap:
    """A map of FreeType's with the fonts Penfold draws with; a font it cannot take is only logged.

    Without FreeType (a Pango built without it), the thread's map of Windows' own fonts, given Penfold's.
    """
    made = PangoCairo.FontMap.new_for_font_type(cairo_types.FontType.FT)
    if made is None:
        logger.warning("Pango cannot use FreeType: Penfold's text is laid out with Windows' own fonts")
        made = PangoCairo.FontMap.get_default()
    for name in FONT_FILES:
        _add_font(made, font_file(name))
    return made


def _add_font(font_map: Pango.FontMap, path: Path) -> bool:
    """Give a map the font in a file; whether it could take it; if not, it is only logged."""
    try:
        font_map.add_font_file(str(path))
    except GLib.Error:
        logger.warning("Could not use the font in %s: its text will be drawn with another one", path, exc_info=True)
        return False
    return True
