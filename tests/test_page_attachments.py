"""Files attached to a page, shown as an icon (file attachment annotations): reading, drawing and saving them."""

import hashlib
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pikepdf
import pytest

from penfold.document.annotations import Annotation, AnnotationGroup, Kind, managed_copy, new_annotation
from penfold.document.appearance import write_annotation
from penfold.document.attachments import AttachmentError, page_attachment
from penfold.document.commands.annotations import AddAnnotations, ChangeAnnotation, DeleteAnnotations
from penfold.document.commands.pages import AddPages
from penfold.document.document import OpenDocument
from penfold.document.page_frame import PageFrame
from penfold.document.saving import save
from tests.sample_pdfs import make_pdf, make_pdf_with_page_attachment

YELLOW = (0.976, 0.941, 0.42)
BLUE = (0.6, 0.757, 0.945)


@pytest.fixture
def document(tmp_path: Path) -> Iterator[OpenDocument]:
    opened = OpenDocument.open(make_pdf_with_page_attachment(tmp_path / "attached.pdf", page_count=2))
    yield opened
    opened.close()


def attachment_of(document: OpenDocument) -> Annotation:
    (found,) = [annotation for annotation in document.annotations if annotation.kind is Kind.FILE_ATTACHMENT]
    return found


def file_annotations(path: Path) -> list[dict[str, object]]:
    """The file attachment annotations of a saved PDF, page by page: their page, entries, file name and content."""
    found = []
    with pikepdf.open(path) as pdf:
        for number, page in enumerate(pdf.pages):
            annots = page.obj.get("/Annots")
            for item in annots.as_list() if isinstance(annots, pikepdf.Array) else []:
                if item.get("/Subtype") != "/FileAttachment":
                    continue
                specification = item.FS
                files = specification.EF
                stream = files.UF if "/UF" in files else files.F
                found.append(
                    {
                        "page": number,
                        "name": str(specification.UF),
                        "data": stream.read_bytes(),
                        "icon": str(item.Name),
                        "color": [round(float(value), 3) for value in item.C.as_list()],
                        "description": str(specification.Desc) if "/Desc" in specification else "",
                        "drawing": item.AP.N.read_bytes(),
                    }
                )
    return found


def a_file(tmp_path: Path, name: str, data: bytes = b"content") -> Path:
    path = tmp_path / "files" / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(data)
    return path


def new_attachment(document: OpenDocument, path: Path, page: int = 0) -> Annotation:
    """A file attachment made in Penfold on a page (a source index), with its file taken by the document."""
    file = document.take_file(path)
    return new_annotation(Kind.FILE_ATTACHMENT, page, (300, 300, 320, 320), YELLOW, "Alex", file=file)


# Reading.


def test_a_file_attached_to_a_page_is_read_with_its_annotation(document: OpenDocument) -> None:
    found = attachment_of(document)
    assert (found.page, found.group, found.text, found.author) == (0, AnnotationGroup.OTHERS, "See the figures", "Ana")
    assert found.file is not None
    assert (found.file.name, found.file.mime_type, found.file.embedded) == (
        "figures.xlsx",
        "application/vnd.ms-excel",
        True,
    )
    assert (found.file.annotation, found.file.key, found.file.renamed) == ((0, 0), "page:0:0", False)
    assert found.drawable
    assert document.attachment_data(found.file) == b"cells"


def test_a_file_only_named_is_not_inside(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf_with_page_attachment(tmp_path / "outside.pdf", file="outside"))
    found = attachment_of(document)
    assert found.file is not None
    assert not found.file.embedded
    with pytest.raises(AttachmentError):
        document.attachment_data(found.file)
    document.close()


def test_without_a_file_it_is_another_annotation(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf_with_page_attachment(tmp_path / "none.pdf", file="missing"))
    assert [(annotation.kind, annotation.file) for annotation in document.annotations] == [(Kind.OTHER, None)]
    document.close()


def test_a_file_specification_without_a_name_is_named_after_what_it_is() -> None:
    found = page_attachment(pikepdf.Dictionary(Type=pikepdf.Name.Filespec), 3, 1, locked=True)
    assert found is not None
    assert (found.name, found.embedded, found.locked, found.annotation) == ("attachment", False, False, (3, 1))
    assert page_attachment(pikepdf.Name.Nothing, 0, 0, locked=False) is None


# Writing.


def test_a_new_file_attachment_is_saved_as_the_standard_asks(document: OpenDocument, tmp_path: Path) -> None:
    made = new_attachment(document, a_file(tmp_path, "report.pdf", b"%PDF report"), page=1)
    document.execute(AddAnnotations(document, [made]))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    first, second = file_annotations(target)
    assert (first["page"], first["name"], first["icon"]) == (0, "figures.xlsx", "/PushPin")  # left as it was
    assert (second["page"], second["name"], second["data"], second["icon"]) == (
        1,
        "report.pdf",
        b"%PDF report",
        "/Paperclip",
    )
    assert second["color"] == list(YELLOW)
    with pikepdf.open(target) as pdf:
        (written,) = pdf.pages[1].Annots.as_list()
        assert int(written.F) == 20  # printed and upright, as a comment
        left, bottom, right, top = (float(value) for value in written.Rect.as_list())
        assert (right - left, top - bottom) == (20, 20)
        stream = written.FS.EF.F
        assert stream.Subtype == "/application/pdf"
        assert int(stream.Params.Size) == len(b"%PDF report")
        assert bytes(stream.Params.CheckSum) == hashlib.md5(b"%PDF report", usedforsecurity=False).digest()
        assert "/Popup" not in written
    reopened = OpenDocument.open(target)
    saved = [annotation for annotation in reopened.annotations if annotation.page == 1]
    assert saved[0].file is not None
    assert reopened.attachment_data(saved[0].file) == b"%PDF report"
    reopened.close()


def test_its_drawing_is_the_square_with_the_paperclip(document: OpenDocument, tmp_path: Path) -> None:
    document.execute(AddAnnotations(document, [new_attachment(document, a_file(tmp_path, "a.txt"))]))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    drawing = file_annotations(target)[-1]["drawing"]
    assert isinstance(drawing, bytes)
    square, paperclip = drawing.decode().split("\nh B\n")  # Filled and outlined, then the clip's line:
    assert square.startswith("0.976 0.941 0.42 rg 0 G 1.5 w 1 J 1 j")
    assert paperclip.startswith("1.65 w")
    assert paperclip.endswith("S")


def test_a_file_attachment_needs_its_file(tmp_path: Path) -> None:
    made = new_annotation(Kind.FILE_ATTACHMENT, 0, (10, 10, 30, 30), YELLOW, "Alex")
    assert made.file is None
    with pikepdf.open(make_pdf(tmp_path / "one.pdf", page_count=1)) as pdf, pytest.raises(ValueError, match="file"):
        write_annotation(pdf, made, pdf.pages[0], PageFrame.of(pdf.pages[0]))


def test_one_of_another_program_changed_keeps_its_file(document: OpenDocument, tmp_path: Path) -> None:
    found = attachment_of(document)
    document.execute(ChangeAnnotation(document, found, replace(managed_copy(found), color=BLUE)))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    (written,) = file_annotations(target)
    assert (written["name"], written["data"], written["description"]) == ("figures.xlsx", b"cells", "Figures")
    assert (written["icon"], written["color"]) == ("/Paperclip", list(BLUE))  # Penfold's drawing now


def test_one_of_another_program_renamed_keeps_its_drawing(document: OpenDocument, tmp_path: Path) -> None:
    found = attachment_of(document)
    assert found.file is not None
    renamed = replace(found, file=replace(found.file, name="cifras.xlsx"))
    assert renamed.changed_as_is
    document.execute(ChangeAnnotation(document, found, renamed))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    (written,) = file_annotations(target)
    assert (written["name"], written["data"], written["icon"]) == ("cifras.xlsx", b"cells", "/PushPin")
    assert written["drawing"] == b"0 1 0 rg 0 0 20 20 re f"
    with pikepdf.open(target) as pdf:
        assert str(pdf.pages[0].Annots[0].FS.F) == "cifras.xlsx"


@pytest.mark.parametrize("drawn_again", [False, True])
def test_renaming_one_leaves_that_of_the_document_that_is_the_same_file(tmp_path: Path, drawn_again: bool) -> None:
    path = make_pdf_with_page_attachment(tmp_path / "shared.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.Root.Names = pikepdf.Dictionary(EmbeddedFiles=pikepdf.Dictionary())
        names = pdf.Root.Names.EmbeddedFiles.Names = pikepdf.Array()
        names.append(pikepdf.String("figures.xlsx"))
        names.append(pdf.pages[0].obj.Annots[0].FS)
        pdf.save(path)
    document = OpenDocument.open(path)
    found = attachment_of(document)
    assert found.file is not None
    renamed = replace(found, file=replace(found.file, name="cifras.xlsx"))
    document.execute(ChangeAnnotation(document, found, managed_copy(renamed) if drawn_again else renamed))
    save(document.save_plan(tmp_path / "copy.pdf"))
    document.close()
    copied = OpenDocument.open(tmp_path / "copy.pdf")
    file = attachment_of(copied).file
    assert file is not None
    assert file.name == "cifras.xlsx"
    assert copied.attachment_data(file) == b"cells"
    assert [attachment.name for attachment in copied.attachments] == ["figures.xlsx"]
    copied.close()


def test_renamed_back_it_is_as_it_was_read(document: OpenDocument) -> None:
    found = attachment_of(document)
    assert found.file is not None
    renamed = replace(found, file=replace(found.file, name="cifras.xlsx"))
    document.execute(ChangeAnnotation(document, found, renamed))
    back = replace(renamed, file=replace(found.file))
    document.execute(ChangeAnnotation(document, renamed, back))
    assert not document.replaced_annotations


def test_one_changed_and_renamed_is_saved_with_its_new_name(document: OpenDocument, tmp_path: Path) -> None:
    found = attachment_of(document)
    assert found.file is not None
    changed = replace(managed_copy(found), file=replace(found.file, name="cifras.xlsx"))
    document.execute(ChangeAnnotation(document, found, changed))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    (written,) = file_annotations(target)
    assert (written["name"], written["data"], written["icon"]) == ("cifras.xlsx", b"cells", "/Paperclip")


def test_a_deleted_one_leaves_with_its_file(document: OpenDocument, tmp_path: Path) -> None:
    document.execute(DeleteAnnotations(document, [attachment_of(document)]))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    assert file_annotations(target) == []
    assert b"cells" not in target.read_bytes()


# Pages.


def test_extracted_pages_take_the_files_of_their_pages(document: OpenDocument, tmp_path: Path) -> None:
    document.execute(AddAnnotations(document, [new_attachment(document, a_file(tmp_path, "b.txt", b"bee"), page=1)]))
    save(document.extract_plan([1], tmp_path / "second.pdf"))
    assert [(item["name"], item["data"]) for item in file_annotations(tmp_path / "second.pdf")] == [("b.txt", b"bee")]
    save(document.extract_plan([0], tmp_path / "first.pdf"))
    assert [item["name"] for item in file_annotations(tmp_path / "first.pdf")] == ["figures.xlsx"]


def test_added_pages_bring_the_files_of_their_pages(document: OpenDocument, tmp_path: Path) -> None:
    other = make_pdf_with_page_attachment(tmp_path / "other.pdf", "other.csv", b"a,b")
    document.execute(AddPages(document, document.add_source(other), 0))
    added = [annotation for annotation in document.annotations if annotation.page == 2]
    assert added[0].file is not None
    assert (added[0].file.name, added[0].file.annotation) == ("other.csv", (2, 0))
    assert document.attachment_data(added[0].file) == b"a,b"
    document.execute(ChangeAnnotation(document, added[0], replace(managed_copy(added[0]), color=BLUE)))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    assert [(item["page"], item["name"], item["data"]) for item in file_annotations(target)] == [
        (0, "other.csv", b"a,b"),
        (1, "figures.xlsx", b"cells"),
    ]
