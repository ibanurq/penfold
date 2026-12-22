"""On Windows, Penfold lays out and draws its own text with FreeType, as on Linux, with the fonts that come with it."""

import logging
import sys
import threading
from collections.abc import Callable

import pytest
from gi.repository import Pango, PangoCairo

from penfold.document.annotations import Typeface
from penfold.rendering.stamp_look import FONT as STAMP_FONT
from penfold.system.windows import fonts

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
