"""A PDF that declares itself as PDF/A: how it is read, and that no copy with changes goes on saying it."""

from collections.abc import Callable, Iterator
from pathlib import Path

import pikepdf
import pytest

from penfold.document.annotations import Kind, new_annotation
from penfold.document.commands.annotations import AddAnnotations
from penfold.document.commands.information import ChangeInformation
from penfold.document.commands.pages import AddPages, RotatePages
from penfold.document.document import OpenDocument, PdfToMerge
from penfold.document.pdf_a import read_pdf_a, remove_pdf_a
from penfold.document.properties import EditableInformation
from penfold.document.saving import save
from tests.sample_pdfs import declare_pdf_a, make_linearized_pdf, make_pdf, syntax_problems
from tests.sample_signatures import sign_pdf
from tests.test_document_information import information_of

Opener = Callable[[Path], OpenDocument]

XMP = """<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
 xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/" xmlns:dc="http://purl.org/dc/elements/1.1/">{}</rdf:RDF></x:xmpmeta>
<?xpacket end="w"?>"""
ENTRIES = "<pdfaid:part>2</pdfaid:part><pdfaid:conformance>B</pdfaid:conformance>"
TITLE = '<dc:title><rdf:Alt><rdf:li xml:lang="x-default">Report</rdf:li></rdf:Alt></dc:title>'
# The ways other programs have of writing it, and what it says.
WAYS = {
    "inside": (f'<rdf:Description rdf:about="">{TITLE}{ENTRIES}</rdf:Description>', "PDF/A-2b"),
    "as attributes": ('<rdf:Description rdf:about="" pdfaid:part="1" pdfaid:conformance="A"/>', "PDF/A-1a"),
    "about an identifier": (f'<rdf:Description rdf:about="uuid:1b2c">{ENTRIES}</rdf:Description>', "PDF/A-2b"),
    "about nothing": (f"<rdf:Description>{ENTRIES}</rdf:Description>", "PDF/A-2b"),
    "in two places": (
        '<rdf:Description rdf:about=""><pdfaid:part> 3 </pdfaid:part></rdf:Description>'
        '<rdf:Description rdf:about="" pdfaid:conformance="U"/>',
        "PDF/A-3u",
    ),
    "twice": (
        f'<rdf:Description rdf:about="">{ENTRIES}</rdf:Description>'
        '<rdf:Description rdf:about="" pdfaid:part="2" pdfaid:conformance="B"/>',
        "PDF/A-2b",
    ),
    "with a comment": (
        '<rdf:Description rdf:about=""><!-- which --><pdfaid:part><!-- one -->4</pdfaid:part></rdf:Description>',
        "PDF/A-4",
    ),
    "with its year and its amendment": (
        '<rdf:Description rdf:about="" pdfaid:part="4" pdfaid:rev="2020" pdfaid:conformance="F">'
        "<pdfaid:amd>2005</pdfaid:amd></rdf:Description>",
        "PDF/A-4f",
    ),
}
NONE = {
    "nothing": '<rdf:Description rdf:about=""/>',
    "only how far": '<rdf:Description rdf:about="" pdfaid:conformance="B"/>',
    "an empty part": '<rdf:Description rdf:about=""><pdfaid:part/></rdf:Description>',
    "of another document": (
        '<rdf:Description rdf:about=""><dc:source rdf:parseType="Resource">'
        f"<rdf:Description>{ENTRIES}</rdf:Description></dc:source></rdf:Description>"
    ),
}


@pytest.fixture
def opened() -> Iterator[Opener]:
    """What opens documents, closed when the test ends."""
    documents: list[OpenDocument] = []

    def open_document(path: Path) -> OpenDocument:
        documents.append(OpenDocument.open(path))
        return documents[-1]

    yield open_document
    for document in documents:
        document.close()


@pytest.fixture
def archived(tmp_path: Path) -> Path:
    """A PDF that declares itself as PDF/A-2b."""
    return declare_pdf_a(make_pdf(tmp_path / "report.pdf", title="Report"))


def with_metadata(descriptions: str) -> pikepdf.Pdf:
    pdf = pikepdf.new()
    pdf.add_blank_page()
    pdf.Root.Metadata = pdf.make_stream(XMP.format(descriptions).encode(), Type=pikepdf.Name.Metadata)
    return pdf


def declared(path: Path) -> str | None:
    """What a file written declares; nothing must be wrong in it."""
    with pikepdf.open(path) as pdf:
        assert syntax_problems(pdf) == []
        return read_pdf_a(pdf)


def turn(document: OpenDocument) -> None:
    document.execute(RotatePages(document, [0], 90))


def saved(document: OpenDocument, path: Path | None = None, *, flatten: bool = False) -> Path:
    """Save the document as the window does; a flattened copy is only exported."""
    plan = document.save_plan(path, flatten=flatten)
    assert save(plan) == 0
    if not flatten:
        document.mark_saved(plan)
    return plan.target


# How it is written in a PDF.


@pytest.mark.parametrize("way", WAYS)
def test_it_is_read_and_taken_out_however_it_is_written(way: str) -> None:
    descriptions, conformance = WAYS[way]
    with with_metadata(descriptions) as pdf:
        before = pdf.Root.Metadata.read_bytes()
        assert read_pdf_a(pdf) == conformance
        assert pdf.Root.Metadata.read_bytes() == before  # Only read.
        remove_pdf_a(pdf)
        assert read_pdf_a(pdf) is None
        assert b"pdfaid:" not in pdf.Root.Metadata.read_bytes().replace(b"xmlns:pdfaid", b"")
        assert pdf.Root.Metadata.Type == "/Metadata"


@pytest.mark.parametrize("way", NONE)
def test_a_pdf_that_does_not_declare_it_is_no_pdf_a(way: str) -> None:
    with with_metadata(NONE[way]) as pdf:
        assert read_pdf_a(pdf) is None


def test_taking_it_out_leaves_the_rest_of_the_metadata() -> None:
    descriptions, _conformance = WAYS["inside"]
    with with_metadata(descriptions) as pdf:
        remove_pdf_a(pdf)
        assert TITLE in pdf.Root.Metadata.read_bytes().decode()
        assert pdf.open_metadata()["dc:title"] == "Report"


def test_a_pdf_without_metadata_has_nothing_to_take_out() -> None:
    with pikepdf.new() as pdf:
        remove_pdf_a(pdf)
        assert "/Metadata" not in pdf.Root


# Saving.


@pytest.mark.parametrize("broken", [False, True])
def test_without_changes_it_is_copied_byte_for_byte(broken: bool, tmp_path: Path, opened: Opener) -> None:
    """Also one that is read from a copy written again, as its linearization is broken."""
    metadata = XMP.format(WAYS["inside"][0]).encode()
    path = make_linearized_pdf(tmp_path / "report.pdf", broken=broken, metadata=metadata)
    document = opened(path)
    assert document.sources.pdf(0).is_linearized is not broken
    for name in ("copy.pdf", "another.pdf"):
        assert saved(document, tmp_path / name).read_bytes() == path.read_bytes()
        assert (document.path.name, document.pdf_a) == (name, "PDF/A-2b")
        assert document.information.modified is None
        assert not document.is_modified


def test_with_changes_the_copy_no_longer_declares_it(archived: Path, tmp_path: Path, opened: Opener) -> None:
    before = archived.read_bytes()
    document = opened(archived)
    assert document.properties().pdf_a == "PDF/A-2b"
    document.execute(ChangeInformation(document, EditableInformation(title="Report 2")))
    copy = saved(document, tmp_path / "copy.pdf")
    assert declared(copy) is None
    assert archived.read_bytes() == before
    info, xmp = information_of(copy)
    assert info["/Title"] == xmp["{http://purl.org/dc/elements/1.1/}title"] == "Report 2"
    # The document is now that copy: neither what is shown of it nor what is saved next goes back to the declaration.
    assert document.pdf_a is None
    assert document.properties().pdf_a is None
    assert not document.is_modified
    assert declared(saved(document, tmp_path / "again.pdf")) is None


def test_undoing_what_was_saved_does_not_bring_it_back(archived: Path, tmp_path: Path, opened: Opener) -> None:
    document = opened(archived)
    turn(document)
    copy = saved(document, tmp_path / "copy.pdf")
    document.undo()
    assert document.is_modified
    assert not document.is_as_opened
    assert document.pdf_a is None
    assert declared(saved(document)) is None
    with pikepdf.open(copy) as pdf:
        assert "/Rotate" not in pdf.pages[0].obj


def test_undoing_before_saving_leaves_it_as_it_was(archived: Path, tmp_path: Path, opened: Opener) -> None:
    document = opened(archived)
    turn(document)
    document.undo()
    assert saved(document, tmp_path / "copy.pdf").read_bytes() == archived.read_bytes()
    assert document.pdf_a == "PDF/A-2b"


def test_what_changes_while_it_is_copied_is_still_to_be_saved(archived: Path, tmp_path: Path, opened: Opener) -> None:
    document = opened(archived)
    plan = document.save_plan(tmp_path / "copy.pdf")
    turn(document)
    save(plan)
    document.mark_saved(plan)
    assert document.is_modified
    assert document.pdf_a == "PDF/A-2b"
    assert declared(saved(document, tmp_path / "changed.pdf")) is None


def test_the_color_profile_stays(archived: Path, tmp_path: Path, opened: Opener) -> None:
    with pikepdf.open(archived, allow_overwriting_input=True) as pdf:
        profile = pikepdf.Dictionary(Type=pikepdf.Name.OutputIntent, S=pikepdf.Name.GTS_PDFA1)
        pdf.Root.OutputIntents = pikepdf.Array([profile])
        pdf.save(archived)
    document = opened(archived)
    turn(document)
    with pikepdf.open(saved(document, tmp_path / "copy.pdf")) as pdf:
        assert pdf.Root.OutputIntents[0].S == "/GTS_PDFA1"


def test_what_is_exported_does_not_declare_it(archived: Path, tmp_path: Path, opened: Opener) -> None:
    """Neither all its pages extracted, nor its flattened copy; the document goes on being what it was."""
    document = opened(archived)
    plan = document.extract_plan([0, 1, 2], tmp_path / "extracted.pdf")
    save(plan)
    assert declared(plan.target) is None
    assert declared(saved(document, tmp_path / "flattened.pdf", flatten=True)) is None
    assert document.pdf_a == "PDF/A-2b"
    assert saved(document, tmp_path / "copy.pdf").read_bytes() == archived.read_bytes()


def test_only_the_pdf_opened_counts(archived: Path, tmp_path: Path, opened: Opener) -> None:
    """Not those merged, nor those whose pages are added."""
    merged = OpenDocument.merge(
        [PdfToMerge(archived), PdfToMerge(archived)],
        tmp_path / "merged.pdf",
        bookmark_per_file=False,
        keep_bookmarks=False,
        respect_permissions=True,
    )
    assert merged.pdf_a is None
    assert declared(saved(merged)) is None
    merged.close()
    plain = opened(make_pdf(tmp_path / "plain.pdf"))
    plain.execute(AddPages(plain, plain.add_source(archived), 1))
    assert plain.pdf_a is None
    assert declared(saved(plain)) is None


def test_a_signed_one_keeps_it_when_annotated(archived: Path, tmp_path: Path, opened: Opener) -> None:
    """Taking it out would change more than annotations; only a file made of its pages leaves it out."""
    path = sign_pdf(archived)
    document = opened(path)
    note = new_annotation(Kind.COMMENT, 0, (50, 60, 70, 80), (1.0, 0.9, 0.2), "Alex", text="A note")
    document.execute(AddAnnotations(document, [note]))
    copy = saved(document, tmp_path / "annotated.pdf")
    assert copy.read_bytes().startswith(path.read_bytes())
    assert (declared(copy), document.pdf_a) == ("PDF/A-2b", "PDF/A-2b")
    plan = document.extract_plan([0], tmp_path / "extracted.pdf")
    save(plan)
    assert declared(plan.target) is None
