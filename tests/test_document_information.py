"""Writing the document information: what Properties changes, undone as one edit and written when the PDF is saved."""

from datetime import UTC, datetime
from pathlib import Path

import pikepdf
import pytest

from penfold.document.commands.information import ChangeInformation
from penfold.document.document import OpenDocument, PdfToMerge
from penfold.document.history import Change
from penfold.document.properties import EditableInformation, pdf_date
from penfold.document.saving import save
from tests.sample_pdfs import make_pdf, make_signed_pdf


@pytest.fixture
def described_pdf(tmp_path: Path) -> Path:
    """A PDF with a title, an author and keywords in its document information, and XMP metadata with its title only."""
    path = make_pdf(tmp_path / "report.pdf", title="Annual Report")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.docinfo["/Author"] = "Ana Pérez"
        pdf.docinfo["/Keywords"] = "budget"
        pdf.docinfo["/Producer"] = "Some PDF library"
        pdf.docinfo["/CreationDate"] = "D:20261105120000+01'00'"
        with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as metadata:
            metadata["dc:title"] = "Annual Report"
            metadata["pdf:Producer"] = "Some PDF library"
        pdf.save(path)
    return path


def information_of(path: Path) -> tuple[dict[str, str], dict[str, object]]:
    """The document information of a PDF and its XMP metadata, as plain values."""
    with pikepdf.open(path) as pdf:
        info = {key: str(value) for key, value in pdf.docinfo.items()}
        metadata = pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False)
        xmp = {key: metadata[key] for key in metadata} if "/Metadata" in pdf.Root else {}
        return info, xmp


def test_a_change_is_one_edit_that_can_be_undone(described_pdf: Path) -> None:
    document = OpenDocument.open(described_pdf)
    seen: list[Change] = []
    document.add_listener(seen.append)
    document.execute(ChangeInformation(document, EditableInformation(title="Report 2026", author=None)))
    assert (document.title, document.information.author, document.information.keywords) == ("Report 2026", None, None)
    assert seen == [Change.INFORMATION]
    assert document.can_undo
    document.undo()
    assert (document.title, document.information.author) == ("Annual Report", "Ana Pérez")
    assert not document.is_modified
    assert document.properties().information.title == "Annual Report"


def test_saving_writes_what_changed_in_both_copies(described_pdf: Path, tmp_path: Path) -> None:
    document = OpenDocument.open(described_pdf)
    chosen = EditableInformation(title="Report 2026", author="Ana Pérez", subject="Money", keywords=None)
    document.execute(ChangeInformation(document, chosen))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    info, xmp = information_of(target)
    assert info["/Title"] == "Report 2026"
    assert info["/Subject"] == "Money"
    assert "/Keywords" not in info
    # What did not change is kept as it was, even what the XMP metadata does not have (pikepdf's sync would delete it).
    assert info["/Author"] == "Ana Pérez"
    assert (info["/Producer"], info["/CreationDate"]) == ("Some PDF library", "D:20261105120000+01'00'")
    assert xmp["{http://purl.org/dc/elements/1.1/}title"] == "Report 2026"
    assert xmp["{http://purl.org/dc/elements/1.1/}description"] == "Money"
    assert "{http://purl.org/dc/elements/1.1/}creator" not in xmp  # Unchanged: not added.
    assert xmp["{http://ns.adobe.com/pdf/1.3/}Producer"] == "Some PDF library"
    assert OpenDocument.open(target).title == "Report 2026"


def test_a_pdf_without_xmp_metadata_does_not_get_it(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "plain.pdf", title="Old")
    document = OpenDocument.open(path)
    document.execute(ChangeInformation(document, EditableInformation(title="New", author="Iñaki")))
    save(document.save_plan())
    info, xmp = information_of(path)
    assert (info["/Title"], info["/Author"], xmp) == ("New", "Iñaki", {})


def test_xmp_metadata_that_cannot_be_read_does_not_stop_saving(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "broken.pdf", title="Old")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.Root.Metadata = pikepdf.Stream(pdf, b"<x:xmpmeta><not closed")
        pdf.save(path, fix_metadata_version=False)  # pikepdf would replace it with empty metadata.
    document = OpenDocument.open(path)
    document.execute(ChangeInformation(document, EditableInformation(title="New")))
    save(document.save_plan())
    with pikepdf.open(path) as pdf:
        assert str(pdf.docinfo["/Title"]) == "New"


def test_saving_without_changes_only_says_when_it_was_modified(described_pdf: Path, tmp_path: Path) -> None:
    document = OpenDocument.open(described_pdf)
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    dates = {"/ModDate", "{http://ns.adobe.com/xap/1.0/}ModifyDate", "{http://ns.adobe.com/xap/1.0/}MetadataDate"}
    saved, opened = information_of(target), information_of(described_pdf)
    assert [{key: value for key, value in part.items() if key not in dates} for part in saved] == list(opened)


def test_extracted_pages_have_the_information_as_it_is_now(described_pdf: Path, tmp_path: Path) -> None:
    document = OpenDocument.open(described_pdf)
    document.execute(ChangeInformation(document, EditableInformation(title="Chapter", author="Ana Pérez")))
    target = tmp_path / "extracted.pdf"
    save(document.extract_plan([1], target))
    info, _xmp = information_of(target)
    assert (info["/Title"], info["/Author"]) == ("Chapter", "Ana Pérez")


def test_a_merged_document_can_be_given_a_title(described_pdf: Path, tmp_path: Path) -> None:
    merged = OpenDocument.merge(
        [PdfToMerge(described_pdf)],
        tmp_path / "merged.pdf",
        bookmark_per_file=False,
        keep_bookmarks=False,
        respect_permissions=True,
    )
    assert merged.title is None
    merged.execute(ChangeInformation(merged, EditableInformation(title="Both reports")))
    plan = merged.save_plan()
    save(plan)
    info, _xmp = information_of(plan.target)
    assert info["/Title"] == "Both reports"


def saved_dates(path: Path) -> tuple[datetime | None, object, object]:
    """When a PDF says it was modified: in its document information and in its XMP metadata (two dates)."""
    info, xmp = information_of(path)
    return (
        pdf_date(info["/ModDate"]) if "/ModDate" in info else None,
        xmp.get("{http://ns.adobe.com/xap/1.0/}ModifyDate"),
        xmp.get("{http://ns.adobe.com/xap/1.0/}MetadataDate"),
    )


def test_saving_says_when_it_was_modified_in_both_copies(described_pdf: Path, tmp_path: Path) -> None:
    document = OpenDocument.open(described_pdf)
    before = datetime.now(UTC).replace(microsecond=0)
    plan = document.save_plan(tmp_path / "saved.pdf")
    save(plan)
    assert plan.modified is not None
    assert before <= plan.modified <= datetime.now(UTC)
    written = plan.modified.isoformat()
    assert saved_dates(plan.target) == (plan.modified, written, written)
    info, xmp = information_of(plan.target)
    assert (info["/Producer"], info["/CreationDate"]) == ("Some PDF library", "D:20261105120000+01'00'")
    assert xmp["{http://ns.adobe.com/pdf/1.3/}Producer"] == "Some PDF library"


def test_after_saving_the_document_says_when_it_was_modified(described_pdf: Path) -> None:
    document = OpenDocument.open(described_pdf)
    assert document.properties().information.modified is None
    document.execute(ChangeInformation(document, EditableInformation(title="Report 2026")))
    plan = document.save_plan()
    save(plan)
    document.mark_saved(plan)
    assert document.properties().information.modified == plan.modified
    document.undo()  # The title goes back; the date stays, as it is in the file.
    assert (document.title, document.properties().information.modified) == ("Annual Report", plan.modified)


def test_extracting_and_flattening_say_when_too_but_printing_does_not(described_pdf: Path, tmp_path: Path) -> None:
    document = OpenDocument.open(described_pdf)
    extracted = document.extract_plan([0], tmp_path / "extracted.pdf")
    flattened = document.save_plan(tmp_path / "flattened.pdf", flatten=True)
    printed = document.print_plan(tmp_path / "printed.pdf", frozenset())
    for plan in (extracted, flattened, printed):
        save(plan)
    assert saved_dates(extracted.target)[0] == extracted.modified
    assert saved_dates(flattened.target)[0] == flattened.modified
    assert saved_dates(printed.target) == (None, None, None)
    assert document.properties().information.modified is None  # Exported copies: not the document's file.


def test_a_signed_pdf_is_copied_without_a_new_date(tmp_path: Path) -> None:
    path = make_signed_pdf(tmp_path / "signed.pdf")
    document = OpenDocument.open(path)
    plan = document.save_plan(tmp_path / "copy.pdf")
    save(plan)
    assert plan.modified is None
    assert plan.target.read_bytes() == path.read_bytes()
