"""The picture of an area of a page: a PNG of what is seen there."""

import io
from pathlib import Path

import cairo
import pytest
from PIL import Image

from penfold.document.annotations import Kind, new_annotation
from penfold.document.commands.annotations import AddAnnotations
from penfold.document.commands.forms import SetFieldValue
from penfold.document.commands.pages import MovePages, RotatePages
from penfold.document.document import OpenDocument
from penfold.document.geometry import Rectangle
from penfold.rendering.area_picture import MAX_PIXELS, MAX_SIDE, area_picture, resolution_for
from tests.sample_pdfs import USER_PASSWORD, make_pdf_with_password, make_pdf_with_permissions
from tests.test_forms import build_form

INCH = 72.0
WHITE, RED, BLUE = (255, 255, 255), (255, 0, 0), (0, 0, 255)


def make_squares_pdf(path: Path, page_count: int = 1) -> Path:
    """A4 pages, white, with a red square of an inch in their top left corner, and a blue one on its right."""
    surface = cairo.PDFSurface(str(path), 595, 842)
    context = cairo.Context(surface)
    for _page in range(page_count):
        for x, color in ((0.0, (1, 0, 0)), (INCH, (0, 0, 1))):
            context.set_source_rgb(*color)
            context.rectangle(x, 0, INCH, INCH)
            context.fill()
        context.show_page()
    surface.finish()
    return path


def picture_of(document: OpenDocument, folder: Path, area: Rectangle, page: int = 0) -> Image.Image:
    folder.mkdir(exist_ok=True)
    return Image.open(io.BytesIO(area_picture(document.page_plan(page, folder / "page.pdf"), area)))


def test_an_area_is_drawn_at_300_dots_per_inch_and_says_so(tmp_path: Path) -> None:
    document = OpenDocument.open(make_squares_pdf(tmp_path / "squares.pdf"))
    picture = picture_of(document, tmp_path / "work", (INCH / 2, 0, INCH * 1.5, INCH / 2))
    assert (picture.format, picture.mode, picture.size) == ("PNG", "RGB", (300, 150))
    assert picture.info["dpi"] == pytest.approx((300, 300), abs=0.01)  # An inch wide where it is pasted.
    assert picture.getpixel((10, 75)) == RED
    assert picture.getpixel((290, 75)) == BLUE


def test_it_is_of_the_page_as_it_is_shown_turned_and_moved(tmp_path: Path) -> None:
    document = OpenDocument.open(make_squares_pdf(tmp_path / "squares.pdf", page_count=2))
    document.execute(RotatePages(document, [1], 90))
    document.execute(MovePages(document, [1], 0))
    # Turned clockwise, the top left corner is at the top right.
    picture = picture_of(document, tmp_path / "work", (842 - INCH, 0, 842, INCH * 2), page=1)
    assert picture.size == (300, 600)
    assert picture.getpixel((150, 100)) == RED
    assert picture.getpixel((150, 500)) == BLUE
    assert picture_of(document, tmp_path / "work", (842 - INCH, 0, 842, INCH), page=0).getpixel((150, 150)) == WHITE


def test_it_has_the_annotations_not_saved_yet(tmp_path: Path) -> None:
    document = OpenDocument.open(make_squares_pdf(tmp_path / "squares.pdf"))
    line = (100.0, 300.0, 200.0, 300.0)
    made = new_annotation(Kind.ARROW, 0, (100, 295, 200, 305), (0.0, 0.0, 1.0), "", line=line)
    document.execute(AddAnnotations(document, [made]))
    around = (110, 290, 150, 310)
    colors = {color for _count, color in picture_of(document, tmp_path / "work", around).getcolors() or []}
    assert BLUE in colors
    document.undo()
    assert [color for _count, color in picture_of(document, tmp_path / "work", around).getcolors() or []] == [WHITE]


def test_it_has_the_values_of_the_form_not_saved_yet(tmp_path: Path) -> None:
    document = OpenDocument.open(build_form(tmp_path / "form.pdf"))
    notes = next(field for field in document.form_fields if field.name == "notes")
    left, top, right, bottom = notes.widgets[0].rectangle
    before = picture_of(document, tmp_path / "work", (left, top, right, bottom))
    document.execute(SetFieldValue(document, notes, "Hello"))
    assert picture_of(document, tmp_path / "work", (left, top, right, bottom)).tobytes() != before.tobytes()


def test_a_pdf_with_a_password_gives_pictures_too(tmp_path: Path) -> None:
    path = make_pdf_with_password(tmp_path / "locked.pdf", "extract")
    document = OpenDocument.open(path, USER_PASSWORD)
    document.respect_permissions(True)
    assert picture_of(document, tmp_path / "work", (0, 0, INCH, INCH)).size == (300, 300)


def test_a_pdf_that_may_not_be_copied_gives_none(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf_with_permissions(tmp_path / "locked.pdf", "print_lowres"))
    document.respect_permissions(True)
    with pytest.raises(ValueError, match="copying"):
        document.page_plan(0, tmp_path / "page.pdf")
    assert not (tmp_path / "page.pdf").exists()


@pytest.mark.parametrize("size", [(2384.0, 3370.0), (230.0, 14400.0), (14400.0, 14400.0)])
def test_very_large_areas_have_a_lower_resolution(size: tuple[float, float]) -> None:
    """The page of a poster, a receipt some meters long and the largest page there can be."""
    resolution = resolution_for((0, 0, *size))
    width, height = (side / INCH * resolution for side in size)
    assert 72 <= resolution < 300 or size == (14400.0, 14400.0)
    assert width * height <= MAX_PIXELS * 1.001
    assert max(width, height) <= MAX_SIDE + 1
