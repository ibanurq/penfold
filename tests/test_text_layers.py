"""Recognized text put on top of the pages, in new versions of their source PDFs, and the edit that does it."""

import itertools
from pathlib import Path

import pikepdf
import pytest
from gi.repository import GLib, Poppler

from penfold.document.bookmarks import Bookmark, read_bookmarks
from penfold.document.commands.pages import RotatePages
from penfold.document.commands.text import AddTextLayers
from penfold.document.document import OpenDocument
from penfold.document.geometry import turned_size
from penfold.document.history import Change
from penfold.document.page_frame import PageFrame
from penfold.document.pages import FULL_TURN
from penfold.document.saving import save
from penfold.document.sources import SourceFile, Sources, SourceSpan
from penfold.document.text_layers import TextLayer, TextLayerError, new_versions, write_with_text_layers
from penfold.recognition.skew import straightening_angle
from penfold.rendering.renderer import draw_page
from tests.sample_pdfs import A4, make_pdf, make_scanned_pdf, make_text_only_pdf, source_spans

WORD = "Penfold"
# Where the word is on the page as it was read, from the top left corner, in points.
WORD_AT = (100.0, 150.0)
# An A5 page on its side, in points: the size of the scans made of 1240 by 874 pixels at 150 pixels per inch.
A5_ACROSS = (595.2, 419.52)


def poppler_page(path: Path, index: int = 0, password: str = "") -> Poppler.Page:
    document = Poppler.Document.new_from_file(GLib.filename_to_uri(str(path.resolve()), None), password or None)
    return document.get_page(index)


def first_letter(page: Poppler.Page) -> tuple[float, float]:
    """The middle of the first letter of the page's text, as Poppler shows the page (with its own turn)."""
    text = page.get_text()
    found, boxes = page.get_text_layout()
    assert found
    box = boxes[text.index(WORD)]
    return (box.x1 + box.x2) / 2, (box.y1 + box.y2) / 2


def pictures(page: pikepdf.Page) -> dict[str, pikepdf.Object]:
    """The images a page's own resources hold, by name (what Page.images gave, deprecated since pikepdf 10.9)."""
    objects = page.Resources.XObject
    return {str(name): objects[name] for name in objects.keys() if objects[name].get("/Subtype") == pikepdf.Name.Image}  # noqa: SIM118 (a PDF dictionary)


def make_rotated_pdf(path: Path, own_turn: int) -> Path:
    """A blank A4 page with a turn of its own (/Rotate)."""
    make_pdf(path, page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.pages[0].Rotate = own_turn
        pdf.save(path)
    return path


@pytest.mark.parametrize("own_turn", [0, 90, 180, 270])
@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_the_text_goes_where_it_was_read(tmp_path: Path, own_turn: int, turn: int) -> None:
    source = make_rotated_pdf(tmp_path / "page.pdf", own_turn)
    read = turned_size(A4, own_turn + turn)  # As it was read: with its own turn and Penfold's.
    layer = TextLayer(make_text_only_pdf(tmp_path / "text.pdf", read, WORD, WORD_AT), turn)
    target = tmp_path / "version.pdf"
    write_with_text_layers(source_spans(source)[0], {0: layer}, target)
    with pikepdf.open(target) as pdf:
        assert PageFrame.of(pdf.pages[0]).rotation == (own_turn + turn) % FULL_TURN
    page = poppler_page(target)
    assert WORD in page.get_text()
    # The page shows as it was read, with Penfold's turn as its own: its first letter is where the text-only PDF has it.
    x, y = first_letter(page)
    assert WORD_AT[0] <= x <= WORD_AT[0] + 12
    assert WORD_AT[1] <= y <= WORD_AT[1] + 12


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_the_text_of_a_page_read_turned_can_be_selected(tmp_path: Path, turn: int) -> None:
    # Poppler selects badly text that is turned within its page (the selection skips lines and letters): the page keeps
    # Penfold's turn as its own, so that its text is upright, as on a page read without a turn.
    source = make_pdf(tmp_path / "page.pdf", page_count=1)
    lines = f"{WORD} reads scanned pages\nand finds their words\nuntil the last one"
    layer = TextLayer(make_text_only_pdf(tmp_path / "text.pdf", turned_size(A4, turn), lines, WORD_AT), turn)
    target = tmp_path / "version.pdf"
    write_with_text_layers(source_spans(source)[0], {0: layer}, target)
    page = poppler_page(target)
    text = page.get_text()
    found, boxes = page.get_text_layout()
    assert found
    first, last = boxes[text.index(WORD)], boxes[text.index("one") + 2]
    selection = Poppler.Rectangle()
    selection.x1, selection.y1 = (first.x1 + first.x2) / 2, (first.y1 + first.y2) / 2
    selection.x2, selection.y2 = (last.x1 + last.x2) / 2, (last.y1 + last.y2) / 2
    assert page.get_selected_text(Poppler.SelectionStyle.GLYPH, selection).split() == lines.split()


def test_a_page_read_straightened_is_straightened_and_keeps_its_picture(tmp_path: Path) -> None:
    lines = ["Penfold reads scanned pages and finds", "their words, straightening the crooked", "ones first"]
    source = make_scanned_pdf(tmp_path / "scan.pdf", [lines], tilt=2, size=(1240, 874))
    angle = straightening_angle(draw_page(poppler_page(source), 0, 150 / 72))
    assert angle == pytest.approx(-2, abs=0.05)
    layer = TextLayer(make_text_only_pdf(tmp_path / "text.pdf", A5_ACROSS, WORD, WORD_AT), 0, angle)
    target = tmp_path / "version.pdf"
    write_with_text_layers(source_spans(source)[0], {0: layer}, target)
    page = poppler_page(target)
    assert straightening_angle(draw_page(page, 0, 150 / 72)) == 0
    # The text is where it was read, not turned with the picture.
    x, y = first_letter(page)
    assert WORD_AT[0] <= x <= WORD_AT[0] + 12
    assert WORD_AT[1] <= y <= WORD_AT[1] + 12
    with pikepdf.open(source) as before, pikepdf.open(target) as after:
        [(name, picture)] = pictures(before.pages[0]).items()
        assert pictures(after.pages[0])[name].read_raw_bytes() == picture.read_raw_bytes()


def test_the_page_looks_the_same_and_keeps_its_annotations(tmp_path: Path) -> None:
    source = make_pdf(tmp_path / "page.pdf", page_count=2)
    with pikepdf.open(source, allow_overwriting_input=True) as pdf:
        note = pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Text, Rect=[10, 10, 30, 30])
        pdf.pages[1].Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(note)]))
        pdf.save(source)
    layer = TextLayer(make_text_only_pdf(tmp_path / "text.pdf", A4, WORD, WORD_AT))
    target = tmp_path / "version.pdf"
    write_with_text_layers(source_spans(source)[0], {1: layer}, target)
    with pikepdf.open(target) as pdf:
        assert len(pdf.pages) == 2
        assert len(pdf.pages[1].Annots) == 1
    assert not poppler_page(target, 0).get_text()
    assert WORD in poppler_page(target, 1).get_text()


def test_a_version_keeps_the_passwords_and_permissions(tmp_path: Path) -> None:
    span = SourceSpan(make_pdf(tmp_path / "locked.pdf", page_count=1, passwords=("owner", "user")), 0, 1, "user")
    layer = TextLayer(make_text_only_pdf(tmp_path / "text.pdf", A4, WORD, WORD_AT))
    target = tmp_path / "version.pdf"
    write_with_text_layers(span, {0: layer}, target)
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(target)
    with pikepdf.open(target, password="user") as pdf:
        assert not pdf.owner_password_matched
        assert not pdf.allow.modify_other
    with pikepdf.open(target, password="owner") as pdf:
        assert pdf.owner_password_matched
    assert WORD in poppler_page(target, password="user").get_text()


def test_a_text_only_pdf_that_cannot_be_read_is_an_error(tmp_path: Path) -> None:
    source = make_pdf(tmp_path / "page.pdf", page_count=1)
    broken = tmp_path / "text.pdf"
    broken.write_bytes(b"not a PDF")
    with pytest.raises(TextLayerError):
        write_with_text_layers(source_spans(source)[0], {0: TextLayer(broken)}, tmp_path / "version.pdf")


def test_new_versions_of_each_source_touched(tmp_path: Path) -> None:
    spans = source_spans(
        make_pdf(tmp_path / "first.pdf", page_count=2),
        make_pdf(tmp_path / "second.pdf", page_count=2),
        make_pdf(tmp_path / "third.pdf", page_count=2),
    )
    layer = TextLayer(make_text_only_pdf(tmp_path / "text.pdf", A4, WORD, WORD_AT))
    versions = new_versions(spans, {1: layer, 4: layer, 5: layer})
    try:
        assert sorted(versions) == [0, 2]
        assert WORD in poppler_page(versions[0].path, 1).get_text()
        assert not poppler_page(versions[0].path, 0).get_text()
        assert WORD in poppler_page(versions[2].path, 0).get_text()
        assert WORD in poppler_page(versions[2].path, 1).get_text()
        assert all(version.path.parent != tmp_path for version in versions.values())
    finally:
        for version in versions.values():
            version.close()


def test_a_version_must_have_the_same_pages(tmp_path: Path) -> None:
    sources = Sources(SourceFile(make_pdf(tmp_path / "three.pdf", page_count=3)))
    other = SourceFile(make_pdf(tmp_path / "two.pdf", page_count=2))
    try:
        with pytest.raises(ValueError, match="3 pages"):
            sources.replace(0, other)
    finally:
        other.close()
        sources.close()


def document_with_text(tmp_path: Path) -> tuple[OpenDocument, AddTextLayers]:
    """A document of two blank pages, and the edit that puts a word on its second one."""
    document = OpenDocument.open(make_pdf(tmp_path / "scan.pdf", page_count=2))
    layer = TextLayer(make_text_only_pdf(tmp_path / "text.pdf", A4, WORD, WORD_AT))
    return document, AddTextLayers(document, new_versions(document.sources.spans, {1: layer}), 1)


def test_the_edit_reads_the_pages_from_the_new_version_and_undoes_it(tmp_path: Path) -> None:
    document, command = document_with_text(tmp_path)
    opened = document.sources.spans[0].path
    changes: list[Change] = []
    document.add_listener(changes.append)
    try:
        document.execute(command)
        assert changes == [Change.PAGES]
        modified = [document.is_modified]
        version = document.sources.spans[0].path
        assert version != opened
        assert WORD in poppler_page(version, 1).get_text()
        assert len(document.sources.pdf(0).pages) == 2
        document.undo()
        assert document.sources.spans[0].path == opened
        modified.append(document.is_modified)
        assert modified == [True, False]
        document.redo()
        assert document.sources.spans[0].path == version
    finally:
        document.close()
    assert not opened.exists()
    assert not version.exists()


def test_a_page_read_turned_has_the_turn_as_its_own_and_looks_the_same(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "scan.pdf", page_count=2))
    try:
        document.execute(RotatePages(document, [1], 90))
        layer = TextLayer(make_text_only_pdf(tmp_path / "text.pdf", turned_size(A4, 90), WORD, WORD_AT), 90)
        command = AddTextLayers(document, new_versions(document.sources.spans, {1: layer}), 1)

        def turns() -> list[tuple[int, int]]:
            """The turn of each page of its own and Penfold's."""
            return [(document.own_rotation(page.source_index), page.rotation) for page in document.pages]

        document.execute(command)
        assert turns() == [(0, 0), (90, 0)]
        document.undo()
        assert turns() == [(0, 0), (0, 90)]
        document.redo()
        assert turns() == [(0, 0), (90, 0)]
    finally:
        document.close()


@pytest.mark.parametrize(("turn", "upright", "own"), [(0, 180, 180), (90, 90, 180), (270, 180, 90)])
def test_a_page_turned_upright_to_be_read_shows_upright(tmp_path: Path, turn: int, upright: int, own: int) -> None:
    """A page turned upright has its turn as its own, and Penfold's goes, as for a page read turned; but it shows it."""
    document = OpenDocument.open(make_pdf(tmp_path / "scan.pdf", page_count=1))
    try:
        if turn:
            document.execute(RotatePages(document, [0], turn))
        read = (turn + upright) % FULL_TURN
        layer = TextLayer(make_text_only_pdf(tmp_path / "text.pdf", turned_size(A4, read), WORD, WORD_AT), read)
        command = AddTextLayers(document, new_versions(document.sources.spans, {0: layer}), 1, {0: upright})
        page = document.pages[0]
        document.execute(command)
        assert (document.own_rotation(page.source_index), document.pages[0].rotation) == (own, 0)
        document.undo()
        assert (document.own_rotation(page.source_index), document.pages[0].rotation) == (0, turn)
    finally:
        document.close()


def test_the_text_is_saved_and_undoing_leaves_it_out(tmp_path: Path) -> None:
    document, command = document_with_text(tmp_path)
    try:
        document.execute(command)
        save(document.save_plan(tmp_path / "with text.pdf"))
        assert WORD in poppler_page(tmp_path / "with text.pdf", 1).get_text()
        document.undo()
        save(document.save_plan(tmp_path / "without.pdf"))
        assert not poppler_page(tmp_path / "without.pdf", 1).get_text()
    finally:
        document.close()


def add_chapters(path: Path) -> None:
    """Give a PDF of six pages an outline of six chapters of two sections each, every one leading somewhere else.

    Chapter n leads to page n, near its top; its sections, lower down the same page, the first through a GoTo action.
    """
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:

        def item(
            title: str, parent: pikepdf.Dictionary, page: pikepdf.Page, height: int, *, action: bool = False
        ) -> pikepdf.Dictionary:
            destination = pikepdf.Array([page.obj, pikepdf.Name.XYZ, None, height, None])
            leads = {"/A": pikepdf.Dictionary(S=pikepdf.Name.GoTo, D=destination)} if action else {"/Dest": destination}
            return pdf.make_indirect(pikepdf.Dictionary({"/Title": pikepdf.String(title), "/Parent": parent, **leads}))

        outlines = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Outlines))
        chapters = []
        for number, page in enumerate(pdf.pages, start=1):
            chapter = item(f"Chapter {number}", outlines, page, 800)
            first, second = (
                item(f"{number}.1", chapter, page, 600, action=True),
                item(f"{number}.2", chapter, page, 400),
            )
            first.Next, second.Prev = second, first
            chapter.First, chapter.Last, chapter.Count = first, second, -2
            chapters.append(chapter)
        for previous, following in itertools.pairwise(chapters):
            previous.Next, following.Prev = following, previous
        outlines.First, outlines.Last, outlines.Count = chapters[0], chapters[-1], len(chapters)
        pdf.Root.Outlines = outlines
        pdf.save(path)


def destinations(path: Path) -> list[tuple[str, int | None, float | None]]:
    """Where each bookmark of a PDF leads, from the top down: its title, page and height."""

    def flat(bookmarks: list[Bookmark]) -> list[Bookmark]:
        return [item for bookmark in bookmarks for item in (bookmark, *flat(bookmark.children))]

    with pikepdf.open(path) as pdf:
        return [(bookmark.title, bookmark.page, bookmark.top) for bookmark in flat(read_bookmarks(pdf))]


def test_the_bookmarks_lead_where_they_did_once_text_is_recognized(tmp_path: Path) -> None:
    """The new version numbers the objects of the PDF anew: the bookmarks keep their destinations all the same."""
    path = make_pdf(tmp_path / "book.pdf", page_count=6)
    add_chapters(path)
    document = OpenDocument.open(path)
    layer = TextLayer(make_text_only_pdf(tmp_path / "text.pdf", A4, WORD, WORD_AT))
    try:
        document.execute(AddTextLayers(document, new_versions(document.sources.spans, {0: layer}), 1))
        save(document.save_plan(tmp_path / "with text.pdf"))
    finally:
        document.close()
    assert destinations(tmp_path / "with text.pdf") == destinations(path)


def test_the_pictures_of_the_pages_are_read_again(tmp_path: Path) -> None:
    document, command = document_with_text(tmp_path)
    try:
        assert document.pictures(1) == []
        document._pictures[1] = [(0.0, 0.0, 1.0, 1.0)]  # As if they were read before the new version.
        document.execute(command)
        assert document.pictures(1) == []
    finally:
        document.close()
