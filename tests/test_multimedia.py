"""Multimedia on pages: read from a PDF with their file, opened or downloaded as an attachment's, locked and deleted."""

import io
import mimetypes
import wave
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Literal

import pikepdf
import pytest

from penfold.document.annotations import LOCKED_FLAG, Annotation, AnnotationGroup, Kind, new_annotation
from penfold.document.attachments import AttachmentError
from penfold.document.commands.annotations import ChangeAnnotation, DeleteAnnotations
from penfold.document.document import OpenDocument
from penfold.document.multimedia import MAX_RENDITION_DEPTH, Media, annotation_file, media_of
from penfold.document.saving import save
from tests.sample_pdfs import (
    make_pdf_with_3d,
    make_pdf_with_page_attachment,
    make_pdf_with_screen,
    make_pdf_with_sound,
    make_pdf_with_video,
)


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


@pytest.mark.parametrize(
    ("content", "kind"),
    [("Sound", Kind.SOUND), ("3D", Kind.OBJECT_3D), ("Flash", Kind.FLASH)],
)
def test_rich_media_of_other_content_is_of_its_type(
    tmp_path: Path, content: Literal["Sound", "3D", "Flash"], kind: Kind
) -> None:
    document = OpenDocument.open(make_pdf_with_video(tmp_path / "media.pdf", "content.bin", content=content))
    found = the_video(document)
    assert found.kind is kind
    assert found.file is not None
    assert (found.file.name, document.attachment_data(found.file)) == ("content.bin", b"frames")
    document.close()


def test_rich_media_of_an_unknown_content_is_another_annotation(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf_with_video(tmp_path / "unknown.pdf", content="Unknown"))
    assert [(annotation.kind, annotation.file) for annotation in document.annotations] == [(Kind.OTHER, None)]
    document.close()


@pytest.mark.parametrize(
    ("name", "content_type", "kind"),
    [
        ("talk.mp4", "video/mp4", Kind.VIDEO),
        ("talk.mp4", "audio/mpeg", Kind.SOUND),  # What the clip says wins.
        ("talk.webm", "", Kind.VIDEO),  # Else its name says it.
        ("talk.ogg", "", Kind.SOUND),
        ("talk.swf", "application/x-shockwave-flash", Kind.OTHER),
        ("talk.bin", "", Kind.OTHER),
    ],
)
def test_a_screen_is_a_video_or_a_sound_by_the_type_of_its_file(
    tmp_path: Path, name: str, content_type: str, kind: Kind
) -> None:
    document = OpenDocument.open(make_pdf_with_screen(tmp_path / "screen.pdf", name, content_type=content_type))
    found = the_video(document)
    assert (found.kind, found.subtype) == (kind, "Screen")
    if kind is not Kind.OTHER:
        assert found.file is not None
        assert (found.file.name, document.attachment_data(found.file)) == (name, b"frames")
    document.close()


@pytest.mark.parametrize(("selector", "additional"), [(True, False), (False, True)])
def test_a_screen_plays_what_a_selector_chooses_or_an_additional_action(
    tmp_path: Path, *, selector: bool, additional: bool
) -> None:
    path = make_pdf_with_screen(tmp_path / "screen.pdf", selector=selector, additional=additional)
    document = OpenDocument.open(path)
    found = the_video(document)
    assert found.kind is Kind.VIDEO
    assert found.file is not None
    assert document.attachment_data(found.file) == b"frames"
    document.close()


@pytest.mark.parametrize(
    ("file", "name", "shown"),
    [("outside", "lessons/class.mp4", "class.mp4"), ("web", "https://example.org/video.mp4?hd", None)],
)
def test_a_screen_whose_file_is_not_inside_names_it(
    tmp_path: Path, file: Literal["outside", "web"], name: str, shown: str | None
) -> None:
    document = OpenDocument.open(
        make_pdf_with_screen(tmp_path / "screen.pdf", name, file=file, content_type="video/mp4")
    )
    found = the_video(document)
    assert found.kind is Kind.VIDEO
    assert found.file is not None
    assert (found.file.name, found.file.embedded) == (shown or name, False)  # A web address, whole.
    document.close()


def test_a_sound_annotation_is_a_sound_made_a_wav_file(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf_with_sound(tmp_path / "sound.pdf"))
    found = the_video(document)
    assert (found.kind, found.subtype, found.text) == (Kind.SOUND, "Sound", "The experiment")
    assert found.file is not None
    assert (found.file.name, found.file.made, found.file.mime_type, found.file.embedded) == (
        "",  # It has no name of its own: the interface names it after its type.
        ".wav",
        # As the system names the type of WAV files: "audio/x-wav" on Debian, "audio/wav" on Windows.
        mimetypes.guess_type("sound.wav", strict=False)[0],
        True,
    )
    with wave.open(io.BytesIO(document.attachment_data(found.file))) as made:
        assert (made.getnchannels(), made.getsampwidth(), made.getframerate()) == (2, 2, 22050)
        assert made.readframes(-1) == bytes([1, 0, 2, 0, 3, 0, 4, 0])
    document.close()


def test_a_sound_that_cannot_be_made_a_wav_file_is_not_inside(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf_with_sound(tmp_path / "sound.pdf", bits=12))
    found = the_video(document)
    assert found.kind is Kind.SOUND
    assert found.file is not None
    assert not found.file.embedded  # Open and Download… are grayed out.
    with pytest.raises(AttachmentError):
        document.attachment_data(found.file)
    document.close()


@pytest.mark.parametrize(("file_format", "extension"), [("U3D", ".u3d"), ("PRC", ".prc"), ("Other", "")])
def test_a_3d_annotation_is_a_3d_object_with_its_stream_as_it_is(
    tmp_path: Path, file_format: str, extension: str
) -> None:
    document = OpenDocument.open(make_pdf_with_3d(tmp_path / "model.pdf", b"model", file_format=file_format))
    found = the_video(document)
    assert (found.kind, found.subtype) == (Kind.OBJECT_3D, "3D")
    assert found.file is not None
    assert (found.file.name, found.file.made, found.file.embedded) == ("", extension, True)
    assert document.attachment_data(found.file) == b"model"
    document.close()


def test_a_3d_annotation_may_have_its_stream_in_a_3d_reference(tmp_path: Path) -> None:
    path = make_pdf_with_3d(tmp_path / "model.pdf", b"model")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        annotation = pdf.pages[0].Annots[0]
        annotation["/3DD"] = pikepdf.Dictionary({"/Type": pikepdf.Name("/3DRef"), "/3DD": annotation["/3DD"]})
        pdf.save(path)
    document = OpenDocument.open(path)
    found = the_video(document)
    assert found.file is not None
    assert (found.kind, document.attachment_data(found.file)) == (Kind.OBJECT_3D, b"model")
    document.close()


def test_multimedia_is_not_drawn_nor_made_in_penfold(tmp_path: Path) -> None:
    for kind in (Kind.SOUND, Kind.OBJECT_3D, Kind.FLASH):
        with pytest.raises(ValueError, match="does not make"):
            new_annotation(kind, 0, (10, 10, 30, 30), None, "Iban")
    document = OpenDocument.open(make_pdf_with_sound(tmp_path / "sound.pdf"))
    assert not the_video(document).drawable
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


@pytest.mark.parametrize(
    "annotation",
    [
        pikepdf.Dictionary(Subtype=pikepdf.Name.RichMedia),
        pikepdf.Dictionary(
            Subtype=pikepdf.Name.RichMedia,
            RichMediaContent=pikepdf.Dictionary(Configurations=pikepdf.Array([1, pikepdf.Dictionary(Instances=3)])),
        ),
        pikepdf.Dictionary(Subtype=pikepdf.Name.Screen),
        pikepdf.Dictionary(Subtype=pikepdf.Name.Screen, A=pikepdf.Dictionary(S=pikepdf.Name.URI)),
        pikepdf.Dictionary(Subtype=pikepdf.Name.Screen, A=pikepdf.Dictionary(S=pikepdf.Name.Rendition, R=4)),
        pikepdf.Dictionary(Subtype=pikepdf.Name.Sound, Sound=pikepdf.Dictionary()),
        pikepdf.Dictionary({"/Subtype": pikepdf.Name("/3D"), "/3DD": pikepdf.Dictionary()}),
        pikepdf.Dictionary(Subtype=pikepdf.Name.Movie),
    ],
)
def test_what_plays_nothing_penfold_knows_is_no_media(annotation: pikepdf.Dictionary) -> None:
    assert media_of(annotation) is None


def test_a_selector_that_chooses_itself_is_not_followed_for_ever() -> None:
    pdf = pikepdf.new()
    selector = pdf.make_indirect(pikepdf.Dictionary(S=pikepdf.Name.SR))
    selector.R = pikepdf.Array([selector])
    action = pikepdf.Dictionary(S=pikepdf.Name.Rendition, R=selector)
    assert MAX_RENDITION_DEPTH > 1
    assert media_of(pikepdf.Dictionary(Subtype=pikepdf.Name.Screen, A=action)) is None


def test_the_first_configuration_with_a_file_is_what_rich_media_plays(tmp_path: Path) -> None:
    with pikepdf.open(make_pdf_with_video(tmp_path / "video.pdf")) as pdf:
        annotation = pdf.pages[0].Annots[0]
        assert isinstance(annotation, pikepdf.Dictionary)
        content = annotation.RichMediaContent
        video = content.Configurations[0]
        flash = pikepdf.Dictionary(Subtype=pikepdf.Name.Flash, Instances=pikepdf.Array())  # Without a file.
        content.Configurations = pikepdf.Array([flash, video])
        assert media_of(annotation) == Media("Video", video.Instances[0].Asset)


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
        specification = annotation_file(written)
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
