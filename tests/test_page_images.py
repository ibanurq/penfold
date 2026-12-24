"""Where the pictures of a page are: where its content draws images, checked against the page Poppler draws."""

from pathlib import Path
from typing import Any

import cairo
import pikepdf
import pytest
from gi.repository import Poppler

from penfold.document.page_images import UsedImages, picture_areas, scan_resolution

RED = b"\xff\x00\x00"


def red_image(pdf: pikepdf.Pdf, width: int = 2, height: int = 2) -> pikepdf.Stream:
    """A red image of some pixels across and down."""
    return pikepdf.Stream(
        pdf,
        RED * (width * height),
        Type=pikepdf.Name.XObject,
        Subtype=pikepdf.Name.Image,
        Width=width,
        Height=height,
        BitsPerComponent=8,
        ColorSpace=pikepdf.Name.DeviceRGB,
    )


def make_page(  # noqa: PLR0913 (what the page draws, its boxes and turn, the image and a form)
    path: Path,
    content: bytes,
    *,
    rotation: int = 0,
    media_box: tuple[float, float, float, float] = (0, 0, 595, 600),
    crop_box: tuple[float, float, float, float] | None = None,
    image: tuple[int, int] = (2, 2),
    form: bytes | None = None,
) -> Path:
    """A page drawing a red image as Red (and a form, as Form, that draws it with its own content)."""
    with pikepdf.new() as pdf:
        pdf.add_blank_page()
        page = pdf.pages[0]
        page.MediaBox = list(media_box)
        if crop_box is not None:
            page.CropBox = list(crop_box)
        page.Rotate = rotation
        objects = pikepdf.Dictionary(Red=red_image(pdf, *image))
        if form is not None:
            objects.Form = pikepdf.Stream(
                pdf,
                form,
                Type=pikepdf.Name.XObject,
                Subtype=pikepdf.Name.Form,
                BBox=[0, 0, 1000, 1000],
                Matrix=[1, 0, 0, 1, 50, 20],
                Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(Red=objects.Red)),
            )
        page.Resources = pikepdf.Dictionary(XObject=objects)
        page.Contents = pdf.make_stream(content)
        pdf.save(path)
    return path


def areas(path: Path) -> list[tuple[float, float, float, float]]:
    with pikepdf.open(path) as pdf:
        return picture_areas(pdf.pages[0])


def drawn_red(path: Path) -> tuple[float, float, float, float]:
    """Where Poppler draws red on a page, in points from its top left corner as shown (one pixel a point)."""
    page = Poppler.Document.new_from_file(path.as_uri(), None).get_page(0)
    width, height = (round(side) for side in page.get_size())
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, width, height)
    context = cairo.Context(surface)
    context.set_source_rgb(1, 1, 1)
    context.paint()
    page.render(context)
    surface.flush()
    data, stride = surface.get_data(), surface.get_stride()
    red = [
        (x, y)
        for y in range(height)
        for x in range(width)
        if data[y * stride + x * 4 + 2] > 200 and data[y * stride + x * 4 + 1] < 60  # In memory: blue, green, red.
    ]
    xs, ys = [x for x, _y in red], [y for _x, y in red]
    return min(xs), min(ys), max(xs) + 1, max(ys) + 1


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize(
    ("media_box", "crop_box"),
    [((0, 0, 595, 600), None), ((0, 0, 595, 600), (20, 10, 560, 590)), ((100, 200, 695, 800), (130, 220, 600, 780))],
)
def test_a_picture_is_where_poppler_draws_it_whatever_the_turn_and_the_crop(
    tmp_path: Path,
    rotation: int,
    media_box: tuple[float, float, float, float],
    crop_box: tuple[float, float, float, float] | None,
) -> None:
    x, y = media_box[0] + 150, media_box[1] + 300
    path = make_page(
        tmp_path / "page.pdf",
        f"q 120 0 0 60 {x} {y} cm /Red Do Q".encode(),
        rotation=rotation,
        media_box=media_box,
        crop_box=crop_box,
    )
    [area] = areas(path)
    assert area == pytest.approx(drawn_red(path), abs=1)


@pytest.mark.parametrize(
    "content",
    [
        b"q -120 0 0 -60 270 360 cm /Red Do Q",  # Upside down.
        b"q 0 60 -120 0 270 300 cm /Red Do Q",  # Turned a quarter.
        b"q 2 0 0 2 0 0 cm q 60 0 0 30 75 150 cm /Red Do Q Q",  # Inside another transformation.
        b"q 1 0 0 1 100 280 cm /Form Do Q",  # Drawn by a form, which moves it (its /Matrix).
    ],
)
def test_a_picture_is_found_however_it_is_drawn(tmp_path: Path, content: bytes) -> None:
    path = make_page(tmp_path / "page.pdf", content, image=(3, 1), form=b"q 120 0 0 60 0 0 cm /Red Do Q")
    [area] = areas(path)
    assert area == pytest.approx(drawn_red(path), abs=1)


def test_an_inline_picture_is_found(tmp_path: Path) -> None:
    inline = b"q 120 0 0 60 150 300 cm BI /W 2 /H 2 /BPC 8 /CS /RGB ID " + RED * 4 + b" EI Q"
    path = make_page(tmp_path / "page.pdf", inline)
    [area] = areas(path)
    assert area == pytest.approx(drawn_red(path), abs=1)


def test_drawings_are_not_pictures_and_the_state_is_restored(tmp_path: Path) -> None:
    content = b"q 1 0 0 1 300 0 cm Q 1 0 0 rg 50 50 100 100 re f q 120 0 0 60 150 300 cm /Red Do Q"
    assert areas(make_page(tmp_path / "page.pdf", content)) == [pytest.approx((150, 240, 270, 300))]


def test_a_page_whose_content_cannot_be_read_has_no_pictures(tmp_path: Path) -> None:
    path = make_page(tmp_path / "page.pdf", b"q 120 0 0 60 150 300 cm /Red Do Q")
    with pikepdf.open(path) as pdf:
        pdf.pages[0].Contents = pikepdf.Dictionary()  # Not a stream.
        assert picture_areas(pdf.pages[0]) == []


def test_a_page_with_several_contents_and_no_image_is_not_read(tmp_path: Path) -> None:
    """Without images among its resources (a plan, a chart), a page has no pictures, however long its content."""
    path = make_page(tmp_path / "page.pdf", b"q 120 0 0 60 150 300 cm /Red Do Q")
    with pikepdf.open(path) as pdf:
        page = pdf.pages[0]
        page.Contents = pikepdf.Array([pdf.make_stream(b"q 120 0 0 60 150 300 cm"), pdf.make_stream(b"/Red Do Q")])
        assert picture_areas(page) == [pytest.approx((150, 240, 270, 300))]
        del page.Resources.XObject.Red
        assert picture_areas(page) == []


def test_a_damaged_page_has_no_pictures(tmp_path: Path) -> None:
    path = make_page(tmp_path / "page.pdf", b"q 120 0 0 60 150 300 cm /Red Do Q")
    with pikepdf.open(path) as pdf:
        pdf.pages[0].Contents = pikepdf.Stream(pdf, b"not compressed", Filter=pikepdf.Name.FlateDecode)
        assert picture_areas(pdf.pages[0]) == []


INCH = (0, 0, 72, 72)


def resolution(path: Path) -> float | None:
    with pikepdf.open(path) as pdf:
        return scan_resolution(pdf.pages[0])


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"q 72 0 0 72 0 0 cm /Red Do Q", 300),  # The whole page.
        (b"q 70 0 0 70 1 1 cm /Red Do Q", 300 * 72 / 70),  # Almost all of it.
        (b"q 0 72 -72 0 72 0 cm /Red Do Q", 300),  # Turned.
        (b"q 36 0 0 72 0 0 cm /Red Do Q", None),  # Half of it: not a scanned page.
        (b"0 0 1 rg 0 0 72 72 re f", None),  # A drawing.
    ],
)
def test_a_scanned_page_is_as_sharp_as_its_picture(tmp_path: Path, content: bytes, expected: float | None) -> None:
    path = make_page(tmp_path / "page.pdf", content, media_box=INCH, image=(300, 300))
    assert resolution(path) == (None if expected is None else pytest.approx(expected))


def test_the_sharper_side_of_a_scan_counts(tmp_path: Path) -> None:
    path = make_page(tmp_path / "page.pdf", b"q 72 0 0 72 0 0 cm /Red Do Q", media_box=INCH, image=(150, 300))
    assert resolution(path) == pytest.approx(300)


def test_an_inline_scan_is_as_sharp_as_its_picture(tmp_path: Path) -> None:
    inline = b"q 72 0 0 72 0 0 cm BI /W 2 /H 2 /BPC 8 /CS /RGB ID " + RED * 4 + b" EI Q"
    assert resolution(make_page(tmp_path / "page.pdf", inline, media_box=INCH)) == pytest.approx(2)


def test_a_scan_without_a_size_in_pixels_has_no_resolution(tmp_path: Path) -> None:
    path = make_page(tmp_path / "page.pdf", b"q 72 0 0 72 0 0 cm /Red Do Q", media_box=INCH)
    with pikepdf.open(path) as pdf:
        pdf.pages[0].Resources.XObject.Red.Width = 2.5
        assert scan_resolution(pdf.pages[0]) is None


# The images the pages use, and how large each is drawn at most.


def used(pdf: pikepdf.Pdf, **options: Any) -> list[tuple[float, float] | None]:
    """How large the images of the pages of a PDF are drawn at most, in the order they are found."""
    images = UsedImages()
    for page in pdf.pages:
        images.add_page(page, **options)
    return [found.size for found in images.images]


def add_stamp(pdf: pikepdf.Pdf, page: pikepdf.Page, image: pikepdf.Stream) -> None:
    """Add a stamp 200 by 100 points that draws an image in a box of 20 by 20, stretched to it."""
    drawing = pdf.make_stream(
        b"q 20 0 0 20 0 0 cm /Red Do Q",
        Type=pikepdf.Name.XObject,
        Subtype=pikepdf.Name.Form,
        BBox=[0, 0, 20, 20],
        Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(Red=image)),
    )
    stamp = pikepdf.Dictionary(
        Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Stamp, Rect=[300, 100, 100, 200], AP=pikepdf.Dictionary(N=drawing)
    )
    page.Annots = pikepdf.Array([stamp])


def test_an_image_drawn_several_times_is_used_once_as_large_as_the_largest(tmp_path: Path) -> None:
    content = b"q 40 0 0 90 0 0 cm /Red Do Q q 0 60 -50 0 300 0 cm /Red Do Q"
    with pikepdf.open(make_page(tmp_path / "page.pdf", content)) as pdf:
        assert used(pdf) == [pytest.approx((60, 90))]


def test_an_image_is_followed_through_forms(tmp_path: Path) -> None:
    path = make_page(tmp_path / "page.pdf", b"q 2 0 0 2 0 0 cm /Form Do Q", form=b"q 30 0 0 40 0 0 cm /Red Do Q")
    with pikepdf.open(path) as pdf:
        assert used(pdf) == [pytest.approx((60, 80))]


def test_the_units_of_a_very_large_page_and_its_scale_count(tmp_path: Path) -> None:
    with pikepdf.open(make_page(tmp_path / "page.pdf", b"q 40 0 0 90 0 0 cm /Red Do Q")) as pdf:
        pdf.pages[0].UserUnit = 10
        assert used(pdf) == [pytest.approx((400, 900))]
        assert used(pdf, scale=0.5) == [pytest.approx((200, 450))]


def test_the_image_of_a_stamp_is_as_large_as_the_stamp_stretches_it(tmp_path: Path) -> None:
    with pikepdf.open(make_page(tmp_path / "page.pdf", b"")) as pdf:
        page = pdf.pages[0]
        del page.Resources.XObject.Red
        add_stamp(pdf, page, pdf.make_indirect(red_image(pdf)))
        assert used(pdf) == [pytest.approx((200, 100))]
        assert used(pdf, left_out={0}) == []


def test_an_image_that_is_not_drawn_or_is_in_a_pattern_has_no_known_size(tmp_path: Path) -> None:
    with pikepdf.open(make_page(tmp_path / "page.pdf", b"0 0 1 rg 0 0 72 72 re f")) as pdf:
        resources = pdf.pages[0].Resources
        tile = pdf.make_stream(
            b"q 9 0 0 9 0 0 cm /Tile Do Q",
            Type=pikepdf.Name.Pattern,
            Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(Tile=pdf.make_indirect(red_image(pdf)))),
        )
        tile.Resources.Pattern = pikepdf.Dictionary(Itself=tile)  # It is not followed for ever.
        resources.Pattern = pikepdf.Dictionary(Tile=tile)
        assert used(pdf) == [None, None]


def test_an_odd_page_uses_no_images(tmp_path: Path) -> None:
    with pikepdf.open(make_page(tmp_path / "page.pdf", b"q 1 0 0 1 0 0 cm /Red Do Q")) as pdf:
        page = pdf.pages[0]
        page.Resources = pikepdf.Dictionary(XObject=pikepdf.Array([]))
        flat = pikepdf.Dictionary(Subtype=pikepdf.Name.Stamp, Rect=[1, 2], AP=pikepdf.Dictionary())
        page.Annots = pikepdf.Array([1, flat, pikepdf.Dictionary(Subtype=pikepdf.Name.Stamp, Rect=[1, 2, 3, 4])])
        assert used(pdf) == []
