"""Images from files: their drawing (each format, transparency, orientation), their size, and saved on a page."""

import io
import re
import struct
import zlib
from pathlib import Path
from typing import Any

import cairo
import gi
import pikepdf
import pytest
from PIL import Image, ImageOps, TiffImagePlugin, TiffTags

from penfold.document.annotations import Annotation, Kind, new_annotation, read_annotations
from penfold.document.commands.annotations import AddAnnotations
from penfold.document.document import OpenDocument
from penfold.document.image_files import image_from_file, opened_image, picture_frames, read_picture
from penfold.document.saving import save
from penfold.errors import ImageOpenError
from penfold.rendering.annotation_painter import paint_annotations
from penfold.rendering.layout import ShownPage
from tests.sample_pdfs import make_pdf

gi.require_version("Poppler", "0.18")
from gi.repository import GLib, Poppler  # noqa: E402

RED, GREEN, BLUE, YELLOW = (230, 30, 30), (30, 200, 60), (40, 60, 230), (240, 220, 40)
# The colours of the quarters of the picture, as it is seen: top left, top right, bottom left, bottom right.
QUARTERS = (RED, GREEN, BLUE, YELLOW)
WIDTH, HEIGHT = 64, 48


def picture(mode: str = "RGB") -> Image.Image:
    """A picture 64 by 48, in four coloured quarters."""
    image = Image.new("RGB", (WIDTH, HEIGHT))
    for index, color in enumerate(QUARTERS):
        left, top = (index % 2) * WIDTH // 2, (index // 2) * HEIGHT // 2
        image.paste(color, (left, top, left + WIDTH // 2, top + HEIGHT // 2))
    return image.convert(mode)


def written(tmp_path: Path, image: Image.Image, name: str, **options: Any) -> Path:
    path = tmp_path / name
    image.save(path, **options)
    return path


def the_picture(drawing: bytes) -> tuple[list[str], str, Image.Image]:
    """The picture in a drawing: its filters, its colour space and its pixels."""
    with pikepdf.open(io.BytesIO(drawing)) as pdf:
        stream = pdf.pages[0].Resources.XObject["/Image"]
        assert isinstance(stream, pikepdf.Stream)
        found = pikepdf.PdfImage(stream)
        return [str(item) for item in found.filters], str(found.colorspace), found.as_pil_image()


def drawn(drawing: bytes) -> cairo.ImageSurface:
    """The page of a drawing as Poppler draws it (turned as it says), four pixels a point, on white."""
    page = Poppler.Document.new_from_bytes(GLib.Bytes.new(drawing), None).get_page(0)
    width, height = page.get_size()
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, round(width * 4), round(height * 4))
    context = cairo.Context(surface)
    context.set_source_rgb(1, 1, 1)
    context.paint()
    context.scale(4, 4)
    page.render(context)
    surface.flush()
    return surface


def color_at(surface: cairo.ImageSurface, x: float, y: float) -> tuple[int, int, int]:
    """The colour at a share of the width and the height of a surface."""
    data, stride = surface.get_data(), surface.get_stride()
    offset = int(y * surface.get_height()) * stride + int(x * surface.get_width()) * 4
    blue, green, red = data[offset : offset + 3]
    return red, green, blue


def quarters(surface: cairo.ImageSurface) -> list[tuple[int, int, int]]:
    """The colours in the middle of the four quarters: top left, top right, bottom left, bottom right."""
    return [color_at(surface, x, y) for y in (0.25, 0.75) for x in (0.25, 0.75)]


# The TIFF tag that says what a picture is (NewSubfileType).
SUBFILE_TAG = 254
# How far a colour drawn may be from the one expected, in each of red, green and blue (JPEG and scaling blur them).
TOLERANCE = 24


def close(found: list[tuple[int, int, int]], expected: tuple[tuple[int, int, int], ...] = QUARTERS) -> bool:
    pairs = [(a, b) for color, wanted in zip(found, expected, strict=True) for a, b in zip(color, wanted, strict=True)]
    return all(abs(a - b) <= TOLERANCE for a, b in pairs)


def test_a_jpeg_goes_in_as_it_is(tmp_path: Path) -> None:
    path = written(tmp_path, picture(), "photo.jpg", quality=95)
    drawing, _size = image_from_file(path)
    with pikepdf.open(io.BytesIO(drawing)) as pdf:
        stream = pdf.pages[0].Resources.XObject["/Image"]
        assert (str(stream.Filter), str(stream.ColorSpace)) == ("/DCTDecode", "/DeviceRGB")
        assert stream.read_raw_bytes() == path.read_bytes()  # Nothing lost, nothing grown.
    assert close(quarters(drawn(drawing)))


@pytest.mark.parametrize(
    ("name", "options"),
    [
        ("image.png", {}),
        ("image.webp", {"lossless": True}),
        ("image.gif", {}),
        ("moving.webp", {"lossless": True, "save_all": True, "append_images": [picture("L")], "duration": 100}),
        ("image.bmp", {}),
        ("image.tif", {}),
        ("image.tiff", {"compression": "tiff_lzw"}),
    ],
)
def test_the_other_formats_go_in_without_loss(tmp_path: Path, name: str, options: dict[str, object]) -> None:
    path = written(tmp_path, picture(), name, **options)
    drawing, _size = image_from_file(path)
    filters, _space, inserted = the_picture(drawing)
    assert filters == ["/FlateDecode"]
    with Image.open(path) as original:
        assert inserted.convert("RGB").tobytes() == original.convert("RGB").tobytes()
    assert close(quarters(drawn(drawing)))


def photo_data() -> Image.Exif:
    """What a phone says of a photo: how to turn it, the phone, and where it was taken."""
    exif = Image.Exif()
    exif[0x0112] = 6
    exif[0x0110] = "Invented Phone 3"
    exif.get_ifd(0x8825).update({1: "N", 2: (42.0, 30.0, 0.0)})
    return exif


def jpeg_in(drawing: bytes) -> bytes:
    """The JPEG in a drawing, as it is in the PDF."""
    with pikepdf.open(io.BytesIO(drawing)) as pdf:
        stream = pdf.pages[0].Resources.XObject["/Image"]
        assert isinstance(stream, pikepdf.Stream)
        assert str(stream.Filter) == "/DCTDecode"
        return stream.read_raw_bytes()


def pixels_of(data: bytes) -> bytes:
    with Image.open(io.BytesIO(data)) as image:
        return image.tobytes()


@pytest.mark.parametrize("progressive", [False, True])
def test_a_photo_goes_in_without_what_its_file_says_of_it(tmp_path: Path, progressive: bool) -> None:
    """Where it was taken and with what must not travel in the PDF. Its pixels are the same, and its colour profile."""
    path = written(
        tmp_path,
        picture(),
        "photo.jpg",
        exif=photo_data(),
        xmp=b"<x:xmpmeta>Invented Person</x:xmpmeta>",
        icc_profile=b"an invented profile",
        comment="An invented comment",
        progressive=progressive,
    )
    data = path.read_bytes()
    credits = b"Photoshop 3.0\x008BIM\x04\x04\0\0\0\0\0\x08Invented"
    path.write_bytes(data[:2] + b"\xff\xed" + (len(credits) + 2).to_bytes(2, "big") + credits + data[2:])
    drawing, size = image_from_file(path)
    inserted = jpeg_in(drawing)
    assert (b"Invented" in path.read_bytes(), b"Exif" in path.read_bytes()) == (True, True)
    assert not any(said in inserted for said in (b"Invented", b"nvented comment", b"Exif", b"8BIM"))
    assert b"an invented profile" in inserted
    assert pixels_of(inserted) == pixels_of(path.read_bytes())
    assert size[0] < size[1]  # Turned, all the same.


def test_of_a_photo_with_another_inside_only_the_first_goes_in(tmp_path: Path) -> None:
    """As some phones make them; Pillow gives them another name. A video after the photo stays out too."""
    path = written(tmp_path, picture(), "two.jpg", format="MPO", save_all=True, append_images=[picture("L")])
    with Image.open(path) as image:
        assert (image.format, getattr(image, "n_frames", 1)) == ("MPO", 2)
    inserted = jpeg_in(image_from_file(path)[0])
    with Image.open(io.BytesIO(inserted)) as image:
        assert (image.format, image.mode) == ("JPEG", "RGB")
    assert (inserted.count(b"\xff\xd8\xff"), b"MPF" in inserted) == (1, False)
    assert pixels_of(inserted) == pixels_of(path.read_bytes())
    moving = written(tmp_path, picture(), "moving.jpg")
    data = moving.read_bytes()
    moving.write_bytes(data + b"\0\0\0\x18ftypmp42 a video")
    assert jpeg_in(image_from_file(moving)[0]) == data


def test_a_badly_written_jpeg_that_can_be_read_goes_in_written_again(tmp_path: Path) -> None:
    """Pillow skips what is between two segments and should not be there."""
    path = written(tmp_path, picture(), "odd.jpg", quality=95, exif=photo_data(), comment="An Invented comment")
    data = path.read_bytes()
    path.write_bytes(data[:20] + b"\0\0" + data[20:])
    drawing, _size = image_from_file(path)
    inserted = jpeg_in(drawing)
    assert not any(said in inserted for said in (b"Invented", b"Exif"))
    assert close(quarters(drawn(drawing)), (BLUE, RED, YELLOW, GREEN))  # A quarter clockwise, as its data say.


@pytest.mark.parametrize(
    ("name", "options"),
    [
        ("photo.webp", {"quality": 90}),
        ("moving.webp", {"quality": 90, "save_all": True, "append_images": [picture("L")], "duration": 100}),
        ("scan.tif", {"compression": "jpeg", "quality": 95}),
    ],
)
def test_what_had_lost_quality_goes_in_as_a_jpeg(tmp_path: Path, name: str, options: dict[str, object]) -> None:
    """Without loss, it would take many times what it does."""
    path = written(tmp_path, picture(), name, **options)
    drawing, _size = image_from_file(path)
    assert the_picture(drawing)[:2] == (["/DCTDecode"], "/DeviceRGB")
    assert close(quarters(drawn(drawing)))


def test_a_webp_with_loss_and_transparency_keeps_it(tmp_path: Path) -> None:
    clear = picture("RGBA")
    clear.paste((0, 0, 0, 0), (0, 0, WIDTH // 2, HEIGHT // 2))
    drawing, _size = image_from_file(written(tmp_path, clear, "clear.webp", quality=90))
    assert the_picture(drawing)[0] == ["/FlateDecode"]
    assert quarters(drawn(drawing))[0] == (255, 255, 255)


def tiff_of(path: Path, pictures: list[Image.Image], kinds: list[int], **options: Any) -> Path:
    """A TIFF with several pictures, each of a kind (NewSubfileType: 0 none, 1 a smaller copy, 2 a page, 4 a mask)."""
    tags = TiffImagePlugin.ImageFileDirectory_v2()
    tags[SUBFILE_TAG] = 0
    pictures[0].save(path, save_all=True, append_images=pictures[1:], tiffinfo=tags, **options)
    # Pillow gives them all the same tags: each kind is written in its place (tag, type, count and value).
    first, *rest = re.split(struct.pack("<HHII", SUBFILE_TAG, TiffTags.LONG, 1, 0), path.read_bytes())
    entries = [struct.pack("<HHII", SUBFILE_TAG, TiffTags.LONG, 1, kind) for kind in kinds]
    path.write_bytes(first + b"".join(entry + data for entry, data in zip(entries, rest, strict=True)))
    return path


def test_the_pages_of_a_tiff_are_its_pictures_but_for_smaller_copies(tmp_path: Path) -> None:
    colors = [Image.new("RGB", (40 + index, 30), color) for index, color in enumerate([*QUARTERS, RED])]
    path = tiff_of(tmp_path / "pages.tif", colors, [2, 1, 2, 4, 0])
    with opened_image(path) as image, pikepdf.new() as pdf:
        frames = picture_frames(image)
        assert frames == [0, 2, 4]
        found = []
        for frame in frames:
            image.seek(frame)
            stream = read_picture(pdf, path, image).stream
            found.append((int(stream.Width), pikepdf.PdfImage(stream).as_pil_image().getpixel((0, 0))))
        assert found == [(40, RED), (42, BLUE), (44, RED)]
    copy_first = tiff_of(tmp_path / "copy.tif", [picture("L"), picture()], [1, 0])
    assert the_picture(image_from_file(copy_first)[0])[1] == "/DeviceRGB"  # Not the smaller copy, in grey.
    only_copies = tiff_of(tmp_path / "copies.tif", [picture(), picture()], [1, 1])
    with opened_image(only_copies) as image:
        assert picture_frames(image) == [0]
    with opened_image(written(tmp_path, picture(), "still.gif", save_all=True, append_images=[picture("L")])) as image:
        assert picture_frames(image) == [0]


def test_a_tiff_with_a_damaged_page_says_so(tmp_path: Path) -> None:
    path = tiff_of(tmp_path / "pages.tif", [picture(), picture()], [0, 0])
    data = bytearray(path.read_bytes())
    second = data.rindex((0x0102).to_bytes(2, "little") + (3).to_bytes(2, "little"))  # The bits of its colours.
    data[second + 2 : second + 12] = b"\xff" * 10
    path.write_bytes(data)
    with opened_image(written(tmp_path, picture(), "good.tif")) as image:
        assert picture_frames(image) == [0]
    with pytest.raises(ImageOpenError), opened_image(path) as image:
        picture_frames(image)


def test_grey_stays_grey_and_16_bits_become_8(tmp_path: Path) -> None:
    grey = written(tmp_path, picture("L"), "grey.png")
    assert the_picture(image_from_file(grey)[0])[1] == "/DeviceGray"
    row = [0x8080] * (WIDTH // 2) + [0xFFFF] * (WIDTH // 2)  # Half grey, half white, 16 bits a dot.
    deep = Image.frombytes("I;16", (WIDTH, HEIGHT), b"".join(value.to_bytes(2, "little") for value in row * HEIGHT))
    inserted = the_picture(image_from_file(written(tmp_path, deep, "deep.png"))[0])[2]
    assert (inserted.mode, inserted.getpixel((0, 0)), inserted.getpixel((WIDTH - 1, 0))) == ("L", 128, 255)


def test_transparency_goes_in_as_a_mask(tmp_path: Path) -> None:
    clear = picture("RGBA")
    clear.putalpha(Image.new("L", (WIDTH, HEIGHT), 255))
    clear.paste((0, 0, 0, 0), (0, 0, WIDTH // 2, HEIGHT // 2))  # Its top left quarter, see-through.
    drawing, _size = image_from_file(written(tmp_path, clear, "logo.png"))
    with pikepdf.open(io.BytesIO(drawing)) as pdf:
        smask = pdf.pages[0].Resources.XObject["/Image"].SMask
        assert isinstance(smask, pikepdf.Stream)
        mask = pikepdf.PdfImage(smask).as_pil_image()
        assert (mask.getpixel((0, 0)), mask.getpixel((WIDTH - 1, HEIGHT - 1))) == (0, 255)
    assert quarters(drawn(drawing))[0] == (255, 255, 255)  # The page shows through.
    opaque = written(tmp_path, picture("RGBA"), "opaque.png")
    with pikepdf.open(io.BytesIO(image_from_file(opaque)[0])) as pdf:
        assert "/SMask" not in pdf.pages[0].Resources.XObject["/Image"]  # Said to be transparent, but nowhere is.


def test_a_gif_with_a_transparent_colour_and_only_its_first_picture(tmp_path: Path) -> None:
    first, second = picture("P"), Image.new("P", (WIDTH, HEIGHT))
    path = tmp_path / "moving.gif"
    first.save(path, save_all=True, append_images=[second], transparency=0, duration=100)
    drawing, _size = image_from_file(path)
    shown = quarters(drawn(drawing))
    assert sum(color == (255, 255, 255) for color in shown) <= 1  # The first picture, not the black second one.


def test_a_cmyk_jpeg_keeps_its_colours(tmp_path: Path) -> None:
    path = written(tmp_path, picture("CMYK"), "print.jpg", quality=95)
    drawing, _size = image_from_file(path)
    assert the_picture(drawing)[1] == "/DeviceCMYK"
    # Not inverted: each quarter is still of its colour (CMYK to the screen's colours shifts them a little).
    strongest = [max(range(3), key=color.__getitem__) for color in quarters(drawn(drawing))]
    assert strongest == [0, 1, 2, 0]  # Red, green, blue; yellow, as much red as green.


@pytest.mark.parametrize(
    ("dpi", "size"),
    [(None, (48, 36)), ((144, 144), (32, 24)), ((72, 36), (64, 96)), ((1, 1), (48, 36))],
)
def test_its_size_is_its_printed_size_or_as_on_a_screen(
    tmp_path: Path, dpi: tuple[int, int] | None, size: tuple[float, float]
) -> None:
    path = written(tmp_path, picture(), "sized.png", **({"dpi": dpi} if dpi else {}))
    assert image_from_file(path)[1] == pytest.approx(size, abs=0.1)


@pytest.mark.parametrize("name", ["fax.jpg", "fax.tif"])
def test_turned_its_resolution_turns_with_it(tmp_path: Path, name: str) -> None:
    """A fax has twice as many dots across as down: turned, it is as big, the other way round."""
    exif = Image.Exif()
    exif[0x0112] = 6
    path = written(tmp_path, picture(), name, exif=exif, dpi=(192, 96))
    assert image_from_file(path)[1] == pytest.approx((36, 24), abs=0.1)


@pytest.mark.parametrize("orientation", range(1, 9))
@pytest.mark.parametrize("name", ["photo.jpg", "photo.tif"])
def test_a_photo_is_seen_as_its_orientation_says(tmp_path: Path, orientation: int, name: str) -> None:
    """A phone stores a photo as its camera took it, and says how to turn it (EXIF): it goes in as it is seen."""
    stored = picture()
    exif = stored.getexif()
    exif[0x0112] = orientation
    options = {"quality": 95} if name.endswith("jpg") else {}
    path = written(tmp_path, stored, name, exif=exif, dpi=(96, 96), **options)
    drawing, size = image_from_file(path)
    seen = _seen(stored, orientation)
    assert size == pytest.approx((seen.width * 0.75, seen.height * 0.75))
    expected = tuple(
        seen.getpixel((int(x * seen.width), int(y * seen.height))) for y in (0.25, 0.75) for x in (0.25, 0.75)
    )
    assert close(quarters(drawn(drawing)), expected)  # type: ignore[arg-type]


def _seen(stored: Image.Image, orientation: int) -> Image.Image:
    """The picture as its orientation says it is seen, turned by Pillow."""
    copy = stored.copy()
    copy.getexif()[0x0112] = orientation
    return ImageOps.exif_transpose(copy) or copy


def image(drawing: bytes, rectangle: tuple[float, float, float, float]) -> Annotation:
    return new_annotation(Kind.IMAGE, 0, rectangle, (0.0, 0.0, 0.0), "Alex", drawing=drawing)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("turn", [0, 90, 270])
def test_it_is_upright_on_the_page_as_it_is_seen(tmp_path: Path, rotation: int, turn: int) -> None:
    """Painted where it goes on a page turned by its PDF and by Penfold, it is upright as the page is seen."""
    drawing, (width, height) = image_from_file(written(tmp_path, picture(), "image.png"), rotation, turn)
    source_size = (600.0, 800.0)  # The page as its PDF shows it: Penfold's turn comes on top.
    page = ShownPage(0, source_size, turn)
    left, top = page.to_source(100, 100)
    right, bottom = page.to_source(100 + width * 4, 100 + height * 4)  # Four times as big, as it is seen.
    shown_size = page.size
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, round(shown_size[0]), round(shown_size[1]))
    context = cairo.Context(surface)
    context.set_source_rgb(1, 1, 1)
    context.paint()
    rectangle = (min(left, right), min(top, bottom), max(left, right), max(top, bottom))
    paint_annotations(context, page, [image(drawing, rectangle)])
    surface.flush()
    found = [
        color_at(surface, (100 + width * 4 * x) / shown_size[0], (100 + height * 4 * y) / shown_size[1])
        for y in (0.25, 0.75)
        for x in (0.25, 0.75)
    ]
    assert close(found)


def test_a_new_image_is_saved_and_read_back(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "plain.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.pages[0].obj.Rotate = 90
        pdf.save(path)
    drawing, (width, height) = image_from_file(written(tmp_path, picture(), "image.png"), rotation=90)
    document = OpenDocument.open(path)
    made = image(drawing, (100, 100, 100 + width * 4, 100 + height * 4))
    assert (made.color, made.managed, made.group.value) == (None, True, "images-and-stamps")
    document.execute(AddAnnotations(document, [made]))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    with pikepdf.open(target) as pdf:
        saved = pdf.pages[0].obj.Annots[0]
        assert (str(saved.Subtype), str(saved.IT), "/C" in saved) == ("/Stamp", "/StampImage", False)
        (again,) = read_annotations(pdf)
    assert again.kind is Kind.IMAGE
    assert again.rectangle == pytest.approx(made.rectangle)
    page = Poppler.Document.new_from_file(target.as_uri(), None).get_page(0)
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, 842, 595)  # Turned by its PDF: as wide as A4 is tall.
    context = cairo.Context(surface)
    context.set_source_rgb(1, 1, 1)
    context.paint()
    page.render(context)
    surface.flush()
    found = [
        color_at(surface, (100 + width * 4 * x) / 842, (100 + height * 4 * y) / 595)
        for y in (0.25, 0.75)
        for x in (0.25, 0.75)
    ]
    assert close(found)  # Upright, as Penfold showed it, in another viewer.


@pytest.mark.parametrize("content", [b"not an image", b"", zlib.compress(b"nothing")])
def test_what_is_not_an_image_says_so(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "picture.png"
    path.write_bytes(content)
    with pytest.raises(ImageOpenError):
        image_from_file(path)


def test_a_missing_file_or_another_format_says_so(tmp_path: Path) -> None:
    with pytest.raises(ImageOpenError):
        image_from_file(tmp_path / "missing.png")
    with pytest.raises(ImageOpenError):
        image_from_file(written(tmp_path, picture(), "icon.ico"))


def painted_quarters(annotation: Annotation, page: ShownPage) -> list[tuple[int, int, int]]:
    """The colours of the four quarters of an image painted on a page, as it is seen."""
    width, height = page.size
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, round(width), round(height))
    context = cairo.Context(surface)
    context.set_source_rgb(1, 1, 1)
    context.paint()
    paint_annotations(context, page, [annotation])
    surface.flush()
    left, top, right, bottom = page.from_source(annotation.rectangle)
    return [
        color_at(surface, (left + (right - left) * x) / width, (top + (bottom - top) * y) / height)
        for y in (0.25, 0.75)
        for x in (0.25, 0.75)
    ]


@pytest.mark.parametrize("rotation", [0, 90])
@pytest.mark.parametrize(
    ("clockwise", "expected"), [(True, (BLUE, RED, YELLOW, GREEN)), (False, (GREEN, YELLOW, RED, BLUE))]
)
def test_an_image_turns_a_quarter_around_its_centre(
    tmp_path: Path, rotation: int, clockwise: bool, expected: tuple[tuple[int, int, int], ...]
) -> None:
    from penfold.document.reshaping import turned

    drawing, (width, height) = image_from_file(written(tmp_path, picture(), "image.png"), rotation)
    source_size = (600.0, 800.0)
    made = image(drawing, (100, 100, 100 + width * 4, 100 + height * 4))  # 192 by 144, its centre at 196, 172.
    once = turned(made, clockwise, source_size)
    assert once.rectangle == pytest.approx((124, 76, 268, 268))  # 144 by 192, around the same centre.
    assert close(painted_quarters(once, ShownPage(0, source_size)), expected)
    back = turned(once, not clockwise, source_size)
    assert back.rectangle == pytest.approx(made.rectangle)
    assert close(painted_quarters(back, ShownPage(0, source_size)))


def test_turned_it_stays_inside_the_page(tmp_path: Path) -> None:
    from penfold.document.reshaping import turned

    drawing, _size = image_from_file(written(tmp_path, picture(), "image.png"))
    at_the_edge = image(drawing, (0, 0, 160, 120))
    assert turned(at_the_edge, True, (600.0, 800.0)).rectangle == pytest.approx((20, 0, 140, 160))  # Moved down.
    wide = image(drawing, (0, 300, 600, 750))  # As wide as the page: turned, too tall for it.
    assert turned(wide, True, (600.0, 500.0)).rectangle == pytest.approx((112.5, 0, 487.5, 500))
