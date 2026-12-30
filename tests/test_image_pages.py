"""Pages made of image files: their size, where the picture goes in them, and what they are merged with."""

from pathlib import Path

import pikepdf
import pytest
from PIL import Image

from penfold.document.document import OpenDocument, PdfToMerge
from penfold.document.image_pages import (
    MARGIN,
    ImageToMerge,
    count_image_pages,
    is_image,
    lay_out,
    make_image_pages,
)
from penfold.document.page_frame import PageFrame
from penfold.document.pages import PaperSize
from penfold.errors import ImageOpenError
from tests.sample_pdfs import USER_PASSWORD, make_pdf, make_pdf_with_password
from tests.test_image_files import QUARTERS, close, drawn, picture, quarters, tiff_of, written

A4 = PaperSize.A4.value
A5 = PaperSize.A5.value
LYING_A4 = (A4[1], A4[0])


def made(files: list[PdfToMerge | ImageToMerge], folder: Path, before: tuple[float, float] | None = None) -> list[Path]:
    """The PDFs ready to be merged, made in a folder of their own."""
    folder.mkdir()
    ready = make_image_pages(files, folder, before=before, progress=lambda _done, _count: None, stopped=lambda: False)
    assert ready is not None
    return [file.path for file in ready]


def page_sizes(path: Path, password: str = "") -> list[tuple[int, int]]:
    """The sizes of the pages of a PDF, before their own turn, in whole points."""
    with pikepdf.open(path, password=password) as pdf:
        sizes = [PageFrame.of(page).size for page in pdf.pages]
    return [(round(width), round(height)) for width, height in sizes]


def pdf_of(path: Path, *sizes: tuple[float, float], turned: int = 0) -> Path:
    """A PDF with blank pages of some sizes, turned as it says."""
    with pikepdf.new() as pdf:
        for size in sizes:
            pdf.add_blank_page(page_size=size)
            pdf.pages[-1].obj.Rotate = turned
        pdf.save(path)
    return path


@pytest.mark.parametrize(
    ("size", "page", "fitted"),
    [
        ((3000, 4000), A4, (A4[0] - 2 * MARGIN, (A4[0] - 2 * MARGIN) / 3 * 4)),  # A photo: with its margin.
        ((4000, 3000), LYING_A4, ((A4[0] - 2 * MARGIN) / 3 * 4, A4[0] - 2 * MARGIN)),  # The page lies as it does.
        ((595.2, 841.92), A4, (595.2, 841.92)),  # A sheet scanned: the whole page.
        ((1190.4, 1683.84), A4, (595.18, 841.89)),  # The same, that says it is twice as big.
        ((226.8, 368.4), A4, (226.8, 368.4)),  # A receipt: as big as it is.
        ((300, 424.2), A4, (300, 424.2)),  # A small picture with the shape of the page: not made bigger.
        ((500, 500), A4, (500, 500)),  # Square: upright.
        ((580, 100), LYING_A4, (580, 100)),  # Lying, though it would fit in an upright page.
    ],
)
def test_a_picture_goes_in_the_middle_of_its_page(
    size: tuple[float, float], page: tuple[float, float], fitted: tuple[float, float]
) -> None:
    layout = lay_out(size, A4)
    assert layout.page == page
    assert layout.picture == pytest.approx(fitted, abs=0.05)
    left, bottom = layout.corner
    assert (left * 2 + layout.picture[0], bottom * 2 + layout.picture[1]) == pytest.approx(page)
    assert lay_out(size, LYING_A4) == layout  # Whichever way up the page around is.


@pytest.mark.parametrize("around", [(10, 800), (300, 20000)])
def test_among_pages_too_small_or_too_big_it_is_an_a4(around: tuple[float, float]) -> None:
    assert lay_out((100, 200), around).page == A4


def test_each_image_is_a_page_as_big_as_the_one_before(tmp_path: Path) -> None:
    """The one before, or the one after it if it goes first, as they are shown; between them, as the first."""
    photo = ImageToMerge(written(tmp_path, picture(), "photo.jpg"))  # Lying: 64 by 48.
    first = PdfToMerge(pdf_of(tmp_path / "first.pdf", (300, 400), (500, 700)))
    turned = PdfToMerge(pdf_of(tmp_path / "turned.pdf", (800, 600), (420, 350), turned=90))
    pages = [page_sizes(path) for path in made([photo, first, photo, photo, turned, photo], tmp_path / "one")]
    lying = [[(400, 300)], [(700, 500)], [(700, 500)], [(420, 350)]]
    assert pages == [lying[0], [(300, 400), (500, 700)], lying[1], lying[2], [(800, 600), (420, 350)], lying[3]]
    assert [page_sizes(path) for path in made([photo], tmp_path / "alone")] == [[(842, 595)]]  # Only images: A4.
    assert [page_sizes(path) for path in made([photo], tmp_path / "added", before=A5)] == [[(595, 420)]]


def test_the_page_before_may_be_of_a_pdf_with_a_password(tmp_path: Path) -> None:
    locked = PdfToMerge(make_pdf_with_password(tmp_path / "locked.pdf"), USER_PASSWORD)
    width, height = page_sizes(locked.path, USER_PASSWORD)[-1]
    photo = ImageToMerge(written(tmp_path, picture(), "photo.jpg"))
    [_locked, page] = made([locked, photo], tmp_path / "made")
    assert page_sizes(page) == [(max(width, height), min(width, height))]


def test_the_picture_is_the_content_of_the_page_as_it_is_seen(tmp_path: Path) -> None:
    """Upright, though the phone stored it turned, and in its place."""
    exif = Image.Exif()
    exif[0x0112] = 6
    turned = picture().transpose(Image.Transpose.ROTATE_90).resize((1200, 1600))
    photo = ImageToMerge(written(tmp_path, turned, "photo.jpg", exif=exif, dpi=(96, 96)))
    [path] = made([photo], tmp_path / "made")
    assert path.name == "photo.pdf"  # Its bookmark is named after it.
    assert page_sizes(path) == [(842, 595)]
    assert close(quarters(drawn(path.read_bytes())), QUARTERS)
    with pikepdf.open(path) as pdf:
        assert "/Annots" not in pdf.pages[0].obj


def test_each_page_of_a_tiff_is_a_page(tmp_path: Path) -> None:
    pictures = [picture(), picture("L"), picture().resize((48, 64)), picture("L")]
    path = tiff_of(tmp_path / "scan.tif", pictures, [2, 1, 2, 2])
    assert count_image_pages(path) == 3  # But for the smaller copy of the first.
    told: list[tuple[int, int]] = []
    (tmp_path / "made").mkdir()
    files = [ImageToMerge(path), ImageToMerge(written(tmp_path, picture(), "photo.jpg"))]
    ready = make_image_pages(
        files, tmp_path / "made", progress=lambda done, count: told.append((done, count)), stopped=lambda: False
    )
    assert ready is not None
    assert [page_sizes(file.path) for file in ready] == [[(842, 595), (595, 842), (842, 595)], [(842, 595)]]
    assert told == [(0, 4), (1, 4), (2, 4), (3, 4)]


@pytest.mark.parametrize("done", [0, 1, 2])
def test_it_stops_where_it_is_told_to(tmp_path: Path, done: int) -> None:
    files = [ImageToMerge(written(tmp_path, picture(), name)) for name in ("a.jpg", "b.jpg")]
    told: list[int] = []
    (tmp_path / "made").mkdir()
    ready = make_image_pages(
        files, tmp_path / "made", progress=lambda number, _count: told.append(number), stopped=lambda: len(told) == done
    )
    assert (ready, told) == (None, list(range(done)))


def test_the_images_are_merged_with_the_pdfs_each_with_its_bookmark(tmp_path: Path) -> None:
    """Two images with the same name but for its ending do not mix."""
    files: list[PdfToMerge | ImageToMerge] = [
        ImageToMerge(tiff_of(tmp_path / "scan.tif", [picture(), picture()], [2, 2])),
        PdfToMerge(make_pdf(tmp_path / "report.pdf", page_count=2)),
        ImageToMerge(written(tmp_path, picture(), "scan.png")),
    ]
    ready = [PdfToMerge(path) for path in made(files, tmp_path / "made")]
    document = OpenDocument.merge(
        ready, tmp_path / "merged.pdf", bookmark_per_file=True, keep_bookmarks=True, respect_permissions=True
    )
    assert document.page_count == 5
    assert [(bookmark.title, bookmark.page) for bookmark in document.bookmarks] == [
        ("scan", 0),
        ("report", 2),
        ("scan", 4),
    ]
    assert document.annotations == []
    document.close()


def test_what_is_an_image_is_known_by_its_content(tmp_path: Path) -> None:
    assert is_image(written(tmp_path, picture(), "photo.jpg").rename(tmp_path / "photo"))
    assert not is_image(make_pdf(tmp_path / "report.pdf"))
    assert not is_image(tmp_path / "missing.png")
    assert not is_image(tmp_path)
    with pytest.raises(ImageOpenError):
        count_image_pages(make_pdf(tmp_path / "other.pdf"))


def test_a_damaged_image_is_told(tmp_path: Path) -> None:
    path = written(tmp_path, picture(), "photo.png")
    path.write_bytes(path.read_bytes()[:80])
    assert is_image(path)  # So it starts.
    with pytest.raises(ImageOpenError) as raised:
        made([ImageToMerge(path)], tmp_path / "made")
    assert raised.value.path == path
