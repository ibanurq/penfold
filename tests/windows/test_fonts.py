"""On Windows, Penfold lays out and draws its own text with FreeType, as on Linux, with the fonts that come with it.

And its interface is in GNOME's font, which comes with it too.
"""

import logging
import sys
import threading
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gtk, Pango, PangoCairo

from penfold.document.annotations import Typeface
from penfold.rendering.stamp_look import FONT as STAMP_FONT
from penfold.system.windows import fonts

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"


def in_a_new_thread(work: Callable[[], Pango.FontMap]) -> Pango.FontMap:
    """What some work gives in a thread of its own, which has no map yet."""
    given: list[Pango.FontMap] = []
    thread = threading.Thread(target=lambda: given.append(work()))
    thread.start()
    thread.join()
    (found,) = given
    return found


def test_the_fonts_come_with_the_shared_data() -> None:
    assert all(fonts.font_file(name).is_file() for name in fonts.FONT_FILES)
    assert all(fonts.font_file(name, fonts.INTERFACE_FONT_FOLDER).is_file() for name in fonts.INTERFACE_FONT_FILES)


def test_penfold_s_text_is_laid_out_with_freetype_and_gtk_s_with_windows_fonts() -> None:
    assert fonts.font_map().__gtype__.name == "PangoCairoFcFontMap"
    assert PangoCairo.FontMap.get_default().__gtype__.name == "PangoCairoWin32FontMap"


def test_each_thread_has_a_map_of_its_own_made_once() -> None:
    assert fonts.font_map() is fonts.font_map()
    assert in_a_new_thread(fonts.font_map) is not fonts.font_map()


@pytest.mark.parametrize("font", [Typeface.SANS.value, Typeface.MONO.value, STAMP_FONT])
@pytest.mark.parametrize("in_thread", [False, True])
def test_pango_draws_with_the_fonts_penfold_asks_for(font: str, *, in_thread: bool) -> None:
    """Not with another one of Windows' in their place, in any thread."""
    font_map = in_a_new_thread(fonts.font_map) if in_thread else fonts.font_map()
    asked = Pango.FontDescription.from_string(f"{font} 11")
    loaded = font_map.load_font(font_map.create_context(), asked)
    assert loaded is not None
    described = loaded.describe()
    assert (described.get_family(), described.get_weight()) == (asked.get_family(), asked.get_weight())


def test_a_font_that_is_missing_is_only_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(fonts, "FONT_FILES", ("LiberationSans-Missing.ttf",))
    with caplog.at_level(logging.WARNING):
        in_a_new_thread(fonts.font_map)
    assert "LiberationSans-Missing.ttf" in caplog.text


def test_without_freetype_the_text_is_laid_out_with_windows_fonts_and_penfold_s(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(PangoCairo.FontMap, "new_for_font_type", lambda _font_type: None)
    with caplog.at_level(logging.WARNING):
        font_map = in_a_new_thread(fonts.font_map)
    assert font_map.__gtype__.name == "PangoCairoWin32FontMap"
    assert "FreeType" in caplog.text
    asked = Pango.FontDescription.from_string(f"{Typeface.SANS.value} 11")
    loaded = font_map.load_font(font_map.create_context(), asked)
    assert loaded is not None
    assert loaded.describe().get_family() == Typeface.SANS.value


@pytest.fixture
def windows_font() -> Iterator[Pango.FontDescription]:
    """The interface in Windows' font, as GTK starts, and GNOME's still to be looked for.

    Whatever font it was in comes back later.
    """
    settings = Gtk.Settings.get_default()
    assert settings is not None
    before = settings.get_property("gtk-font-name")
    settings.reset_property("gtk-font-name")
    fonts._interface_family.cache_clear()
    yield interface_font()
    fonts._interface_family.cache_clear()
    settings.set_property("gtk-font-name", before)


def interface_font() -> Pango.FontDescription:
    """The font GTK shows the interface in."""
    settings = Gtk.Settings.get_default()
    assert settings is not None
    return Pango.FontDescription.from_string(settings.get_property("gtk-font-name"))


def interface_families() -> list[str]:
    """The families GTK shows the interface in, by order: each has the letters the ones before it lack."""
    return (interface_font().get_family() or "").split(",")


def test_the_interface_is_in_gnome_s_font(application: "PenfoldApplication") -> None:  # noqa: ARG001
    # Windows may add to its name ("Adwaita Sans Text").
    assert interface_families()[0].startswith("Adwaita Sans")


def test_the_font_of_the_interface_grows_with_windows_font_and_only_once(windows_font: Pango.FontDescription) -> None:
    fonts.use_interface_font()
    fonts.use_interface_font()
    # Windows' font comes after it, for the letters it lacks.
    gnome_s, *others = interface_families()
    assert gnome_s.startswith("Adwaita Sans")
    assert others == [windows_font.get_family()]
    assert interface_font().get_size() == round(windows_font.get_size() * 11 / 9)


def test_every_style_of_the_interface_is_drawn_in_its_font(windows_font: Pango.FontDescription) -> None:  # noqa: ARG001
    """With the letters of each: bold ones are wider."""
    fonts.use_interface_font()
    family = interface_families()[0]
    font_map = PangoCairo.FontMap.get_default()
    widths = {}
    for style in ("Regular", "Bold", "Italic", "Bold Italic"):
        asked = Pango.FontDescription.from_string(f"{family}, {style} 11")
        loaded = font_map.load_font(font_map.create_context(), asked)
        assert loaded is not None
        described = loaded.describe()
        assert (described.get_family() or "").startswith("Adwaita Sans")
        assert (described.get_weight(), described.get_style()) == (asked.get_weight(), asked.get_style())
        layout = Pango.Layout.new(font_map.create_context())
        layout.set_font_description(asked)
        layout.set_text("Read, annotate and organize your PDFs", -1)
        widths[style] = layout.get_size()[0]
    assert widths["Bold"] > widths["Regular"]
    assert widths["Bold Italic"] > widths["Italic"]


def test_the_titles_bolder_than_bold_are_in_the_font_of_the_interface(
    windows_font: Pango.FontDescription,  # noqa: ARG001
) -> None:
    """In bold, the nearest there is, and not in another font with their weight: libadwaita asks for extra bold."""
    fonts.use_interface_font()
    font_map = PangoCairo.FontMap.get_default()
    asked = Pango.FontDescription.from_string(f"{interface_font().get_family()}, Ultra-Bold 11")
    loaded = font_map.load_font(font_map.create_context(), asked)
    assert loaded is not None
    assert (loaded.describe().get_family() or "").startswith("Adwaita Sans")


def test_without_its_font_the_interface_stays_in_windows_font(
    windows_font: Pango.FontDescription, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(fonts, "INTERFACE_FONT_FILES", ("AdwaitaSans-Missing.ttf",))
    with caplog.at_level(logging.WARNING):
        fonts.use_interface_font()
    assert interface_font().equal(windows_font)
    assert "AdwaitaSans-Missing.ttf" in caplog.text


def test_a_font_windows_takes_but_cannot_use_leaves_the_interface_in_its_own(
    windows_font: Pango.FontDescription, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """At its own size too, and saying what families came with it, to know why: here, bold ones no wider than others."""
    monkeypatch.setattr(fonts, "_text_width", lambda _context, _font: 1)
    with caplog.at_level(logging.WARNING):
        fonts.use_interface_font()
    assert interface_font().equal(windows_font)
    assert "Adwaita Sans" in caplog.text
