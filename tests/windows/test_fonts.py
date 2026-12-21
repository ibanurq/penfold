"""The fonts Penfold draws text boxes and stamps with come with it on Windows: Pango is given their files."""

import logging
import sys

import pytest
from gi.repository import Pango, PangoCairo

from penfold.document.annotations import Typeface
from penfold.rendering.stamp_look import FONT as STAMP_FONT
from penfold.system.windows import fonts

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"


def test_the_fonts_come_with_the_shared_data() -> None:
    assert all(fonts.font_file(name).is_file() for name in fonts.FONT_FILES)


@pytest.mark.parametrize("font", [Typeface.SANS.value, Typeface.MONO.value, STAMP_FONT])
def test_pango_draws_with_the_fonts_penfold_asks_for(font: str) -> None:
    """Not with another one of Windows' in their place (tests/conftest.py gives Pango the fonts, as Penfold does)."""
    font_map = PangoCairo.FontMap.get_default()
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
        fonts.add_fonts()
    assert "LiberationSans-Missing.ttf" in caplog.text
