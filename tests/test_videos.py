"""Videos on pages: read from a PDF with their file, opened or downloaded as an attachment's, locked and deleted."""

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pikepdf
import pytest

from penfold.document.annotations import LOCKED_FLAG, Annotation, AnnotationGroup, Kind, new_annotation
from penfold.document.attachments import AttachmentError
from penfold.document.commands.annotations import ChangeAnnotation, DeleteAnnotations
from penfold.document.document import OpenDocument
from penfold.document.saving import save
from penfold.document.videos import annotation_file, video_specification
from tests.sample_pdfs import make_pdf_with_page_attachment, make_pdf_with_video


@pytest.fixture
def document(tmp_path: Path) -> Iterator[OpenDocument]:
    opened = OpenDocument.open(make_pdf_with_video(tmp_path / "video.pdf"))
    yield opened
    opened.close()


def the_video(document: OpenDocument) -> Annotation:
    (found,) = document.annotations
    return found


def test_a_video_is_read_with_its_file(document: OpenDocument) -> None:
    found = the_video(document)
    assert (found.kind, found.subtype, found.group, found.text) == (
        Kind.VIDEO,
        "RichMedia",
        AnnotationGroup.OTHERS,
        "The experiment",
    )
    assert found.file is not None
    assert (found.file.name, found.file.mime_type, found.file.embedded) == ("clip.mp4", "video/mp4", True)
    assert (found.file.annotation, found.file.key) == ((0, 0), "page:0:0")
    assert document.attachment_data(found.file) == b"frames"


def test_it_is_not_drawn_nor_made_in_penfold(document: OpenDocument) -> None:
    assert not the_video(document).drawable  # The page shows the picture the PDF has for it.
    with pytest.raises(ValueError, match="does not make"):
        new_annotation(Kind.VIDEO, 0, (10, 10, 30, 30), None, "Iban")


def test_it_is_not_one_of_the_files_attached_to_the_pages(document: OpenDocument) -> None:
    assert document.page_attachments == []


def test_its_file_is_written_to_open_it_or_download_it(document: OpenDocument, tmp_path: Path) -> None:
    file = the_video(document).file
    assert file is not None
    document.write_attachment(file, tmp_path / "copy.mp4")
    assert (tmp_path / "copy.mp4").read_bytes() == b"frames"


def test_a_configuration_without_a_type_is_of_the_type_of_its_instance(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf_with_video(tmp_path / "untyped.pdf", content="untyped video"))
    assert the_video(document).kind is Kind.VIDEO
    document.close()


def test_a_sound_is_another_annotation(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf_with_video(tmp_path / "sound.pdf", content="Sound"))
    assert [(annotation.kind, annotation.file) for annotation in document.annotations] == [(Kind.OTHER, None)]
    document.close()


def test_a_video_only_named_is_not_inside(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf_with_video(tmp_path / "outside.pdf", file="outside"))
    found = the_video(document)
    assert found.kind is Kind.VIDEO
    assert found.file is not None
    assert not found.file.embedded
    with pytest.raises(AttachmentError):
        document.attachment_data(found.file)
    document.close()


def test_what_is_not_a_video_has_none() -> None:
    assert video_specification(pikepdf.Dictionary(Subtype=pikepdf.Name.RichMedia)) is None
    broken = pikepdf.Dictionary(
        Subtype=pikepdf.Name.RichMedia,
        RichMediaContent=pikepdf.Dictionary(Configurations=pikepdf.Array([1, pikepdf.Dictionary(Instances=3)])),
    )
    assert video_specification(broken) is None


def test_the_file_of_a_file_attachment_is_its_file_specification(tmp_path: Path) -> None:
    with pikepdf.open(make_pdf_with_page_attachment(tmp_path / "attached.pdf")) as pdf:
        item = pdf.pages[0].Annots[0]
        assert isinstance(item, pikepdf.Dictionary)
        assert annotation_file(item) == item.FS


def test_locked_and_saved_it_keeps_its_content(document: OpenDocument, tmp_path: Path) -> None:
    found = the_video(document)
    document.execute(ChangeAnnotation(document, found, replace(found, flags=found.flags | LOCKED_FLAG)))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    with pikepdf.open(target) as pdf:
        written = pdf.pages[0].Annots[0]
        assert isinstance(written, pikepdf.Dictionary)
        assert len(pdf.pages[0].Annots) == 1
        assert written.Subtype == pikepdf.Name.RichMedia
        assert int(written.F) & LOCKED_FLAG
        assert written.AP.N.read_bytes() == b"0.5 g 0 0 200 100 re f"
        specification = video_specification(written)
        assert specification is not None
        assert specification.EF.F.read_bytes() == b"frames"
    reopened = OpenDocument.open(target)
    assert the_video(reopened).locked
    reopened.close()


def test_deleted_it_leaves_its_page(document: OpenDocument, tmp_path: Path) -> None:
    document.execute(DeleteAnnotations(document, [the_video(document)]))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    with pikepdf.open(target) as pdf:
        assert "/Annots" not in pdf.pages[0] or len(pdf.pages[0].Annots) == 0


def test_the_panel_shows_it_as_a_video_with_its_file_name(document: OpenDocument) -> None:
    from penfold.ui.annotation_icons import KIND_ICONS, kind_names
    from penfold.ui.sidebar.annotations_view import _own_text

    found = the_video(document)
    assert (KIND_ICONS[found.kind], kind_names()[found.kind]) == ("camera-video-symbolic", "Video")
    assert _own_text(found) == "clip.mp4\nThe experiment"
    assert _own_text(replace(found, text="")) == "clip.mp4"
