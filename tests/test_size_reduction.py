"""Reducing the size of a document: its images, in new versions of its PDFs, the edit that does it, and the estimate."""

import io
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pikepdf
import pytest
from PIL import Image

from penfold.document.annotations import Annotation, Kind, managed_copy, new_annotation
from penfold.document.commands.annotations import AddAnnotations, ChangeAnnotation, DeleteAnnotations
from penfold.document.commands.pages import DeletePages
from penfold.document.commands.size import ReduceSize
from penfold.document.document import OpenDocument, PdfToMerge
from penfold.document.image_files import image_from_file
from penfold.document.page_images import UsedImages
from penfold.document.pdf_a import read_pdf_a
from penfold.document.saving import save
from penfold.document.size_reduction import (
    ReducedDocument,
    SizeChange,
    SizeEstimator,
    SizeReductionError,
    reduce_size,
)
from penfold.document.smaller_images import ImageColor, ImageQuality, Reduction
from tests.sample_pdfs import (
    declare_pdf_a,
    make_pdf,
    make_pdf_with_permissions,
    make_pdf_with_photos,
    make_signed_pdf,
)

COLOR = Reduction(ImageColor.COLOR, ImageQuality.MEDIUM)
GRAYSCALE = Reduction(ImageColor.GRAYSCALE, ImageQuality.MEDIUM)
BLACK_AND_WHITE = Reduction(ImageColor.BLACK_AND_WHITE, ImageQuality.MEDIUM)
# The pixels a side of a photo of an inch once reduced with the medium quality.
MEDIUM_SIDE = 150


@pytest.fixture
def opened() -> Iterator[Callable[[Path], OpenDocument]]:
    """Open documents that are closed at the end."""
    documents: list[OpenDocument] = []

    def open_document(path: Path, password: str = "") -> OpenDocument:
        documents.append(OpenDocument.open(path, password))
        return documents[-1]

    yield open_document
    for document in documents:
        document.close()


def reduced(document: OpenDocument, reduction: Reduction = COLOR) -> ReducedDocument:
    """What reducing a document makes."""
    made = reduce_size(document.reduce_plan(), reduction)
    assert made is not None
    return made


def reduce(document: OpenDocument, reduction: Reduction = COLOR) -> SizeChange:
    """Reduce a document as the window does: as an edit."""
    made = reduced(document, reduction)
    document.execute(ReduceSize(document, made))
    return made.size


def photo(pdf: pikepdf.Pdf, page: int = 0) -> pikepdf.Object:
    """The photo of a page (sample_pdfs.make_pdf_with_photos)."""
    return pdf.pages[page].Resources.XObject.Photo


def sides(document: OpenDocument, source: int = 0) -> list[int]:
    """The pixels a side of the photo of each page of a source."""
    pdf = document.sources.pdf(source)
    return [int(photo(pdf, page).Width) for page in range(len(pdf.pages))]


def saved(document: OpenDocument, path: Path) -> Path:
    save(document.save_plan(path))
    return path


def test_the_photos_of_every_page_get_smaller_and_undoing_gives_them_back(
    tmp_path: Path, opened: Callable[[Path], OpenDocument]
) -> None:
    path = make_pdf_with_photos(tmp_path / "photos.pdf", 3)
    document = opened(path)
    size = reduce(document)
    assert sides(document) == [MEDIUM_SIDE] * 3
    assert size.before == path.stat().st_size
    assert size.percentage < -80
    assert document.is_modified
    # The size told is the one the file has.
    assert saved(document, tmp_path / "reduced.pdf").stat().st_size == pytest.approx(size.after, abs=100)
    document.undo()
    assert sides(document) == [600] * 3
    assert document.last_edit is None
    assert saved(document, tmp_path / "undone.pdf").stat().st_size == pytest.approx(size.before, rel=0.02)
    document.redo()
    assert sides(document) == [MEDIUM_SIDE] * 3


def test_only_the_images_change(tmp_path: Path, opened: Callable[[Path], OpenDocument]) -> None:
    path = make_pdf_with_photos(tmp_path / "photos.pdf")
    document = opened(path)
    reduce(document, GRAYSCALE)
    with pikepdf.open(path) as before:
        after = document.sources.pdf(0)
        assert after.pages[0].Contents.read_bytes() == before.pages[0].Contents.read_bytes()
        assert photo(after).ColorSpace == pikepdf.Name.DeviceGray


def test_reducing_again_changes_nothing(tmp_path: Path, opened: Callable[[Path], OpenDocument]) -> None:
    document = opened(make_pdf_with_photos(tmp_path / "photos.pdf", 2))
    reduce(document)
    again = reduced(opened(saved(document, tmp_path / "reduced.pdf")))
    assert again.versions == {}
    assert again.size.percentage == 0
    assert not again.is_changed


def test_a_document_without_images_is_only_compacted(tmp_path: Path, opened: Callable[[Path], OpenDocument]) -> None:
    document = opened(make_pdf(tmp_path / "blank.pdf", 60))
    made = reduced(document)
    assert made.versions == {}
    assert made.compact
    assert made.is_changed
    assert made.size.after < made.size.before
    document.execute(ReduceSize(document, made))
    assert document.save_plan().compact
    assert document.extract_plan([0], tmp_path / "one.pdf").compact
    assert saved(document, tmp_path / "compact.pdf").stat().st_size == pytest.approx(made.size.after, abs=100)
    document.undo()
    assert not document.save_plan().compact


@pytest.mark.parametrize("part", ["1", "2"])
def test_a_pdf_a_is_reduced_as_any_other(tmp_path: Path, opened: Callable[[Path], OpenDocument], part: str) -> None:
    """Also one of the first part, whose standard forbids compacting it: reduced, it is a PDF/A no more."""
    document = opened(declare_pdf_a(make_pdf(tmp_path / "archived.pdf", 60), part))
    estimator = SizeEstimator(document.reduce_plan())
    estimated = estimator.estimate(COLOR)
    estimator.close()
    made = reduced(document)
    assert made.compact
    assert estimated == made.size
    assert made.size.after < made.size.before
    document.execute(ReduceSize(document, made))
    target = saved(document, tmp_path / "reduced.pdf")
    assert target.stat().st_size == pytest.approx(made.size.after, abs=100)
    with pikepdf.open(target) as pdf:
        assert read_pdf_a(pdf) is None


def test_a_document_with_a_password_keeps_it(tmp_path: Path, opened: Callable[..., OpenDocument]) -> None:
    path = tmp_path / "locked.pdf"
    make_pdf_with_photos(path)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.save(path, encryption=pikepdf.Encryption(owner="owner", user="user"))
    document = opened(path, "user")
    document.respect_permissions(False)
    reduce(document)
    target = saved(document, tmp_path / "reduced.pdf")
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(target)
    with pikepdf.open(target, password="user") as pdf:
        assert int(photo(pdf).Width) == MEDIUM_SIDE


def test_the_size_now_of_a_document_with_changes_is_the_one_it_would_have(
    tmp_path: Path, opened: Callable[[Path], OpenDocument]
) -> None:
    path = make_pdf_with_photos(tmp_path / "photos.pdf", 4)
    document = opened(path)
    document.execute(DeletePages(document, [1, 2, 3]))
    size = reduce(document)
    assert size.before < path.stat().st_size / 2
    assert sides(document) == [MEDIUM_SIDE, 600, 600, 600]  # Those of the pages deleted are left as they are.


def test_a_merged_document_is_reduced_too(tmp_path: Path) -> None:
    files = [PdfToMerge(make_pdf_with_photos(tmp_path / f"{name}.pdf")) for name in ("one", "two")]
    files.append(PdfToMerge(make_pdf(tmp_path / "blank.pdf")))
    document = OpenDocument.merge(
        files, tmp_path / "merged.pdf", bookmark_per_file=False, keep_bookmarks=False, respect_permissions=True
    )
    made = reduced(document)
    assert sorted(made.versions) == [1, 2]  # The first source is the empty PDF it is built on; the last has no images.
    assert made.size.percentage < -80
    document.execute(ReduceSize(document, made))
    assert sides(document, 1) == sides(document, 2) == [MEDIUM_SIDE]
    document.close()


def test_the_images_inside_the_content_of_a_page_are_left_in_grays_too(
    tmp_path: Path, opened: Callable[[Path], OpenDocument]
) -> None:
    path = make_pdf(tmp_path / "inline.pdf", 1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        inline = b"BI /W 2 /H 2 /BPC 8 /CS /RGB ID " + b"\xff\x00\x00" * 4 + b" EI"
        pdf.pages[0].Contents = pdf.make_stream(b"q 72 0 0 72 100 400 cm " + inline + b" Q")
        pdf.save(path)
    document = opened(path)
    assert reduced(document, COLOR).versions == {}
    reduce(document, GRAYSCALE)
    [image] = document.sources.pdf(0).pages[0].Resources.XObject.as_dict().values()
    assert image.ColorSpace == pikepdf.Name.DeviceGray


def test_signed_or_without_permission_it_may_not_be_reduced(
    tmp_path: Path, opened: Callable[..., OpenDocument]
) -> None:
    with pytest.raises(ValueError, match="does not allow"):
        opened(make_signed_pdf(tmp_path / "signed.pdf")).reduce_plan()
    with pytest.raises(ValueError, match="does not allow"):
        opened(make_pdf_with_permissions(tmp_path / "locked.pdf", "print_highres")).reduce_plan()


# The images and stamps on the pages.


def photo_drawing(tmp_path: Path) -> bytes:
    """The drawing of a photo of 600 pixels a side inserted on a page."""
    path = tmp_path / "photo.jpg"
    Image.effect_noise((600, 600), 40).convert("RGB").save(path, quality=92)
    drawing, _size = image_from_file(path)
    return drawing


def drawing_side(annotation: Annotation) -> int:
    """The pixels a side of the photo in the drawing of an annotation."""
    with pikepdf.open(io.BytesIO(annotation.drawing)) as pdf:
        used = UsedImages()
        used.add_page(pdf.pages[0])
        [found] = used.images
        return int(found.image.Width)


def inserted(tmp_path: Path, side: float = 72.0) -> Annotation:
    drawing = photo_drawing(tmp_path)
    return new_annotation(Kind.IMAGE, 0, (100, 100, 100 + side, 100 + side), None, "Alex", drawing=drawing)


def test_an_image_put_on_a_page_is_reduced_as_large_as_it_is_shown(
    tmp_path: Path, opened: Callable[[Path], OpenDocument]
) -> None:
    document = opened(make_pdf(tmp_path / "blank.pdf", 1))
    small = inserted(tmp_path)
    large = new_annotation(Kind.IMAGE, 0, (0, 0, 144, 144), None, "Alex", drawing=small.drawing)
    note = new_annotation(Kind.COMMENT, 0, (10, 10, 30, 30), (1, 1, 0), "Alex")
    document.execute(AddAnnotations(document, [small, note, large]))
    size = reduce(document)
    # The same photo is reduced once, for the larger of the two; the annotation without a drawing stays itself.
    assert [drawing_side(item) for item in document.annotations if item.drawing] == [300, 300]
    assert document.annotations[1] is note
    assert size.percentage < -50
    document.undo()
    assert all(now is before for now, before in zip(document.annotations, [small, note, large], strict=True))
    document.undo()
    assert document.annotations == []


def test_an_image_of_the_pdf_is_the_small_one_if_it_changes_later(
    tmp_path: Path, opened: Callable[[Path], OpenDocument]
) -> None:
    source = opened(make_pdf(tmp_path / "blank.pdf", 2))
    source.execute(AddAnnotations(source, [inserted(tmp_path)]))
    document = opened(saved(source, tmp_path / "with-image.pdf"))
    [before] = document.annotations
    reduce(document)
    [after] = document.annotations
    assert (drawing_side(before), drawing_side(after)) == (600, MEDIUM_SIDE)
    document.execute(ChangeAnnotation(document, after, managed_copy(after)))
    size = saved(document, tmp_path / "changed.pdf").stat().st_size
    assert size < document.path.stat().st_size / 4
    document.undo()
    document.undo()
    assert document.annotations[0] is before


def test_the_image_of_an_annotation_deleted_is_left_out(tmp_path: Path, opened: Callable[[Path], OpenDocument]) -> None:
    source = opened(make_pdf(tmp_path / "blank.pdf", 1))
    source.execute(AddAnnotations(source, [inserted(tmp_path)]))
    document = opened(saved(source, tmp_path / "with-image.pdf"))
    document.execute(DeleteAnnotations(document, document.annotations))
    assert reduced(document).versions == {}


# How it goes: its progress, stopping it, and what goes wrong.


def folders() -> set[Path]:
    """The private folders of Penfold's documents."""
    return set(Path(tempfile.gettempdir()).glob("penfold-*"))


def test_it_tells_how_many_images_are_done(tmp_path: Path, opened: Callable[[Path], OpenDocument]) -> None:
    document = opened(make_pdf_with_photos(tmp_path / "photos.pdf", 7))
    told: list[tuple[int, int]] = []
    made = reduce_size(document.reduce_plan(), COLOR, lambda done, total: told.append((done, total)))
    assert made is not None
    made.close()
    assert told == [(done, 7) for done in range(8)]


@pytest.mark.parametrize("images_done", [0, 1, 7])
def test_stopped_it_leaves_nothing(tmp_path: Path, opened: Callable[[Path], OpenDocument], images_done: int) -> None:
    document = opened(make_pdf_with_photos(tmp_path / "photos.pdf", 7))
    before, done = folders(), [0]

    def progress(count: int, _total: int) -> None:
        done[0] = count

    assert reduce_size(document.reduce_plan(), COLOR, progress, lambda: done[0] >= images_done) is None
    assert folders() == before
    assert sides(document) == [600] * 7


def test_a_document_that_cannot_be_read_again_says_so(tmp_path: Path, opened: Callable[[Path], OpenDocument]) -> None:
    document = opened(make_pdf_with_photos(tmp_path / "photos.pdf"))
    plan = document.reduce_plan()
    document.sources.spans[0].path.write_bytes(b"damaged")
    before = folders()
    with pytest.raises(SizeReductionError):
        reduce_size(plan, COLOR)
    estimator = SizeEstimator(plan)
    with pytest.raises(SizeReductionError):
        estimator.estimate(COLOR)
    estimator.close()
    assert folders() == before


# The size told before reducing.


@pytest.mark.parametrize("reduction", [COLOR, GRAYSCALE, BLACK_AND_WHITE])
def test_the_estimate_is_about_the_size_it_will_have(
    tmp_path: Path, opened: Callable[[Path], OpenDocument], reduction: Reduction, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("penfold.document.size_reduction.PIXELS_TRIED", 0)  # Only some of the photos are tried.
    path = make_pdf_with_photos(tmp_path / "photos.pdf", 20, side=300)
    document = opened(path)
    document.execute(AddAnnotations(document, [inserted(tmp_path)]))
    estimator = SizeEstimator(document.reduce_plan())
    estimate = estimator.estimate(reduction)
    estimator.close()
    assert estimate is not None
    size = reduce(document, reduction)
    assert estimate.before == pytest.approx(size.before, abs=100)
    assert estimate.after == pytest.approx(size.after, rel=0.05)


def test_a_stopped_estimate_tells_nothing(tmp_path: Path, opened: Callable[[Path], OpenDocument]) -> None:
    estimator = SizeEstimator(opened(make_pdf_with_photos(tmp_path / "photos.pdf", 7)).reduce_plan())
    assert estimator.estimate(COLOR, lambda: True) is None
    assert estimator.estimate(COLOR) is not None
    estimator.close()


@pytest.mark.parametrize(
    ("before", "after", "percentage"),
    [(1000, 190, -81), (1000, 1000, 0), (1000, 998, 0), (1000, 1020, 2), (1000, 1, -99), (0, 0, 0)],
)
def test_the_percentage_is_what_it_changes(before: int, after: int, percentage: int) -> None:
    assert SizeChange(before, after).percentage == percentage
