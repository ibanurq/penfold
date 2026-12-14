"""Recognized text put on top of the pages, in new versions of their source PDFs, and the edit that does it."""

from pathlib import Path

import pikepdf
import pytest
from gi.repository import GLib, Poppler

from penfold.document.commands.text import AddTextLayers
from penfold.document.document import OpenDocument
from penfold.document.geometry import turn_point, turned_size
from penfold.document.history import Change
from penfold.document.saving import save
from penfold.document.sources import SourceFile, Sources, SourceSpan
from penfold.document.text_layers import TextLayer, TextLayerError, new_versions, write_with_text_layers
from tests.sample_pdfs import A4, make_pdf, make_text_only_pdf, source_spans

WORD = "Penfold"
# Where the word is on the page as it was read, from the top left corner, in points.
WORD_AT = (100.0, 150.0)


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
    shown = turned_size(A4, own_turn)  # As Poppler shows the page.
    read = turned_size(shown, turn)  # As it was read, with Penfold's turn too.
    layer = TextLayer(make_text_only_pdf(tmp_path / "text.pdf", read, WORD, WORD_AT), turn)
    target = tmp_path / "version.pdf"
    write_with_text_layers(source_spans(source)[0], {0: layer}, target)
    page = poppler_page(target)
    assert WORD in page.get_text()
    # The first letter, turned as it was read, is where the text-only PDF has it.
    x, y = turn_point(*first_letter(page), shown, turn)
    assert WORD_AT[0] <= x <= WORD_AT[0] + 12
    assert WORD_AT[1] <= y <= WORD_AT[1] + 12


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


def test_the_pictures_of_the_pages_are_read_again(tmp_path: Path) -> None:
    document, command = document_with_text(tmp_path)
    try:
        assert document.pictures(1) == []
        document._pictures[1] = [(0.0, 0.0, 1.0, 1.0)]  # As if they were read before the new version.
        document.execute(command)
        assert document.pictures(1) == []
    finally:
        document.close()
