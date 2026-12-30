"""Pages made of image files, to merge them or to add them to a document like those of a PDF.

Each picture has a page of its own: the picture is its content, not an annotation. The page is as big as the one before
it in the document (or the one after it, if it goes first; or an A4, if there are only images), upright or lying as the
picture is. The picture goes in the middle, with a small margin, at its printed size or smaller if it does not fit,
never bigger; one that has already the shape and the size of the page, as a sheet scanned, fills it.

The pages are written in a PDF for each file, which is merged or added as any other.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import pikepdf

from penfold.document.document import PdfToMerge
from penfold.document.geometry import Size, turned_size
from penfold.document.image_files import draw_picture, opened_image, picture_frames, read_picture
from penfold.document.page_frame import PageFrame
from penfold.document.pages import PaperSize
from penfold.document.sources import open_source
from penfold.errors import ImageOpenError

# Around a picture, in points: half a centimeter.
MARGIN = 0.5 / 2.54 * 72
# A picture fills its page if their shapes differ in less than the first share, and it is as wide, or almost, as the
# second says.
SAME_SHAPE = 0.02
AS_WIDE = 0.97
# The sides a page made of an image may have, in points, from an inch to the longest that a PDF admits; around a page of
# other sizes, it is an A4.
SHORTEST_SIDE, LONGEST_SIDE = 72.0, 14400.0


@dataclass(frozen=True)
class ImageToMerge:
    """An image file whose pictures are to be pages: one, or those of a TIFF."""

    path: Path


@dataclass(frozen=True)
class PictureLayout:
    """Where a picture goes on its page: the size of the page, that of the picture, and its bottom left corner."""

    page: Size
    picture: Size
    corner: tuple[float, float]


def is_image(path: Path) -> bool:
    """Whether a file is an image Penfold reads, whatever its name; it may still be damaged."""
    try:
        with opened_image(path):
            return True
    except ImageOpenError:
        return False


def count_image_pages(path: Path) -> int:
    """How many pages an image file makes.

    Raises:
        ImageOpenError: the file is missing or unreadable, or not an image of one of the formats.
    """
    with opened_image(path) as image:
        return len(picture_frames(image))


def lay_out(picture: Size, around: Size) -> PictureLayout:
    """Place a picture, by its size as it is seen, on a page of its own, among pages of a size (either way up)."""
    width, height = picture
    short, long = sorted(around)
    if short < SHORTEST_SIDE or long > LONGEST_SIDE:
        short, long = PaperSize.A4.value
    page = (long, short) if width > height else (short, long)
    fills = abs((width / height) / (page[0] / page[1]) - 1) < SAME_SHAPE and width >= page[0] * AS_WIDE
    margin = 0.0 if fills else MARGIN
    scale = min(1.0, (page[0] - 2 * margin) / width, (page[1] - 2 * margin) / height)
    size = (width * scale, height * scale)
    return PictureLayout(page, size, ((page[0] - size[0]) / 2, (page[1] - size[1]) / 2))


def make_image_pages(
    files: Sequence[PdfToMerge | ImageToMerge],
    folder: Path,
    *,
    before: Size | None = None,
    progress: Callable[[int, int], None],
    stopped: Callable[[], bool],
) -> list[PdfToMerge] | None:
    """The same files, in order, with each image as a PDF of its pages, written in a folder and named after it.

    They will go after a page of a size (before), if any. progress is told how many pictures are done, and of how many,
    before each. None if stopped says so meanwhile.

    Raises:
        ImageOpenError: an image cannot be read.
        PasswordRequiredError, DocumentOpenError: a PDF next to an image cannot be read, to know the size of its pages.
        OSError: the pages cannot be written.
    """
    count = sum(count_image_pages(file.path) for file in files if isinstance(file, ImageToMerge))
    done = 0

    def goes_on() -> bool:
        """Tell the progress before a picture; False to stop there."""
        nonlocal done
        if stopped():
            return False
        progress(done, count)
        done += 1
        return True

    around = before
    # The PDF before the images, until its last page is measured.
    previous: PdfToMerge | None = None
    ready = []
    for index, file in enumerate(files):
        if isinstance(file, PdfToMerge):
            previous = file
            ready.append(file)
            continue
        if previous is not None:
            around, previous = _page_size(previous, -1), None
        around = around or _first_size(files)
        target = folder / str(index) / f"{file.path.stem}.pdf"
        target.parent.mkdir()
        if not _write_pages(file.path, target, around, goes_on):
            return None
        ready.append(PdfToMerge(target))
    return None if stopped() else ready


def _write_pages(path: Path, target: Path, around: Size, goes_on: Callable[[], bool]) -> bool:
    """Write a PDF with the pages of an image file, among pages of a size; False if it does not go on to the end."""
    with pikepdf.new() as pdf:
        with opened_image(path) as image:
            for frame in picture_frames(image):
                if not goes_on():
                    return False
                image.seek(frame)
                picture = read_picture(pdf, path, image)
                layout = lay_out(picture.size, around)
                pdf.add_blank_page(page_size=layout.page)
                resized = replace(picture, size=layout.picture)
                draw_picture(pdf, pdf.pages[-1].obj, resized, (1, 0, 0, 1, *layout.corner))
        pdf.save(target)
    return True


def _first_size(files: Sequence[PdfToMerge | ImageToMerge]) -> Size:
    """The size of the first page of the first PDF; of an A4 if there is none."""
    first = next((file for file in files if isinstance(file, PdfToMerge)), None)
    return PaperSize.A4.value if first is None else _page_size(first, 0)


def _page_size(file: PdfToMerge, index: int) -> Size:
    """The size of a page of a PDF, as it is shown."""
    with open_source(file.path, file.password) as pdf:
        frame = PageFrame.of(pdf.pages[index])
        return turned_size(frame.size, frame.rotation)
