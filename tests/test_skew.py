"""How crooked a scanned page is, measured to straighten it before reading it, and drawing it straightened."""

from pathlib import Path

import pikepdf
import pytest
from gi.repository import GLib, Poppler

from penfold.recognition.skew import LIMIT, _ink, straightening_angle
from penfold.rendering.renderer import draw_page
from tests.sample_pdfs import SCAN_FONT, make_scanned_pdf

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


def make_book_scan(path: Path, tilt: float) -> Path:
    """A PDF of a page of a book scanned open on a dark lid: the paper, crooked, on dark grey, a shadow by its spine.

    Half an A5 page down at 150 pixels per inch: 874 by 1240 pixels.
    """
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype(str(SCAN_FONT), 150 * 12 // 72)  # 12 points.
    picture = Image.new("L", (874, 1240), 60)
    draw = ImageDraw.Draw(picture)
    draw.rectangle((90, 70, 830, 1180), fill=235)
    for column in range(40):  # The shadow by the spine, from dark to the paper.
        draw.line((90 + column, 70, 90 + column, 1180), fill=60 + column * 4)
    for number in range(36):
        draw.text((160, 110 + number * 29), LINES[number % len(LINES)], fill=20, font=font)
    picture.rotate(tilt, resample=Image.Resampling.BICUBIC, fillcolor=60).save(path, "PDF", resolution=150)
    return path


@pytest.mark.parametrize("tilt", [-7.6, 3])
def test_a_page_on_a_dark_background_is_straightened(tmp_path: Path, tilt: float) -> None:
    """The dark around the paper is not ink: only what is darker than its surroundings, like letters, is."""
    page = first_page(make_book_scan(tmp_path / "book.pdf", tilt))
    assert straightening_angle(draw_page(page, 0, 150 / 72)) == pytest.approx(-tilt, abs=0.05)


def test_only_what_is_darker_than_its_surroundings_is_ink() -> None:
    """Letters are ink; the dark around the paper of a scan, its shadows and its greys are not, however dark."""
    from PIL import Image, ImageDraw, ImageFont

    picture = Image.new("L", (1000, 600), 235)
    draw = ImageDraw.Draw(picture)
    draw.rectangle((0, 0, 499, 599), fill=50)  # The lid of the scanner, dark.
    for column in range(150):  # A shadow, from dark to the paper.
        draw.line((500 + column, 0, 500 + column, 599), fill=50 + column)
    font = ImageFont.truetype(str(SCAN_FONT), 40)
    for number in range(5):
        draw.text((680, 100 + number * 80), "Penfold", fill=20, font=font)
    ink = _ink(picture, 1000)
    letters = ink.crop((680, 100, 830, 500)).histogram()[255]
    elsewhere = ink.histogram()[255] - letters
    assert letters > 1000
    assert elsewhere < 0.01 * 1000 * 600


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
