"""Images from files, to put on a page or to make pages of them: what is drawn of them, and their printed size.

Pillow reads them (it comes with pikepdf). JPEG, PNG, WebP, GIF, BMP and TIFF are read; of a file with several pictures,
the first, but for a TIFF, whose pictures are the pages of a document. A JPEG goes into the PDF with its pixels as they
are, without losing anything nor growing, but without what else the file says (where and with what a photo was taken) or
holds (another picture, a video). The others go in without loss, compressed as PNG compresses them (PDF's Flate with PNG
predictors), with their transparency as a mask (/SMask); those that had lost quality already to take little (a WebP
photo, a TIFF compressed as JPEG) would grow many times, so they go in as a JPEG of high quality.

An image is seen as its EXIF orientation says (a photo taken with the phone turned), and upright on the page as it is
seen, however the page is turned.

Its size is the one it says it is printed at (its resolution, in dots per inch) or, if it says none, as big as on a
screen at 96 dots per inch.
"""

import io
import math
import re
import struct
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pikepdf
from PIL import Image, ImageOps

from penfold.document.geometry import Size
from penfold.document.images import upright_matrix
from penfold.errors import ImageOpenError

# A JPEG, as Pillow names it: with another picture inside (as some phones make them), it is an "MPO".
JPEG_FORMATS = frozenset({"JPEG", "MPO"})
# The formats that are read, as Pillow names them.
FORMATS = JPEG_FORMATS | {"PNG", "WEBP", "GIF", "BMP", "TIFF"}
# What Pillow raises for a file that is not an image, or is damaged, or too large; the pictures of a TIFF after the
# first raise what Image.open turns into an UnidentifiedImageError (an OSError) for the first.
UNREADABLE = (
    OSError,
    EOFError,
    ValueError,
    SyntaxError,
    LookupError,
    TypeError,
    struct.error,
    Image.DecompressionBombError,
)
# The resolution of an image that says none, in dots per inch; less than the least is taken as none.
SCREEN_RESOLUTION = 96.0
LEAST_RESOLUTION = 10.0
POINTS_PER_INCH = 72.0
# The EXIF tag of the orientation, and how each orientation turns or mirrors the picture as stored, as a matrix of the
# square the picture fills (its top at 1), so that it is seen upright.
ORIENTATION_TAG = 0x0112
ORIENTATIONS = {
    1: (1, 0, 0, 1, 0, 0),
    2: (-1, 0, 0, 1, 1, 0),  # Mirrored across.
    3: (-1, 0, 0, -1, 1, 1),  # Upside down.
    4: (1, 0, 0, -1, 0, 1),  # Mirrored upside down.
    5: (0, -1, -1, 0, 1, 1),  # Mirrored along its diagonal.
    6: (0, -1, 1, 0, 0, 1),  # Turned a quarter clockwise to be seen.
    7: (0, 1, 1, 0, 0, 0),  # Mirrored along its other diagonal.
    8: (0, 1, -1, 0, 1, 0),  # Turned a quarter anticlockwise to be seen.
}
# Orientations that swap the picture's width and height.
ACROSS = frozenset({5, 6, 7, 8})
# JPEG: what starts a segment (0xFF, maybe repeated, and its marker), the markers of the end and of the start of a scan,
# and what ends the data of a scan: any marker but those that restart it, inside the data (and 0, which is no marker).
JPEG_START = b"\xff\xd8"
JPEG_MARKER = re.compile(rb"\xff+([^\x00\xff])", re.DOTALL)
JPEG_END, JPEG_SCAN = 0xD9, 0xDA
JPEG_AFTER_SCAN = re.compile(rb"\xff+[^\x00\xd0-\xd7\xff]")
# The segments for the programs that write a JPEG (APP0 to APP15) or for comments; of them, the only ones that say how
# its colors are.
JPEG_EXTRAS = frozenset({*range(0xE0, 0xF0), 0xFE})
JPEG_COLORS = {0xE0: b"JFIF\0", 0xE2: b"ICC_PROFILE\0", 0xEE: b"Adobe"}
# The quality given to an image compressed as JPEG again: one that had lost some already.
JPEG_QUALITY = 95
# TIFF: the tag that says what a picture is, and the pictures that are not pages (a smaller copy of another, a mask);
# and the ways of compressing it, as Pillow names them, that lose quality.
SUBFILE_TAG = 254
REDUCED_COPY, MASK = 1, 4
TIFF_JPEG = frozenset({"jpeg", "tiff_jpeg"})
# WebP: where its chunks start, and those with the pixels, with and without loss; a frame of a moving one has its own
# chunks after a header.
WEBP_CHUNKS = 12
WEBP_LOSSY, WEBP_LOSSLESS, WEBP_FRAME = b"VP8 ", b"VP8L", b"ANMF"
WEBP_FRAME_HEADER = 16
# PNG: its signature, and the chunks of compressed pixels, already filtered as PDF's PNG predictors expect.
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_PIXELS = b"IDAT"
PNG_PREDICTORS = 15
COLOR_SPACES = {"L": pikepdf.Name.DeviceGray, "RGB": pikepdf.Name.DeviceRGB, "CMYK": pikepdf.Name.DeviceCMYK}


@dataclass(frozen=True)
class Picture:
    """An image of a file in a PDF: what is drawn (an image XObject), and how, to be seen as its file says.

    Its size is the one it is printed at, as it is seen, in points.
    """

    stream: pikepdf.Stream
    orientation: int
    size: Size

    @property
    def matrices(self) -> list[tuple[float, ...]]:
        """What places it on a page, in order: as big as it is, its bottom left corner at 0, 0, and upright."""
        width, height = self.size
        return [(width, 0, 0, height, 0, 0), ORIENTATIONS[self.orientation]]


def image_from_file(path: Path, rotation: int = 0, turn: int = 0) -> tuple[bytes, Size]:
    """The drawing of the image of a file, as images.py keeps it, and its size as it is seen, in points.

    It is made for a page whose PDF turns it by rotation (/Rotate) and that Penfold turns by turn: the drawing is turned
    as its page (images.py), and the image in it is upright as the page is seen.

    Raises:
        ImageOpenError: the file is missing or unreadable, or not an image of one of the formats.
    """
    with opened_image(path) as image, pikepdf.new() as pdf:
        image.seek(picture_frames(image)[0])
        picture = read_picture(pdf, path, image)
        _add_page(pdf, picture, (rotation, turn))
        written = io.BytesIO()
        pdf.save(written)
        return written.getvalue(), picture.size


@contextmanager
def opened_image(path: Path) -> Iterator[Image.Image]:
    """Open an image file to read its pictures.

    Raises:
        ImageOpenError: the file is missing or unreadable, or not an image of one of the formats; or a picture cannot be
            read, inside the context.
    """
    try:
        with Image.open(path) as image:
            if image.format not in FORMATS:
                message = f"{path} is not an image of a format Penfold reads"
                raise ImageOpenError(message)
            yield image
    except UNREADABLE as error:
        message = f"{path} could not be read as an image"
        raise ImageOpenError(message) from error


def picture_frames(image: Image.Image) -> list[int]:
    """The pictures of an open image file that count, by their number: the pages of a TIFF; of any other, the first."""
    if image.format != "TIFF":
        return [0]
    pages = []
    for frame in range(getattr(image, "n_frames", 1)):
        image.seek(frame)
        if not int(image.getexif().get(SUBFILE_TAG, 0)) & (REDUCED_COPY | MASK):
            pages.append(frame)
    return pages or [0]


def read_picture(pdf: pikepdf.Pdf, path: Path, image: Image.Image) -> Picture:
    """Put in a PDF the picture an open image file (path) is at."""
    orientation = image.getexif().get(ORIENTATION_TAG, 1)
    orientation = orientation if orientation in ORIENTATIONS else 1
    across, down = _resolution(image)
    if orientation in ACROSS:
        across, down = down, across
    image.load()
    jpeg = _jpeg_alone(path.read_bytes()) if image.format in JPEG_FORMATS else None
    if jpeg is not None:
        stream, drawn_orientation = _jpeg(pdf, jpeg, image), orientation
        width, height = reversed(image.size) if orientation in ACROSS else image.size
    else:
        is_lossy = _is_lossy(path, image)
        upright = ImageOps.exif_transpose(image) or image
        stream, drawn_orientation = _compressed(pdf, upright, is_lossy=is_lossy), 1  # Turned as it is seen already.
        width, height = upright.size
    return Picture(stream, drawn_orientation, (width / across * POINTS_PER_INCH, height / down * POINTS_PER_INCH))


def _resolution(image: Image.Image) -> tuple[float, float]:
    """The image's resolution across and down, in dots per inch; the screen's if it says none (or one too small)."""
    found = image.info.get("dpi")
    try:
        across, down = (float(value) for value in found) if found else (0.0, 0.0)
    except (TypeError, ValueError):
        across, down = 0.0, 0.0
    if not (math.isfinite(across) and math.isfinite(down)) or min(across, down) < LEAST_RESOLUTION:
        return SCREEN_RESOLUTION, SCREEN_RESOLUTION
    return across, down


def _jpeg(pdf: pikepdf.Pdf, data: bytes, image: Image.Image) -> pikepdf.Stream:
    """A JPEG as it is (DCTDecode); a CMYK one with an APP14 marker has its colours inverted, as it was written."""
    picture = _picture(pdf, data, image.size, image.mode)
    picture.Filter = pikepdf.Name.DCTDecode
    if image.mode == "CMYK" and "adobe" in image.info:
        picture.Decode = pikepdf.Array([1, 0] * 4)
    return picture


def _jpeg_alone(data: bytes) -> bytes | None:
    """A JPEG file with only its (first) picture: the same pixels; None if it is not written as it should.

    It leaves out what the file says of the photo (where, when and with what it was taken), and what comes after the
    picture: another one, or a video.
    """
    if not data.startswith(JPEG_START):
        return None
    kept, offset = [JPEG_START], len(JPEG_START)
    while found := JPEG_MARKER.match(data, offset):
        marker, start = found[1][0], found.end()
        if marker == JPEG_END:
            return b"".join([*kept, data[offset:start]])
        length = int.from_bytes(data[start : start + 2], "big")
        end = start + length
        if length < 2 or end > len(data):  # noqa: PLR2004 (the length counts its own two bytes)
            return None
        if marker == JPEG_SCAN:
            after = JPEG_AFTER_SCAN.search(data, end)
            end = after.start() if after is not None else len(data)
        colors = JPEG_COLORS.get(marker)
        if marker not in JPEG_EXTRAS or (colors is not None and data.startswith(colors, start + 2)):
            kept.append(data[offset:end])
        offset = end
    return None


def _is_lossy(path: Path, image: Image.Image) -> bool:
    """Whether an open image had lost quality to take less: a TIFF or a WebP can, or not; a badly written JPEG has."""
    if image.format == "TIFF":
        return image.info.get("compression") in TIFF_JPEG
    if image.format == "WEBP":
        return _is_lossy_webp(path.read_bytes())
    return image.format in JPEG_FORMATS


def _is_lossy_webp(data: bytes) -> bool:
    offset = WEBP_CHUNKS
    while offset + 8 <= len(data):
        kind, length = struct.unpack("<4sI", data[offset : offset + 8])
        if kind in {WEBP_LOSSY, WEBP_LOSSLESS}:
            return bool(kind == WEBP_LOSSY)
        offset += 8 + (WEBP_FRAME_HEADER if kind == WEBP_FRAME else length + length % 2)  # Kept even.
    return False


def _compressed(pdf: pikepdf.Pdf, image: Image.Image, *, is_lossy: bool) -> pikepdf.Stream:
    """An image in grey or in colour, with its transparency as a mask if it has any.

    Without loss; but one without transparency that had lost quality already, as a JPEG of high quality.
    """
    alpha = None
    if image.has_transparency_data:
        rgba = image.convert("RGBA")
        alpha = rgba.getchannel("A")
        if alpha.getextrema() == (255, 255):
            alpha = None  # Said to be transparent, but nowhere is.
        image = rgba.convert("RGB")
    elif image.mode.startswith(("I", "F")):
        image = image.convert("I").point(lambda value: value / 257).convert("L")  # 16 bits a dot, to 8.
    elif image.mode in {"1", "L"}:
        image = image.convert("L")
    else:
        image = image.convert("RGB")
    if is_lossy and alpha is None:
        encoded = io.BytesIO()
        image.info = {}  # Pillow would write in it some of what the file says of the photo.
        image.save(encoded, "JPEG", quality=JPEG_QUALITY)
        return _jpeg(pdf, encoded.getvalue(), image)
    picture = _flate(pdf, image)
    if alpha is not None:
        picture.SMask = _flate(pdf, alpha)
    return picture


def _flate(pdf: pikepdf.Pdf, image: Image.Image) -> pikepdf.Stream:
    """An image in grey or colour compressed as PNG compresses it: Flate, each row filtered (PNG predictors)."""
    picture = _picture(pdf, flate_pixels(image), image.size, image.mode)
    picture.Filter = pikepdf.Name.FlateDecode
    picture.DecodeParms = pikepdf.Dictionary(
        Predictor=PNG_PREDICTORS, Colors=len(image.getbands()), BitsPerComponent=8, Columns=image.size[0]
    )
    return picture


def flate_pixels(image: Image.Image) -> bytes:
    """The pixels of an image in grey or colour compressed as PNG compresses them, to be read with PNG_PREDICTORS."""
    encoded = io.BytesIO()
    image.save(encoded, "PNG")
    return _png_pixels(encoded.getvalue())


def _png_pixels(png: bytes) -> bytes:
    """The compressed pixels of a PNG (its IDAT chunks joined)."""
    if not png.startswith(PNG_SIGNATURE):
        message = "not a PNG"
        raise ValueError(message)
    pixels, offset = [], len(PNG_SIGNATURE)
    while offset + 8 <= len(png):
        length, kind = struct.unpack(">I4s", png[offset : offset + 8])
        if kind == PNG_PIXELS:
            pixels.append(png[offset + 8 : offset + 8 + length])
        offset += 12 + length  # Length, kind, data and checksum.
    joined = b"".join(pixels)
    zlib.decompressobj().decompress(joined, 1)  # Raises if it is not compressed data.
    return joined


def _picture(pdf: pikepdf.Pdf, data: bytes, size: tuple[int, int], mode: str) -> pikepdf.Stream:
    picture = pikepdf.Stream(pdf, data)
    picture.Type, picture.Subtype = pikepdf.Name.XObject, pikepdf.Name.Image
    picture.Width, picture.Height = size
    picture.ColorSpace = COLOR_SPACES[mode]
    picture.BitsPerComponent = 8
    return picture


def _add_page(pdf: pikepdf.Pdf, picture: Picture, turns: tuple[int, int]) -> None:
    """The page of the drawing: the picture filling it, upright as the page is seen (turned by the PDF and by Penfold).

    The page is turned as the PDF turns its page (/Rotate).
    """
    rotation, turn = turns
    width, height = picture.size
    seen = (rotation + turn) % 360
    unturned = (height, width) if seen % 180 else (width, height)
    pdf.add_blank_page(page_size=unturned)
    page = pdf.pages[0].obj
    draw_picture(pdf, page, picture, upright_matrix(seen, width, height))
    if rotation % 360:
        page.Rotate = rotation % 360


def draw_picture(pdf: pikepdf.Pdf, page: pikepdf.Object, picture: Picture, matrix: tuple[float, ...]) -> None:
    """Draw a picture alone on an empty page, placed by a matrix (of the picture with its size in points)."""
    page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary({"/Image": picture.stream}))
    content = " ".join(f"{_numbers(each)} cm" for each in (matrix, *picture.matrices))
    page.Contents = pdf.make_stream(f"q {content} /Image Do Q".encode())


def _numbers(values: tuple[float, ...]) -> str:
    return " ".join(f"{round(value, 3):g}" for value in values)
