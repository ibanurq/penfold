"""How crooked a scanned page is, measured to straighten it before reading it, and drawing it straightened."""

from pathlib import Path

import pikepdf
import pytest
from gi.repository import GLib, Poppler

from penfold.recognition.skew import LIMIT, straightening_angle
from penfold.rendering.renderer import draw_page
from tests.sample_pdfs import make_scanned_pdf

LINES = [
    "Penfold reads scanned pages and finds their words,",
    "straightening the crooked ones first,",
    "so that their lines of text are level",
    "and their words can be found.",
]


def first_page(path: Path) -> Poppler.Page:
    return Poppler.Document.new_from_file(GLib.filename_to_uri(str(path), None), None).get_page(0)


@pytest.mark.parametrize("tilt", [0, 0.4, -0.8, 1.5, -3, 7.6])
def test_it_tells_how_much_to_turn_a_crooked_page(tmp_path: Path, tilt: float) -> None:
    page = first_page(make_scanned_pdf(tmp_path / "scan.pdf", [LINES], tilt=tilt))
    assert straightening_angle(draw_page(page, 0, 150 / 72)) == pytest.approx(-tilt, abs=0.05)


def test_a_page_hardly_crooked_is_left_as_it_is(tmp_path: Path) -> None:
    page = first_page(make_scanned_pdf(tmp_path / "scan.pdf", [LINES], tilt=0.05))
    assert straightening_angle(draw_page(page, 0, 150 / 72)) == 0


@pytest.mark.parametrize("lines", [pytest.param([], id="blank"), pytest.param(["Penfold"], id="a word")])
def test_a_page_without_clear_lines_of_text_is_left_as_it_is(tmp_path: Path, lines: list[str]) -> None:
    page = first_page(make_scanned_pdf(tmp_path / "scan.pdf", [lines], tilt=3))
    assert straightening_angle(draw_page(page, 0, 150 / 72)) == 0


def test_a_long_line_is_enough(tmp_path: Path) -> None:
    page = first_page(make_scanned_pdf(tmp_path / "scan.pdf", [LINES[:1]], tilt=3))
    assert straightening_angle(draw_page(page, 0, 150 / 72)) == pytest.approx(-3, abs=0.05)


def test_a_page_on_its_side_is_left_as_it_is(tmp_path: Path) -> None:
    """Its lines are not across: turning it a little would not level them."""
    page = first_page(make_scanned_pdf(tmp_path / "scan.pdf", [LINES], tilt=2, turn=90))
    assert straightening_angle(draw_page(page, 0, 150 / 72)) == 0


def test_it_never_turns_a_page_more_than_the_limit(tmp_path: Path) -> None:
    page = first_page(make_scanned_pdf(tmp_path / "scan.pdf", [LINES], tilt=LIMIT + 5))
    assert abs(straightening_angle(draw_page(page, 0, 150 / 72))) <= LIMIT


@pytest.mark.parametrize("turn", [0, 90])
def test_a_page_drawn_straightened_is_straight(tmp_path: Path, turn: int) -> None:
    page = first_page(make_scanned_pdf(tmp_path / "scan.pdf", [LINES], tilt=2, turn=turn))
    angle = straightening_angle(draw_page(page, (360 - turn) % 360, 150 / 72))
    straightened = draw_page(page, (360 - turn) % 360, 150 / 72, straighten=angle)
    assert straightening_angle(straightened) == 0
    unturned = draw_page(page, (360 - turn) % 360, 150 / 72)
    assert (straightened.get_width(), straightened.get_height()) == (unturned.get_width(), unturned.get_height())


def test_a_page_drawn_straightened_shows_white_where_its_corners_were(tmp_path: Path) -> None:
    black = tmp_path / "black.pdf"
    with pikepdf.new() as pdf:
        pdf.add_blank_page(page_size=(200, 100))
        pdf.pages[0].Contents = pdf.make_stream(b"0 g 0 0 200 100 re f")
        pdf.save(black)
    page = first_page(black)
    straight, straightened = draw_page(page, 0, 1), draw_page(page, 0, 1, straighten=10)
    # Blue, green and red of the pixel at the top left corner, and of the one in the middle.
    middle = straight.get_stride() * 50 + 4 * 100
    assert bytes(straight.get_data())[:3] == bytes(straight.get_data())[middle : middle + 3] == b"\0\0\0"
    assert bytes(straightened.get_data())[:3] == b"\xff\xff\xff"
    assert bytes(straightened.get_data())[middle : middle + 3] == b"\0\0\0"
