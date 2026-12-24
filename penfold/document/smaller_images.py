"""An image of a PDF made smaller: with fewer pixels, compressed again, and in color, in grays or in black and white.

An image is read from the PDF (stored_image), made smaller (smaller_image, which reads nothing of the PDF: it may run
in any thread) and written back in its place (write_image). How it is drawn on the pages does not change, nor what it
has besides its pixels (its transparency, its description).

In color, an image is only changed if it takes less: it loses the pixels that are not seen at the resolution chosen, and
is compressed as JPEG, or without loss, as it was, if that takes less. One for printing (CMYK) is left as it is: its
tones could change. In grays and in black and white every image is changed, so that none is left in color. Black and
white is pure, without grays, and compressed as faxes are (CCITT, group 4). Images of one bit, in black and white
already, are never changed, nor those stored in ways that Penfold does not read (separations of printing inks, colors
that stand for transparency…).
"""

import enum
import functools
import io
import struct
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from typing import TypeGuard

import pikepdf
from PIL import Image, ImageChops, ImageFilter, TiffImagePlugin, UnidentifiedImageError

from penfold.document.geometry import Size
from penfold.document.image_files import COLOR_SPACES, PNG_PREDICTORS, flate_pixels
from penfold.document.pdf_values import number, numbers

POINTS_PER_INCH = 72
# An image loses pixels only if it is left with less than this share of them, across and down: for fewer, it would only
# lose sharpness.
WORTH_SHRINKING = 0.9
# Black and white: a pixel is black if it is darker than this share of the average of those around it, this far (so
# that a shadow on the paper stays white); and if it is this dark, whatever is around it (so that a large black area is
# not left as its outline).
DARKER_THAN_AROUND = 0.82
AROUND = 25
BLACK = 64
WHITE = 255
# The filters that hold an image file, read by Pillow; the formats it calls them.
IMAGE_FILES = {"/DCTDecode": "JPEG", "/DCT": "JPEG", "/JPXDecode": "JPEG2000"}
# What a JPEG that says itself how its colors are stored holds.
ADOBE_MARKER = b"Adobe"
# The filters of images of one bit.
ONE_BIT_FILTERS = frozenset({"/CCITTFaxDecode", "/CCF", "/JBIG2Decode"})
# The color spaces, as Pillow calls their images; the rest (Lab, inks) are not read.
MODES = {
    "/DeviceGray": "L",
    "/CalGray": "L",
    "/DeviceRGB": "RGB",
    "/CalRGB": "RGB",
    "/DeviceCMYK": "CMYK",
}
ICC_MODES = {1: "L", 3: "RGB", 4: "CMYK"}
# How many bits Pillow reads of each sample of an image stored without a file, by its mode; 16 are read as 8.
SAMPLE_BITS = {"L": frozenset({2, 4, 8}), "P": frozenset({1, 2, 4, 8}), "RGB": frozenset({8}), "CMYK": frozenset({8})}
BITS = 8
DEEP_BITS = 16
# The size of a palette: the colors of 8 bits, of three bytes each.
PALETTE_COLORS = 256
# The largest value of a quantization table that every reader takes.
LARGEST_QUANTIZER = 255
# TIFF tags, to have Pillow compress an image in one strip and to find it: the rows of each, where they are and how
# long, and which of 0 and 1 is black.
ROWS_PER_STRIP, STRIP_OFFSETS, STRIP_LENGTHS, PHOTOMETRIC = 278, 273, 279, 262
BLACK_IS_ZERO = 1
# What reading an image or compressing it may raise when it is damaged or too large.
UNREADABLE = (
    OSError,
    ValueError,
    SyntaxError,
    struct.error,
    zlib.error,
    UnidentifiedImageError,
    Image.DecompressionBombError,
    pikepdf.PdfError,
    pikepdf.DataDecodingError,
)


class ImageColor(enum.Enum):
    """The color the images are left in."""

    COLOR = enum.auto()
    GRAYSCALE = enum.auto()
    BLACK_AND_WHITE = enum.auto()


class ImageQuality(enum.Enum):
    """How good the images look once they are smaller."""

    HIGH = enum.auto()
    MEDIUM = enum.auto()
    LOW = enum.auto()


# The pixels per inch the images are left with, at most; black and white needs more, as it has no grays to smooth the
# letters with; and how good the JPEG is, from 0 to 100.
RESOLUTIONS = {ImageQuality.HIGH: 200, ImageQuality.MEDIUM: 150, ImageQuality.LOW: 100}
BLACK_AND_WHITE_RESOLUTIONS = {ImageQuality.HIGH: 300, ImageQuality.MEDIUM: 200, ImageQuality.LOW: 150}
JPEG_QUALITIES = {ImageQuality.HIGH: 85, ImageQuality.MEDIUM: 75, ImageQuality.LOW: 75}


@dataclass(frozen=True)
class Reduction:
    """How the images of a document are reduced."""

    color: ImageColor
    quality: ImageQuality

    @property
    def resolution(self) -> int:
        """The pixels per inch the images are left with, at most."""
        if self.color is ImageColor.BLACK_AND_WHITE:
            return BLACK_AND_WHITE_RESOLUTIONS[self.quality]
        return RESOLUTIONS[self.quality]

    @property
    def jpeg_quality(self) -> int:
        """How good the images in color and in grays are, from 0 to 100, as JPEG measures it."""
        return JPEG_QUALITIES[self.quality]


@dataclass(frozen=True)
class StoredImage:
    """An image as the PDF stores it.

    Attributes:
        data: an image file (a JPEG), or its samples.
        file: the format of the file, as Pillow calls it; "" for samples.
        size: its pixels across and down, as the PDF says.
        mode: how its samples stand for colors, as Pillow calls it: "L" (grays), "RGB", "CMYK" or "P" (a palette); ""
            if only its file says it.
        bits: the bits of each sample.
        decode: what its lowest and highest samples stand for, from 0 to 1, color by color; empty if as usual.
        palette: the colors of a palette, in RGB, and the mode of its colors in the PDF.
        length: the bytes it takes in the PDF.
        drawn: how large it is drawn at most, in points, if it is known.
        transparency: what says where it is transparent, if it has it and it matters (black and white).
        is_transparency: whether it is what says where another image is transparent, not one to be seen.
    """

    data: bytes = field(repr=False)
    file: str
    size: tuple[int, int]
    mode: str
    bits: int
    length: int
    decode: tuple[float, ...] = ()
    palette: tuple[bytes, str] | None = field(default=None, repr=False)
    drawn: Size | None = None
    transparency: "StoredImage | None" = None
    is_transparency: bool = False


@dataclass(frozen=True)
class SmallerImage:
    """An image made smaller, ready to be written in its place.

    Attributes:
        data: its pixels, compressed.
        filter: how they are compressed, as PDF calls it.
        size: its pixels across and down.
        mode: "L" (grays), "RGB", or "1" (black and white).
        parameters: what the filter needs to know.
        recolored: whether its samples no longer stand for what they did: its color space and the like are not kept.
    """

    data: bytes = field(repr=False)
    filter: str
    size: tuple[int, int]
    mode: str
    parameters: dict[str, int | bool] = field(default_factory=dict)
    recolored: bool = False


def is_changeable(image: pikepdf.Stream, color: ImageColor) -> bool:
    """Whether Penfold can make an image smaller, in this color: told by what the PDF says of it, without reading it."""
    if image.get("/ImageMask") or "/F" in image or isinstance(image.get("/Mask"), pikepdf.Array):
        return False
    transparency = image.get("/SMask")
    if isinstance(transparency, pikepdf.Stream) and "/Matte" in transparency:
        return False  # Its pixels depend on those of its transparency.
    if number(image.get("/SMaskInData")):
        return False
    mode = _mode(image)
    if color is not ImageColor.COLOR:
        return mode is not None
    bits = number(image.get("/BitsPerComponent"))
    return mode is not None and _colors(image) != "CMYK" and not (mode == "P" and bits != BITS)


def _colors(image: pikepdf.Stream) -> str | None:
    """The mode of the colors of an image: those of its palette, if it has one; None if Penfold does not read them."""
    space = image.get("/ColorSpace")
    return _space_mode(space[1] if _is_indexed(space) else space)


def _is_indexed(space: object) -> TypeGuard[pikepdf.Array]:
    """Whether a color space is a palette of another."""
    return (
        isinstance(space, pikepdf.Array)
        and len(space) == len(("name", "base", "last", "colors"))
        and (space[0] == pikepdf.Name.Indexed)
    )


def _space_mode(space: object) -> str | None:
    """The mode of the images of a color space, not a palette; None if Penfold does not read them."""
    if isinstance(space, pikepdf.Name):
        return MODES.get(str(space))
    if not isinstance(space, pikepdf.Array) or not len(space):
        return None
    if space[0] == pikepdf.Name.ICCBased and len(space) > 1 and isinstance(space[1], pikepdf.Stream):
        return ICC_MODES.get(int(number(space[1].get("/N")) or 0))
    return MODES.get(str(space[0]))


def _mode(image: pikepdf.Stream) -> str | None:
    """The mode of an image, "" if only its file says it; None if Penfold does not read it, or need not (one bit)."""
    filters = _filters(image)
    last = filters[-1] if filters else ""
    if last in ONE_BIT_FILTERS:
        return None
    space = image.get("/ColorSpace")
    if IMAGE_FILES.get(last) == "JPEG2000" and space is None:
        return ""
    if last in IMAGE_FILES:
        return _space_mode(space)  # The colors of a file with a palette are not read: a rarity.
    colors = _colors(image)
    mode = "P" if _is_indexed(space) and colors is not None else colors
    bits = number(image.get("/BitsPerComponent"))
    if mode is None or (bits == DEEP_BITS and mode != "P"):
        return mode
    return mode if bits in SAMPLE_BITS[mode] else None


def _filters(image: pikepdf.Stream) -> list[str]:
    """The names of the filters an image is compressed with, in the order they are undone."""
    filters = image.get("/Filter", image.get("/F"))
    if isinstance(filters, pikepdf.Name):
        return [str(filters)]
    return [str(filters[index]) for index in range(len(filters))] if isinstance(filters, pikepdf.Array) else []


def stored_length(image: pikepdf.Stream) -> int:
    """The bytes an image takes in the PDF, without reading it."""
    return max(0, int(number(image.get("/Length")) or 0))


def stored_pixels(image: pikepdf.Stream) -> int:
    """How many pixels an image has, without reading it."""
    return max(0, int((number(image.get("/Width")) or 0) * (number(image.get("/Height")) or 0)))


def stored_image(image: pikepdf.Stream, drawn: Size | None, color: ImageColor) -> StoredImage | None:
    """Read an image to make it smaller, one that can be (is_changeable); None if it cannot be read after all.

    Drawn is how large it is drawn at most, in points, if it is known.
    """
    try:
        read = _read(image, drawn)
        transparency = image.get("/SMask") if color is ImageColor.BLACK_AND_WHITE else None
        if read is not None and isinstance(transparency, pikepdf.Stream):
            return replace(read, transparency=stored_transparency(transparency, drawn))
    except UNREADABLE:
        return None
    return read


def stored_transparency(image: pikepdf.Stream, drawn: Size | None) -> StoredImage | None:
    """Read the transparency of an image (/SMask), drawn as large as it, to make it smaller; None if it cannot be."""
    try:
        read = _read(image, drawn) if _mode(image) == "L" else None
    except UNREADABLE:
        return None
    return None if read is None else replace(read, is_transparency=True)


def _read(image: pikepdf.Stream, drawn: Size | None) -> StoredImage | None:
    """Read an image as it is stored.

    Raises:
        PdfError, ValueError: it cannot be read.
    """
    mode = _mode(image)
    width, height = number(image.get("/Width")), number(image.get("/Height"))
    if mode is None or not width or not height or width < 1 or height < 1:
        return None
    filters = _filters(image)
    file = IMAGE_FILES.get(filters[-1], "") if filters else ""
    bits = BITS if file else int(number(image.get("/BitsPerComponent")) or BITS)
    decode = numbers(image.get("/Decode")) or []
    if mode == "P" and decode and decode != [0.0, 2.0**bits - 1]:
        return None  # A palette read in another order: a rarity.
    data = _file_data(image, filters) if file else image.read_bytes()
    if file == "JPEG" and _is_untransformed(image) and ADOBE_MARKER not in data:
        return None  # Only the PDF says that its colors are plain RGB: Pillow would not know.
    if bits == DEEP_BITS:
        data, bits = data[::2], BITS  # The first byte of each sample is the one that counts.
    return StoredImage(
        data,
        file,
        (int(width), int(height)),
        mode,
        bits,
        stored_length(image) or len(data),
        decode=() if mode == "P" or decode == [0.0, 1.0] * (len(decode) // 2) else tuple(decode),
        palette=_palette(image) if mode == "P" else None,
        drawn=drawn,
    )


def _file_data(image: pikepdf.Stream, filters: list[str]) -> bytes:
    """The image file an image holds, undoing the filters it is compressed with again, if any.

    pikepdf reads a stream undoing all of its filters, or none: the first ones are undone on a copy without the last.
    """
    data = image.read_raw_bytes()
    if len(filters) == 1:
        return data
    parameters = image.get("/DecodeParms", image.get("/DP"))
    with pikepdf.new() as apart:
        copy = pikepdf.Stream(apart, data)
        copy.Filter = pikepdf.Array([pikepdf.Name(name) for name in filters[:-1]])
        if isinstance(parameters, pikepdf.Array):
            kept = [parameters[index] for index in range(min(len(parameters), len(filters) - 1))]
            copy.DecodeParms = pikepdf.Array(
                [_plain_parameters(item) if isinstance(item, pikepdf.Dictionary) else None for item in kept]
            )
        return copy.read_bytes()


def _plain_parameters(parameters: pikepdf.Dictionary) -> pikepdf.Dictionary:
    """What the filters of Flate and LZW need to know: numbers."""
    return pikepdf.Dictionary({key: int(number(value) or 0) for key, value in parameters.items()})


def _is_untransformed(image: pikepdf.Stream) -> bool:
    """Whether the PDF says that the colors of a JPEG are stored as they are, not as brightness and tint."""
    parameters = image.get("/DecodeParms", image.get("/DP"))
    if isinstance(parameters, pikepdf.Array) and len(parameters):
        parameters = parameters[-1]
    return isinstance(parameters, pikepdf.Dictionary) and number(parameters.get("/ColorTransform")) == 0


def _palette(image: pikepdf.Stream) -> tuple[bytes, str]:
    """The colors of the palette of an image, in RGB, and their mode in the PDF.

    Raises:
        ValueError: it has no colors.
    """
    space = image.ColorSpace
    mode, colors = _space_mode(space[1]), space[3]
    data = colors.read_bytes() if isinstance(colors, pikepdf.Stream) else bytes(colors)
    if mode is None:
        message = "a palette of colors that are not read"
        raise ValueError(message)
    count = min(len(data) // len(Image.new(mode, (1, 1)).getbands()), PALETTE_COLORS)
    found = Image.frombytes(mode, (count, 1), data[: count * len(Image.new(mode, (1, 1)).getbands())])
    return found.convert("RGB").tobytes(), mode


def smaller_image(image: StoredImage, reduction: Reduction) -> SmallerImage | None:
    """Make an image smaller (in any thread); None if it is to be left as it is.

    It is left so if it would not take less, unless it has to change to grays or to black and white, or if it is
    damaged.
    """
    try:
        if image.is_transparency:
            return _smaller_in_place(image, reduction)
        if reduction.color is ImageColor.BLACK_AND_WHITE:
            return _black_and_white(image, reduction)
        if reduction.color is ImageColor.GRAYSCALE and not _is_gray(image):
            return _gray(image, reduction)
        return _smaller_in_place(image, reduction)
    except UNREADABLE:
        return None


def _is_gray(image: StoredImage) -> bool:
    """Whether an image has only grays already."""
    return image.mode == "L" or (image.palette is not None and image.palette[1] == "L")


def _smaller_in_place(image: StoredImage, reduction: Reduction) -> SmallerImage | None:
    """An image with its colors as they are, if it takes less than it did."""
    picture = _picture(image)
    if picture.mode not in {"L", "RGB"}:
        return None
    resized = _resized(picture, image.drawn, reduction.resolution)
    if resized is picture and _is_as_compressed(picture, reduction.jpeg_quality):
        return None  # It would only lose quality.
    smaller = min(_compressed(resized, image, reduction.jpeg_quality), key=lambda made: len(made.data))
    return smaller if len(smaller.data) < image.length else None


def _gray(image: StoredImage, reduction: Reduction) -> SmallerImage:
    """An image in grays, whatever it takes."""
    picture = _picture(image)
    resized = _resized(_grays(picture, image.decode), image.drawn, reduction.resolution)
    made = list(_compressed(resized, image, reduction.jpeg_quality))
    tables = _quantizers(picture)
    if resized.size == picture.size and tables:
        # At the quality chosen, one compressed more than that would grow: at its own, it does not.
        made.append(_jpeg(resized, qtables=[tables[0]]))
    return replace(min(made, key=lambda one: len(one.data)), recolored=True)


def _black_and_white(image: StoredImage, reduction: Reduction) -> SmallerImage:
    """An image in pure black and white, whatever it takes; where it is transparent, it is as over white paper."""
    gray = _resized(_grays(_picture(image), image.decode), image.drawn, reduction.resolution)
    if image.transparency is not None:
        opacity = _grays(_picture(image.transparency), image.transparency.decode)
        gray = Image.composite(gray, Image.new("L", gray.size, WHITE), opacity.resize(gray.size))
    return _fax(_without_grays(gray))


def _picture(image: StoredImage) -> Image.Image:
    """The image, as it is stored: in grays, RGB or CMYK; one with a palette, in its colors.

    Raises:
        OSError, ValueError: it is damaged, or its file does not have the colors the PDF says.
    """
    if image.file:
        picture: Image.Image = Image.open(io.BytesIO(image.data), formats=[image.file])
        picture.load()
        if picture.size != image.size or picture.mode not in ({image.mode} if image.mode else {"L", "RGB"}):
            message = f"an image of {picture.size} in {picture.mode}, said to be of {image.size} in {image.mode}"
            raise ValueError(message)
        # Pillow turns the colors of a CMYK file round, as the programs that write them outside a PDF do.
        return ImageChops.invert(picture) if picture.mode == "CMYK" else picture
    packing = image.mode if image.bits == BITS else f"{image.mode};{image.bits}"
    picture = Image.frombytes(image.mode, image.size, image.data, "raw", packing)
    if image.palette is None:
        return picture
    colors, mode = image.palette
    picture.putpalette(colors)
    return picture.convert("L" if mode == "L" else "RGB")


def _grays(picture: Image.Image, decode: tuple[float, ...]) -> Image.Image:
    """A picture in grays, once its samples stand for what the PDF says."""
    bands = len(picture.getbands())
    if len(decode) == 2 * bands:
        table: list[float] = []
        for lowest, highest in zip(decode[::2], decode[1::2], strict=True):
            step = (highest - lowest) / WHITE
            table += [min(max(lowest + value * step, 0.0), 1.0) * WHITE for value in range(WHITE + 1)]
        picture = picture.point([round(value) for value in table])
    return picture.convert("RGB").convert("L") if picture.mode == "CMYK" else picture.convert("L")


def _resized(picture: Image.Image, drawn: Size | None, resolution: int) -> Image.Image:
    """A picture with the pixels it needs to be drawn as large as it is; the same one if it has no more than those."""
    if drawn is None or not all(drawn):
        return picture
    width, height = (max(1, round(side / POINTS_PER_INCH * resolution)) for side in drawn)
    if width >= picture.width * WORTH_SHRINKING or height >= picture.height * WORTH_SHRINKING:
        return picture
    return picture.resize((width, height), Image.Resampling.LANCZOS)


def _quantizers(picture: Image.Image) -> list[list[int]]:
    """The quantization tables of a JPEG, which say how much it is compressed; none for the rest or if they are odd."""
    tables = getattr(picture, "quantization", None)
    if not isinstance(tables, dict):
        return []
    found = [list(table) for _key, table in sorted(tables.items())]
    return found if all(max(table) <= LARGEST_QUANTIZER for table in found) else []


@functools.cache
def _usual_quantizers(quality: int) -> int:
    """How much a JPEG of a quality is compressed: the sum of its first quantization table."""
    return sum(_quantizers(Image.open(io.BytesIO(_jpeg(Image.new("L", (8, 8)), quality=quality).data)))[0])


def _is_as_compressed(picture: Image.Image, quality: int) -> bool:
    """Whether a picture is a JPEG already compressed as much as one of this quality, or more."""
    tables = _quantizers(picture)
    return bool(tables) and sum(tables[0]) >= _usual_quantizers(quality)


def _compressed(picture: Image.Image, image: StoredImage, quality: int) -> Iterator[SmallerImage]:
    """A picture compressed as JPEG and, if it was stored without loss, without it too: drawings may take less so."""
    yield _jpeg(picture, quality=quality)
    if not image.file:
        parameters = {"/Predictor": PNG_PREDICTORS, "/Colors": len(picture.getbands()), "/Columns": picture.width}
        parameters["/BitsPerComponent"] = BITS
        yield SmallerImage(flate_pixels(picture), "/FlateDecode", picture.size, picture.mode, parameters)


def _jpeg(picture: Image.Image, **options: object) -> SmallerImage:
    encoded = io.BytesIO()
    picture.save(encoded, "JPEG", optimize=True, comment=b"", **options)
    return SmallerImage(encoded.getvalue(), "/DCTDecode", picture.size, picture.mode)


def _without_grays(gray: Image.Image) -> Image.Image:
    """A picture in grays with each pixel black or white, told by those around it (DARKER_THAN_AROUND)."""
    around = gray.filter(ImageFilter.BoxBlur(AROUND))
    limit = around.point([max(round(value * DARKER_THAN_AROUND), BLACK) for value in range(WHITE + 1)])
    darker = ImageChops.subtract(limit, gray)  # Zero, white, where it is not darker than its limit.
    return darker.point([WHITE] + [0] * WHITE).convert("1", dither=Image.Dither.NONE)


def _fax(picture: Image.Image) -> SmallerImage:
    """A picture in black and white compressed as faxes are, in one strip of a TIFF.

    Raises:
        ValueError: it is not in one strip.
    """
    encoded = io.BytesIO()
    picture.save(encoded, "TIFF", compression="group4", tiffinfo={ROWS_PER_STRIP: picture.height})
    with Image.open(encoded, formats=["TIFF"]) as written:
        assert isinstance(written, TiffImagePlugin.TiffImageFile)
        tags = written.tag_v2
        offsets, lengths = tags[STRIP_OFFSETS], tags[STRIP_LENGTHS]
        black_is_zero = tags[PHOTOMETRIC] == BLACK_IS_ZERO
    if len(offsets) != 1:
        message = f"a fax in {len(offsets)} strips"
        raise ValueError(message)
    parameters = {"/K": -1, "/Columns": picture.width, "/Rows": picture.height, "/BlackIs1": black_is_zero}
    data = encoded.getvalue()[offsets[0] : offsets[0] + lengths[0]]
    return SmallerImage(data, "/CCITTFaxDecode", picture.size, "1", parameters, recolored=True)


def write_image(image: pikepdf.Stream, smaller: SmallerImage) -> None:
    """Write an image made smaller in the place of the one it was made from."""
    palette = image.get("/ColorSpace")
    parameters = pikepdf.Dictionary(smaller.parameters) if smaller.parameters else None
    image.write(smaller.data, filter=pikepdf.Name(smaller.filter), decode_parms=parameters)
    for key in ("/SMaskInData", *(() if parameters is not None else ("/DecodeParms",))):
        if key in image:
            del image[key]
    image.Width, image.Height = smaller.size
    image.BitsPerComponent = 1 if smaller.mode == "1" else BITS
    if smaller.recolored:
        image.ColorSpace = pikepdf.Name.DeviceGray
    elif _is_indexed(palette):
        image.ColorSpace = palette[1]  # The colors its palette stood for.
    elif "/ColorSpace" not in image:
        image.ColorSpace = COLOR_SPACES[smaller.mode]  # Only its file said it.
    if (smaller.recolored or _is_indexed(palette)) and "/Decode" in image:
        del image.Decode
