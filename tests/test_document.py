"""Opening a PDF in the document layer: title, pages, labels and protection."""

from pathlib import Path

import pikepdf
import pytest

from penfold.document.access_permissions import AccessPermissions
from penfold.document.document import OpenDocument
from penfold.document.forms import Option
from penfold.document.history import Change
from penfold.document.saving import save
from penfold.errors import (
    DamagedPdfError,
    DocumentOpenError,
    EmptyFileError,
    MissingFileError,
    NotPdfError,
    PasswordRequiredError,
)
from tests.sample_pdfs import (
    BROKEN_TEXT_READ,
    PERMISSIONS,
    make_pdf,
    make_pdf_with_broken_texts,
    make_pdf_with_permissions,
    make_signed_pdf,
)


@pytest.fixture
def labelled_document(tmp_path: Path) -> OpenDocument:
    path = make_pdf(
        tmp_path / "book.pdf",
        page_count=5,
        title="  A Book  ",
        label_ranges=[(0, pikepdf.Dictionary(S=pikepdf.Name.r)), (2, pikepdf.Dictionary(S=pikepdf.Name.D))],
    )
    return OpenDocument.open(path)


def test_opens_a_pdf_and_reads_what_the_header_shows(labelled_document: OpenDocument) -> None:
    assert labelled_document.file_name == "book.pdf"
    assert labelled_document.title == "A Book"
    assert labelled_document.page_count == 5
    assert labelled_document.has_page_labels
    assert [labelled_document.page_label(index) for index in range(5)] == ["i", "ii", "1", "2", "3"]
    assert not labelled_document.denies_anything


def test_without_title_or_labels(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf", title=" "))
    assert document.title is None
    assert not document.has_page_labels
    assert document.page_label(2) == "3"


@pytest.mark.parametrize(
    ("typed", "expected"),
    [("ii", 1), ("II", 1), ("1", 2), (" 3 ", 4), ("5", 4), ("6", None), ("x", None), ("", None), ("0", None)],
)
def test_page_box_finds_labels_before_numbers(
    labelled_document: OpenDocument, typed: str, expected: int | None
) -> None:
    assert labelled_document.find_page(typed) == expected


@pytest.mark.parametrize(("typed", "expected"), [("1", 0), ("3", 2), ("4", None), ("-1", None), ("²", None)])
def test_page_box_finds_numbers_without_labels(tmp_path: Path, typed: str, expected: int | None) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf"))
    assert document.find_page(typed) == expected


def test_encrypted_pdf_without_open_password_opens_with_its_permissions(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf_with_permissions(tmp_path / "locked.pdf", "print_lowres", "modify_form"))
    assert document.denies_anything
    assert document.access_permissions == AccessPermissions(annotate=False, assemble=False, copy=False, modify=False)
    assert document.access_permissions.denied == ["annotate", "assemble", "copy", "modify"]
    assert document.page_count == 3


def test_an_encrypted_pdf_that_allows_everything_denies_nothing(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf_with_permissions(tmp_path / "open.pdf", *PERMISSIONS))
    assert not document.denies_anything


def test_pdf_with_open_password_is_refused(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "secret.pdf", passwords=("owner", "user"))
    with pytest.raises(PasswordRequiredError):
        OpenDocument.open(path)


@pytest.mark.parametrize(
    ("content", "kind"),
    [(None, MissingFileError), (b"", EmptyFileError), (b"not a PDF at all", NotPdfError)],
)
def test_missing_or_damaged_file_is_reported(
    tmp_path: Path, content: bytes | None, kind: type[DocumentOpenError]
) -> None:
    path = tmp_path / "broken.pdf"
    if content is not None:
        path.write_bytes(content)
    with pytest.raises(kind):
        OpenDocument.open(path)


def test_anything_unexpected_while_reading_is_a_pdf_that_cannot_be_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A PDF damaged in a way not tolerated yet, say: whoever opens it says that it could not, and its copy goes."""
    from tests.test_sources import failing_with, record_private_copies

    copies = record_private_copies(monkeypatch)
    error = AttributeError("'NoneType' object has no attribute 'is_indirect'")
    monkeypatch.setattr("penfold.document.document.read_annotations", failing_with(error))
    with pytest.raises(DamagedPdfError) as raised:
        OpenDocument.open(make_pdf(tmp_path / "plain.pdf"))
    assert raised.value.__cause__ is error
    assert copies
    assert not any(folder.exists() for folder in copies)


def test_texts_that_say_they_are_utf_8_and_are_not_all_utf_8_are_read_as_they_can_be(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf_with_broken_texts(tmp_path / "broken.pdf"))
    assert document.title == BROKEN_TEXT_READ
    assert document.properties().language == BROKEN_TEXT_READ
    assert document.page_label(0) == f"{BROKEN_TEXT_READ}1"
    assert [(item.title, item.page) for item in document.bookmarks] == [(BROKEN_TEXT_READ, None)]
    assert [item.text for item in document.annotations] == [BROKEN_TEXT_READ]
    [field] = document.form_fields
    assert (field.name, field.value) == (BROKEN_TEXT_READ, (BROKEN_TEXT_READ,))  # A list: what it has chosen.
    assert field.options == (Option(value=BROKEN_TEXT_READ, label=BROKEN_TEXT_READ),)


def test_dates_a_day_or_more_off_utc_are_read_as_not_given(tmp_path: Path) -> None:
    """No time zone is that far off, though some programs write it: the PDF opens as if they were not there."""
    path = make_signed_pdf(tmp_path / "signed.pdf")
    day_off = pikepdf.String("D:20240101120000+24'00'")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.docinfo["/CreationDate"] = pdf.docinfo["/ModDate"] = day_off
        pdf.Root.AcroForm.Fields[0].V.M = day_off
        note = pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Text, Rect=[10, 10, 30, 30])
        note.CreationDate = note.M = day_off
        pdf.pages[1].obj.Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(note)]))
        pdf.save(path)
    document = OpenDocument.open(path)
    information = document.properties().information
    assert (information.created, information.modified) == (None, None)
    assert [signature.signed_at for signature in document.signatures] == [None]
    assert [(item.created, item.modified) for item in document.annotations] == [(None, None)]


def test_destinations_named_in_a_tree_written_wrong_lead_nowhere(tmp_path: Path) -> None:
    """As in a tree whose names and destinations do not pair up: the PDF opens, and is saved with them as they were."""
    path = make_pdf(tmp_path / "broken.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        names = pikepdf.Array([pikepdf.String("chapter")])  # A destination should follow its name.
        pdf.Root.Names = pikepdf.Dictionary(Dests=pikepdf.Dictionary(Names=names))
        bookmark = pdf.make_indirect(pikepdf.Dictionary(Title="Chapter", Dest=pikepdf.String("chapter")))
        pdf.Root.Outlines = pdf.make_indirect(pikepdf.Dictionary(First=bookmark, Last=bookmark, Count=1))
        bookmark.Parent = pdf.Root.Outlines
        pdf.Root.OpenAction = pikepdf.String("chapter")
        pdf.save(path)
    document = OpenDocument.open(path)
    assert [(item.title, item.page) for item in document.bookmarks] == [("Chapter", None)]
    assert document.requested_opening is None
    save(document.save_plan())
    with pikepdf.open(path) as pdf:
        assert pdf.Root.Names.Dests.Names == names
        assert pdf.Root.OpenAction == "chapter"


def test_labels_follow_the_pages_when_they_move(labelled_document: OpenDocument) -> None:
    labelled_document.pages.reverse()
    assert [labelled_document.page_label(index) for index in range(5)] == ["3", "2", "1", "ii", "i"]
    assert labelled_document.find_page("ii") == 3


def test_pages_without_labels_are_named_by_their_position(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf"))
    del document.pages[0]
    assert document.page_count == 2
    assert [document.page_label(index) for index in range(2)] == ["1", "2"]


def test_a_document_that_ignores_permissions_allows_everything_and_says_so(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf_with_permissions(tmp_path / "locked.pdf"))
    changes: list[Change] = []
    document.add_listener(changes.append)
    assert (document.denies_anything, document.ignores_permissions) == (True, False)
    document.respect_permissions(False)
    assert (document.permissions, document.denies_anything) == (AccessPermissions(), False)
    assert document.ignores_permissions
    assert document.access_permissions.denied == ["print", "fill_forms", "annotate", "assemble", "copy", "modify"]
    document.respect_permissions(False)
    document.respect_permissions(True)
    assert (document.denies_anything, document.ignores_permissions) == (True, False)
    assert changes == [Change.PERMISSIONS, Change.PERMISSIONS]
    document.close()
