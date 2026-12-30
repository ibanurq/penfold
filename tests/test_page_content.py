"""Links and text of the pages."""

from pathlib import Path

import cairo
import pikepdf
import pytest
from gi.repository import Poppler

from penfold.document.pages import Page
from penfold.rendering.layout import PageLayout
from penfold.rendering.page_content import ExternalTarget, InternalTarget, PageContent, Rectangle
from penfold.rendering.poppler_sources import PopplerSources
from penfold.ui.text_selection import PagePoint, TextSelection
from tests.sample_pdfs import make_pdf, source_spans

A4 = (595.0, 842.0)
LAYOUT = PageLayout([A4] * 3)
# The text boxes' font, which the tests need anyway; with the system's default font, Poppler may join words.
FONT = "Liberation Sans"


def make_text_pdf(path: Path) -> Path:
    """Three A4 pages with two lines of text each, and links on the first page."""
    surface = cairo.PDFSurface(str(path), *A4)
    context = cairo.Context(surface)
    context.select_font_face(FONT)
    context.set_font_size(12)
    for page in range(3):
        for line in range(2):
            context.move_to(72, 100 + line * 20)
            context.show_text(f"Page {page + 1} line {line + 1}")
        context.show_page()
    surface.finish()
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        annotations = [
            # To page 3, showing the height 600 points from its bottom.
            pikepdf.Dictionary(
                Type=pikepdf.Name.Annot,
                Subtype=pikepdf.Name.Link,
                Rect=[72, 700, 200, 720],
                Dest=pikepdf.Array([pdf.pages[2].obj, pikepdf.Name.XYZ, None, 600, None]),
            ),
            # To page 2, without a height.
            pikepdf.Dictionary(
                Type=pikepdf.Name.Annot,
                Subtype=pikepdf.Name.Link,
                Rect=[72, 650, 200, 670],
                Dest=pikepdf.Array([pdf.pages[1].obj, pikepdf.Name.Fit]),
            ),
            pikepdf.Dictionary(
                Type=pikepdf.Name.Annot,
                Subtype=pikepdf.Name.Link,
                Rect=[300, 700, 500, 720],
                A=pikepdf.Dictionary(S=pikepdf.Name.URI, URI=pikepdf.String("https://example.org/")),
            ),
            # Launching programs is never followed.
            pikepdf.Dictionary(
                Type=pikepdf.Name.Annot,
                Subtype=pikepdf.Name.Link,
                Rect=[300, 650, 500, 670],
                A=pikepdf.Dictionary(S=pikepdf.Name.Launch, F=pikepdf.String("program")),
            ),
        ]
        pdf.pages[0].Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(item) for item in annotations]))
        pdf.save(path)
    return path


@pytest.fixture
def content(tmp_path: Path) -> PageContent:
    path = make_text_pdf(tmp_path / "text.pdf")
    spans = source_spans(path)
    return PageContent(PopplerSources(lambda: spans))


def test_links_are_read_from_the_top_of_the_page(content: PageContent) -> None:
    by_target = {link.target: link.area for link in content.links(0)}
    assert by_target == {
        InternalTarget(2, 842 - 600): (72, 842 - 720, 200, 842 - 700),
        InternalTarget(1, None): (72, 842 - 670, 200, 842 - 650),
        ExternalTarget("https://example.org/"): (300, 842 - 720, 500, 842 - 700),
    }


def test_link_under_a_point(content: PageContent) -> None:
    link = content.link_at(0, 100, 130)
    assert link is not None
    assert link.target == InternalTarget(2, 242)
    assert content.link_at(0, 10, 10) is None
    assert content.link_at(1, 100, 130) is None


def test_selected_text_of_one_page(content: PageContent) -> None:
    selection = TextSelection(PagePoint(0, 95, 70), PagePoint(0, 125, 300))
    assert selection.text(content, LAYOUT) == "Page 1 line 1\nPage 1 line 2"


def test_selection_across_pages_takes_the_pages_in_between_whole(content: PageContent) -> None:
    selection = TextSelection(PagePoint(2, 125, 300), PagePoint(0, 115, 70))
    assert selection.page_selections([A4] * 3) == {
        0: (70, 115, 595.0, 842.0),
        1: (0.0, 0.0, 595.0, 842.0),
        2: (0.0, 0.0, 300, 125),
    }
    assert (
        selection.text(content, LAYOUT) == "Page 1 line 2\nPage 2 line 1\nPage 2 line 2\nPage 3 line 1\nPage 3 line 2"
    )


def test_double_click_selects_a_word(content: PageContent) -> None:
    point = PagePoint(0, 97, 120)  # In "line", in "Page 1 line 2"
    selection = TextSelection(point, point, Poppler.SelectionStyle.WORD)
    assert selection.text(content, LAYOUT) == "line"


def test_selection_rectangles_cover_the_text(content: PageContent) -> None:
    rectangles = content.selection_rectangles(0, (70, 95, 300, 105), Poppler.SelectionStyle.GLYPH)
    assert rectangles
    left, top, right, bottom = rectangles[0]
    assert left <= 72 < right
    assert top < 100 <= bottom


def test_text_in_areas_takes_nothing_from_the_next_line(content: PageContent) -> None:
    # An area around the first line that reaches into the second one, as highlight boxes often do.
    assert content.text_in_areas(0, [(70, 88, 400, 112)]) == "Page 1 line 1"


def make_columns_pdf(path: Path) -> Path:
    """An A4 page with two columns of three lines, side by side."""
    surface = cairo.PDFSurface(str(path), *A4)
    context = cairo.Context(surface)
    context.select_font_face(FONT)
    context.set_font_size(12)
    for column, x in (("Left", 72), ("Right", 320)):
        for line in range(3):
            context.move_to(x, 100 + line * 16)
            context.show_text(f"{column} column, line {line + 1}")
    surface.finish()
    return path


def letters(text: str, corner: tuple[float, float] = (0.0, 0.0), *, down: bool = False) -> list[Rectangle]:
    """The boxes of the letters of a text, 5 points wide and 10 tall, one after another across the page, or down it."""
    x, y = corner
    if down:
        return [(x, y + place * 5, x + 10, y + place * 5 + 5) for place in range(len(text))]
    return [(x + place * 5, y, x + place * 5 + 5, y + 10) for place in range(len(text))]


def test_the_text_of_an_area_is_that_of_its_column_line_by_line(tmp_path: Path) -> None:
    spans = source_spans(make_columns_pdf(tmp_path / "columns.pdf"))
    content = PageContent(PopplerSources(lambda: spans))
    assert content.text_in_area(0, (310, 90, 500, 120)) == "Right column, line 1\nRight column, line 2"
    assert content.text_in_area(0, (60, 105, 200, 140)) == "Left column, line 2\nLeft column, line 3"
    assert content.text_in_area(0, (0, 400, 595, 842)) == ""


def test_a_letter_is_in_an_area_when_its_centre_is(content: PageContent) -> None:
    content._texts[0] = ("one\ntwo", [*letters("one"), (15, 0, 15, 10), *letters("two", (0, 12))])
    assert content.text_in_area(0, (6, 0, 12, 30)) == "n\nw"
    assert content.text_in_area(0, (0, 0, 20, 16)) == "one"
    assert content.text_in_area(0, (0, 0, 20, 17)) == "one\ntwo"


@pytest.mark.parametrize("down", [False, True])
def test_the_cells_of_a_table_that_poppler_joins_are_told_apart(content: PageContent, down: bool) -> None:
    """On a line that goes down the page too, as when it is shown on its side."""
    boxes = [*letters("Ga", down=down), *letters("January", (0, 40) if down else (40, 0), down=down)]
    content._texts[0] = ("GaJanuary", boxes)
    assert content.text_in_area(0, (0, 0, 595, 842)) == "Ga January"
    # Letters a little apart are of the same word.
    content._texts[0] = ("To", [(0, 0, 5, 10), (7.5, 0, 12.5, 10)])
    assert content.text_in_area(0, (0, 0, 595, 842)) == "To"


def test_selection_on_a_turned_page_reads_the_text_under_it(content: PageContent) -> None:
    turned = PageLayout([A4] * 3, [Page(0, rotation=180)])
    # Turned upside down, the first lines are at the bottom of the page, read from right to left.
    selection = TextSelection(PagePoint(0, 842 - 95, 595 - 70), PagePoint(0, 842 - 125, 595 - 300))
    assert selection.text(content, turned) == "Page 1 line 1\nPage 1 line 2"


def test_links_of_an_added_pdf_lead_to_its_own_pages(tmp_path: Path) -> None:
    spans = source_spans(make_pdf(tmp_path / "opened.pdf", page_count=3), make_text_pdf(tmp_path / "added.pdf"))
    content = PageContent(PopplerSources(lambda: spans))
    targets = {link.target for link in content.links(3)}
    assert InternalTarget(5, 842 - 600) in targets  # its third page, after the three of the opened PDF
    assert content.links(0) == []
    selection = TextSelection(PagePoint(3, 95, 70), PagePoint(3, 125, 300))
    assert selection.text(content, PageLayout([A4] * 6)) == "Page 1 line 1\nPage 1 line 2"
