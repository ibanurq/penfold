"""Making one image of a PDF smaller: each way of storing it, its colors, and how it looks, checked with Poppler."""

import io
import random
import zlib
from typing import Any

import cairo
import gi
import pikepdf
import pytest
from PIL import Image, ImageDraw

from penfold.document.geometry import Size
from penfold.document.smaller_images import (
    ImageColor,
    ImageQuality,
    Reduction,
    SmallerImage,
    is_changeable,
    smaller_image,
    stored_image,
    stored_transparency,
    write_image,
)

gi.require_version("Poppler", "0.18")
from gi.repository import GLib, Poppler  # noqa: E402

COLOR = ImageColor.COLOR
GRAYSCALE = ImageColor.GRAYSCALE
BLACK_AND_WHITE = ImageColor.BLACK_AND_WHITE
MEDIUM = ImageQuality.MEDIUM
RED, GREEN, BLUE, YELLOW = (230, 30, 30), (30, 200, 60), (40, 60, 230), (240, 220, 40)
QUARTERS = (RED, GREEN, BLUE, YELLOW)
# An image of this many pixels a side drawn an inch wide has more than any quality leaves.
SIDE = 600
INCH: Size = (72.0, 72.0)


def quarters(side: int = SIDE) -> Image.Image:
    """A picture in four quarters: red, green, blue and yellow, with some noise as a photo has."""
    noise = random.Random(1)
    picture = Image.new("RGB", (side, side))
    half = side // 2
    for index, color in enumerate(QUARTERS):
        tile = Image.new("RGB", (half, half), color)
        for _ in range(half):
            shade = tuple(max(0, min(255, part + noise.randint(-12, 12))) for part in color)
            tile.putpixel((noise.randrange(half), noise.randrange(half)), shade)
        picture.paste(tile, (index % 2 * half, index // 2 * half))
    return picture


def jpeg(picture: Image.Image, **options: Any) -> bytes:
    written = io.BytesIO()
    picture.save(written, "JPEG", **options)
    return written.getvalue()


def make_image(pdf: pikepdf.Pdf, data: bytes, side: int = SIDE, **entries: Any) -> pikepdf.Stream:
    """An image of a PDF, in 8 bits unless it is said otherwise."""
    entries = {"BitsPerComponent": 8, "ColorSpace": pikepdf.Name.DeviceRGB} | entries
    kinds = {"Type": pikepdf.Name.XObject, "Subtype": pikepdf.Name.Image}
    return pikepdf.Stream(pdf, data, Width=side, Height=side, **kinds, **entries)


def jpeg_image(pdf: pikepdf.Pdf, picture: Image.Image, quality: int = 95, **entries: Any) -> pikepdf.Stream:
    data = jpeg(picture, quality=quality)
    return make_image(pdf, data, picture.width, Filter=pikepdf.Name.DCTDecode, **entries)


def flate_image(pdf: pikepdf.Pdf, data: bytes, side: int = SIDE, **entries: Any) -> pikepdf.Stream:
    return make_image(pdf, zlib.compress(data), side, Filter=pikepdf.Name.FlateDecode, **entries)


def reduce(
    image: pikepdf.Stream, color: ImageColor = COLOR, quality: ImageQuality = MEDIUM, drawn: Size | None = INCH
) -> SmallerImage | None:
    """Make an image smaller and write it in its place, as reducing a document does."""
    if not is_changeable(image, color):
        return None
    stored = stored_image(image, drawn, color)
    smaller = None if stored is None else smaller_image(stored, Reduction(color, quality))
    if smaller is not None:
        write_image(image, smaller)
    return smaller


def shown(pdf: pikepdf.Pdf, image: pikepdf.Stream, side: int = 96) -> Image.Image:
    """The image alone on a page, over white, as Poppler draws it."""
    while len(pdf.pages):
        del pdf.pages[0]
    page = pdf.add_blank_page(page_size=(side, side))
    page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Image=image))
    page.Contents = pdf.make_stream(b"q %d 0 0 %d 0 0 cm /Image Do Q" % (side, side))
    written = io.BytesIO()
    pdf.save(written)
    drawn = Poppler.Document.new_from_bytes(GLib.Bytes.new(written.getvalue()), None).get_page(0)
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, side, side)
    context = cairo.Context(surface)
    context.set_source_rgb(1, 1, 1)
    context.paint()
    drawn.render(context)
    surface.flush()
    return Image.frombytes("RGB", (side, side), bytes(surface.get_data()), "raw", "BGRX", surface.get_stride())


def colors(picture: Image.Image) -> list[tuple[int, int, int]]:
    """The color of the middle of each quarter of a picture."""
    near, far = picture.width // 4, picture.width * 3 // 4
    found = []
    for place in ((near, near), (far, near), (near, far), (far, far)):
        pixel = picture.getpixel(place)
        assert isinstance(pixel, tuple)
        found.append((int(pixel[0]), int(pixel[1]), int(pixel[2])))
    return found


def assert_alike(before: Image.Image, after: Image.Image, tolerance: int = 14) -> None:
    for old, new in zip(colors(before), colors(after), strict=True):
        assert all(abs(a - b) <= tolerance for a, b in zip(old, new, strict=True)), (colors(before), colors(after))


def grays(picture: Image.Image) -> list[tuple[int, int, int]]:
    return colors(picture.convert("L").convert("RGB"))


@pytest.fixture
def pdf() -> Any:
    with pikepdf.new() as made:
        yield made


# In color: with the pixels that are seen, and only if it takes less.


@pytest.mark.parametrize(
    ("quality", "side"), [(ImageQuality.HIGH, 200), (ImageQuality.MEDIUM, 150), (ImageQuality.LOW, 100)]
)
def test_a_photo_is_left_with_the_pixels_of_the_quality_chosen(
    pdf: pikepdf.Pdf, quality: ImageQuality, side: int
) -> None:
    image = jpeg_image(pdf, quarters())
    before, length = shown(pdf, image), len(image.read_raw_bytes())
    smaller = reduce(image, quality=quality)
    assert smaller is not None
    assert (int(image.Width), int(image.Height)) == (side, side)
    assert image.Filter == pikepdf.Name.DCTDecode
    assert len(image.read_raw_bytes()) < length / 4
    assert_alike(before, shown(pdf, image))


def test_an_image_never_gains_pixels(pdf: pikepdf.Pdf) -> None:
    image = jpeg_image(pdf, quarters(100), quality=100)
    assert reduce(image) is not None
    assert int(image.Width) == 100


def test_an_image_whose_drawn_size_is_not_known_keeps_its_pixels(pdf: pikepdf.Pdf) -> None:
    image = jpeg_image(pdf, quarters(), quality=100)
    assert reduce(image, drawn=None) is not None
    assert int(image.Width) == SIDE


@pytest.mark.parametrize("color", [COLOR, GRAYSCALE, BLACK_AND_WHITE])
def test_making_an_image_smaller_again_changes_nothing(pdf: pikepdf.Pdf, color: ImageColor) -> None:
    image = jpeg_image(pdf, quarters())
    assert reduce(image, color) is not None
    assert reduce(image, color) is None


def test_an_image_that_would_not_take_less_is_left_as_it_is(pdf: pikepdf.Pdf) -> None:
    image = jpeg_image(pdf, quarters(100), quality=20)
    before = image.read_raw_bytes()
    assert reduce(image) is None
    assert image.read_raw_bytes() == before


def test_a_drawing_without_loss_stays_without_it_if_it_takes_less(pdf: pikepdf.Pdf) -> None:
    drawing = Image.new("RGB", (SIDE, SIDE), "white")
    ImageDraw.Draw(drawing).rectangle((100, 100, 300, 300), fill=BLUE)
    image = make_image(pdf, drawing.tobytes())
    before = shown(pdf, image)
    assert reduce(image) is not None
    assert image.Filter == pikepdf.Name.FlateDecode
    assert_alike(before, shown(pdf, image), tolerance=3)


def test_a_photo_stored_without_loss_becomes_a_jpeg(pdf: pikepdf.Pdf) -> None:
    noisy = Image.effect_noise((SIDE, SIDE), 40).convert("RGB")
    image = flate_image(pdf, noisy.tobytes(), Intent=pikepdf.Name.Perceptual)
    assert reduce(image) is not None
    assert image.Filter == pikepdf.Name.DCTDecode
    assert "/DecodeParms" not in image
    assert image.Intent == pikepdf.Name.Perceptual  # What it has besides its pixels stays.


def test_a_palette_becomes_the_colors_it_stood_for(pdf: pikepdf.Pdf) -> None:
    drawing = quarters().quantize(32)
    palette = drawing.getpalette()
    assert palette is not None
    space = pikepdf.Array([pikepdf.Name.Indexed, pikepdf.Name.DeviceRGB, 31, pikepdf.String(bytes(palette[:96]))])
    image = make_image(pdf, drawing.tobytes(), ColorSpace=space)
    before = shown(pdf, image)
    assert reduce(image) is not None
    assert image.ColorSpace == pikepdf.Name.DeviceRGB
    assert_alike(before, shown(pdf, image))


def test_the_colors_of_an_image_turned_round_by_its_decode_stay(pdf: pikepdf.Pdf) -> None:
    image = make_image(pdf, quarters().tobytes(), Decode=pikepdf.Array([1, 0] * 3))
    before = shown(pdf, image)
    assert reduce(image) is not None
    assert "/Decode" in image
    assert_alike(before, shown(pdf, image))


def test_a_color_profile_stays(pdf: pikepdf.Pdf) -> None:
    profile = pikepdf.Array([pikepdf.Name.ICCBased, pdf.make_stream(b"a profile", N=3)])
    image = jpeg_image(pdf, quarters(), ColorSpace=profile)
    assert reduce(image) is not None
    assert image.ColorSpace[0] == pikepdf.Name.ICCBased


# In grays: every image, whatever it takes.


def in_cmyk(pdf: pikepdf.Pdf) -> pikepdf.Stream:
    return make_image(pdf, quarters().convert("CMYK").tobytes(), ColorSpace=pikepdf.Name.DeviceCMYK)


def in_a_cmyk_jpeg(pdf: pikepdf.Pdf) -> pikepdf.Stream:
    # Pillow writes the colors turned round, as Adobe does.
    decode = pikepdf.Array([1, 0] * 4)
    return jpeg_image(pdf, quarters().convert("CMYK"), ColorSpace=pikepdf.Name.DeviceCMYK, Decode=decode)


def in_a_jpeg_within_flate(pdf: pikepdf.Pdf) -> pikepdf.Stream:
    filters = pikepdf.Array([pikepdf.Name.FlateDecode, pikepdf.Name.DCTDecode])
    return make_image(pdf, zlib.compress(jpeg(quarters(), quality=95)), Filter=filters)


def in_a_jpeg_2000(pdf: pikepdf.Pdf) -> pikepdf.Stream:
    written = io.BytesIO()
    quarters().save(written, "JPEG2000")
    image = make_image(pdf, written.getvalue(), Filter=pikepdf.Name.JPXDecode)
    del image.ColorSpace
    return image


def in_16_bits(pdf: pikepdf.Pdf) -> pikepdf.Stream:
    samples = quarters().tobytes()
    return make_image(pdf, bytes(byte for sample in samples for byte in (sample, 0)), BitsPerComponent=16)


def in_a_palette_of_4_bits(pdf: pikepdf.Pdf) -> pikepdf.Stream:
    drawing = quarters().quantize(4)
    palette = drawing.getpalette()
    assert palette is not None
    pixels = drawing.tobytes()
    packed = bytes(pixels[place] << 4 | pixels[place + 1] for place in range(0, len(pixels), 2))
    colors_of_it = pdf.make_stream(bytes(palette[:12]))
    space = pikepdf.Array([pikepdf.Name.Indexed, pikepdf.Name.DeviceRGB, 3, colors_of_it])
    return make_image(pdf, packed, BitsPerComponent=4, ColorSpace=space)


STORED = [in_cmyk, in_a_cmyk_jpeg, in_a_jpeg_within_flate, in_a_jpeg_2000, in_16_bits, in_a_palette_of_4_bits]


@pytest.mark.parametrize("stored", STORED)
def test_every_image_is_left_in_grays(pdf: pikepdf.Pdf, stored: Any) -> None:
    image = stored(pdf)
    before = shown(pdf, image)
    assert reduce(image, GRAYSCALE) is not None
    assert image.ColorSpace == pikepdf.Name.DeviceGray
    after = shown(pdf, image)
    # Poppler has its own way of showing CMYK colors, so the grays of those are not exactly the ones it shows.
    for old, new in zip(grays(before), colors(after), strict=True):
        assert max(new) - min(new) <= 2
        assert abs(old[0] - new[0]) <= 45 if "cmyk" in stored.__name__ else 14


@pytest.mark.parametrize("stored", STORED)
def test_every_image_is_left_in_black_and_white(pdf: pikepdf.Pdf, stored: Any) -> None:
    image = stored(pdf)
    assert reduce(image, BLACK_AND_WHITE) is not None
    assert image.Filter == pikepdf.Name.CCITTFaxDecode
    assert int(image.BitsPerComponent) == 1


@pytest.mark.parametrize("stored", [in_cmyk, in_a_cmyk_jpeg])
def test_an_image_for_printing_keeps_its_colors(pdf: pikepdf.Pdf, stored: Any) -> None:
    assert not is_changeable(stored(pdf), COLOR)


def test_the_grays_of_an_image_turned_round_by_its_decode_are_those_seen(pdf: pikepdf.Pdf) -> None:
    image = make_image(pdf, quarters().tobytes(), Decode=pikepdf.Array([1, 0] * 3))
    before = shown(pdf, image)
    assert reduce(image, GRAYSCALE) is not None
    assert "/Decode" not in image
    assert_alike(before.convert("L").convert("RGB"), shown(pdf, image))


def test_an_image_compressed_more_than_the_quality_does_not_grow_in_grays(pdf: pikepdf.Pdf) -> None:
    picture = Image.effect_noise((100, 100), 60).convert("RGB")
    image = jpeg_image(pdf, picture, quality=15)
    length = len(image.read_raw_bytes())
    assert reduce(image, GRAYSCALE) is not None
    assert len(image.read_raw_bytes()) <= length


def test_an_image_in_grays_already_changes_only_if_it_takes_less(pdf: pikepdf.Pdf) -> None:
    gray = jpeg_image(pdf, quarters(100).convert("L"), quality=20, ColorSpace=pikepdf.Name.DeviceGray)
    assert reduce(gray, GRAYSCALE) is None
    large = jpeg_image(pdf, quarters().convert("L"), ColorSpace=pikepdf.Name.DeviceGray)
    assert reduce(large, GRAYSCALE) is not None
    assert int(large.Width) == 150


# In black and white.


def test_letters_stay_black_and_a_shadow_on_the_paper_white(pdf: pikepdf.Pdf) -> None:
    paper = Image.linear_gradient("L").resize((SIDE, SIDE)).point([150 + value * 90 // 255 for value in range(256)])
    pencil = ImageDraw.Draw(paper)
    for top in range(50, SIDE, 100):
        pencil.rectangle((50, top, SIDE - 50, top + 8), fill=60)  # The strokes of the letters.
    image = make_image(pdf, paper.tobytes(), ColorSpace=pikepdf.Name.DeviceGray)
    assert reduce(image, BLACK_AND_WHITE, ImageQuality.HIGH, (144.0, 144.0)) is not None
    after = shown(pdf, image, SIDE).convert("L")
    for top in range(50, SIDE, 100):
        stroke, blank = after.getpixel((SIDE // 2, top + 4)), after.getpixel((SIDE // 2, min(top + 50, SIDE - 1)))
        assert stroke == 0
        assert blank == 255


def test_a_large_black_area_stays_black(pdf: pikepdf.Pdf) -> None:
    drawing = Image.new("L", (SIDE, SIDE), "white")
    ImageDraw.Draw(drawing).rectangle((0, 0, SIDE, SIDE // 2), fill=20)
    image = make_image(pdf, drawing.tobytes(), ColorSpace=pikepdf.Name.DeviceGray)
    assert reduce(image, BLACK_AND_WHITE) is not None
    assert colors(shown(pdf, image)) == [(0, 0, 0), (0, 0, 0), (255, 255, 255), (255, 255, 255)]


def test_what_is_transparent_is_white_in_black_and_white(pdf: pikepdf.Pdf) -> None:
    # Black everywhere under its transparency, as programs leave it: only its left half is seen.
    seen = Image.new("L", (SIDE, SIDE), 0)
    seen.paste(255, (0, 0, SIDE // 2, SIDE))
    transparency = flate_image(pdf, seen.tobytes(), ColorSpace=pikepdf.Name.DeviceGray)
    image = make_image(pdf, bytes(3 * SIDE * SIDE), SMask=pdf.make_indirect(transparency))
    assert reduce(image, BLACK_AND_WHITE) is not None
    del image.SMask
    assert colors(shown(pdf, image)) == [(0, 0, 0), (255, 255, 255)] * 2


# Its transparency, and what is never changed.


@pytest.mark.parametrize("color", [COLOR, GRAYSCALE, BLACK_AND_WHITE])
def test_a_transparency_only_loses_pixels(pdf: pikepdf.Pdf, color: ImageColor) -> None:
    seen = Image.linear_gradient("L").resize((SIDE, SIDE))
    image = make_image(pdf, seen.tobytes(), ColorSpace=pikepdf.Name.DeviceGray)
    before = shown(pdf, image)
    stored = stored_transparency(image, INCH)
    assert stored is not None
    smaller = smaller_image(stored, Reduction(color, MEDIUM))
    assert smaller is not None
    write_image(image, smaller)
    assert int(image.BitsPerComponent) == 8
    assert image.Filter != pikepdf.Name.CCITTFaxDecode
    assert_alike(before, shown(pdf, image), tolerance=6)


def test_what_penfold_does_not_read_is_left_as_it_is(pdf: pikepdf.Pdf) -> None:
    ink = pikepdf.Array([pikepdf.Name.Separation, pikepdf.Name("/Gold"), pikepdf.Name.DeviceCMYK, pikepdf.Dictionary()])
    matte = make_image(pdf, b"\xff", 1, ColorSpace=pikepdf.Name.DeviceGray, Matte=pikepdf.Array([0, 0, 0]))
    never: list[dict[str, Any]] = [
        {"ImageMask": True, "BitsPerComponent": 1},
        {"BitsPerComponent": 1, "ColorSpace": pikepdf.Name.DeviceGray},
        {"Filter": pikepdf.Name.CCITTFaxDecode, "BitsPerComponent": 1, "ColorSpace": pikepdf.Name.DeviceGray},
        {"Filter": pikepdf.Name.JBIG2Decode, "BitsPerComponent": 1, "ColorSpace": pikepdf.Name.DeviceGray},
        {"Mask": pikepdf.Array([0, 10] * 3)},
        {"SMask": pdf.make_indirect(matte)},
        {"SMaskInData": 1, "Filter": pikepdf.Name.JPXDecode},
        {"F": pikepdf.String("elsewhere.jpg")},
        {"ColorSpace": ink},
        {"ColorSpace": pikepdf.Array([pikepdf.Name.Lab, pikepdf.Dictionary()])},
        {"ColorSpace": pikepdf.Array([])},
    ]
    for entries in never:
        image = make_image(pdf, bytes(300), 10, **entries)
        for color in ImageColor:
            assert not is_changeable(image, color), entries


def damaged(pdf: pikepdf.Pdf) -> list[pikepdf.Stream]:
    good = jpeg(quarters(), quality=95)
    untransformed = pikepdf.Dictionary(ColorTransform=0)
    return [
        make_image(pdf, good[: len(good) // 2], Filter=pikepdf.Name.DCTDecode),
        make_image(pdf, b"not a jpeg", Filter=pikepdf.Name.DCTDecode),
        make_image(pdf, good, SIDE + 1, Filter=pikepdf.Name.DCTDecode),
        make_image(pdf, good, Filter=pikepdf.Name.DCTDecode, ColorSpace=pikepdf.Name.DeviceGray),
        make_image(pdf, good, Filter=pikepdf.Name.DCTDecode, DecodeParms=untransformed),
        make_image(pdf, b"too short"),
        make_image(pdf, b"not compressed", Filter=pikepdf.Name.FlateDecode),
        make_image(pdf, b"", 0),
    ]


@pytest.mark.parametrize("color", [COLOR, GRAYSCALE, BLACK_AND_WHITE])
def test_a_damaged_image_is_left_as_it_is(pdf: pikepdf.Pdf, color: ImageColor) -> None:
    for image in damaged(pdf):
        before = image.read_raw_bytes()
        assert reduce(image, color) is None
        assert image.read_raw_bytes() == before
