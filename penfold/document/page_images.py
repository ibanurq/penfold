"""Where the pictures of a page are: the images its content draws, followed through the forms it uses.

Only pictures (image objects and inline images), not drawings: a chart drawn with lines and fills is not one. Poppler
has a list of them too, but its areas are wrong on turned or cropped pages and on some images (they depend on whether
the image has more pixels across or down), so Penfold reads where each one is drawn itself.

A page with a picture that covers almost all of it is a scanned page; its picture says how sharp the scan is.

The images the pages use, wherever they are, and how large each is drawn at most, are what reducing a document needs
(UsedImages): an image drawn smaller than it is has more pixels than are seen.
"""

import math
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from typing import NamedTuple

import pikepdf

from penfold.document.geometry import Rectangle, Size
from penfold.document.images import RECTANGLE_SIZE, drawn_box
from penfold.document.page_frame import PageFrame
from penfold.document.pdf_values import number, numbers

# A transformation of the PDF (a b c d e f): x' = a x + c y + e, y' = b x + d y + f.
type Matrix = tuple[float, float, float, float, float, float]

IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
# How deep forms inside forms are followed.
MAX_DEPTH = 12
# What the content says that matters here: the graphics state, the transformations, the objects drawn and inline images.
OPERATORS = "q Q cm Do BI ID EI"
INLINE_IMAGE = pikepdf.Operator("INLINE IMAGE")
# The share of a page a picture covers, at least, for the page to be a scanned page.
SCANNED_SHARE = 0.9
POINTS_PER_INCH = 72


class _Picture(NamedTuple):
    """A picture drawn: how its unit square is transformed (PDF units), and its pixels across and down if known.

    An inline image has no object of its own.
    """

    matrix: Matrix
    pixels: tuple[int, int] | None
    image: pikepdf.Stream | None = None

    @property
    def size(self) -> Size:
        """How wide and tall it is drawn, in points, however it is turned."""
        a, b, c, d, _e, _f = self.matrix
        return math.hypot(a, b), math.hypot(c, d)


@dataclass(frozen=True)
class UsedImage:
    """An image the pages use, and how wide and tall it is drawn at most, in points; None if that is not known."""

    image: pikepdf.Stream
    size: Size | None = None


class UsedImages:
    """The images that some pages of a PDF use, each once, in the order they are found.

    They are those drawn by the content of the pages and by their annotations (a stamp, say), through the forms they
    use, and those their patterns hold or that are there without being drawn, of which no size is known. An image that
    is the transparency of another is not one of them, nor is an inline image, which has no object of its own.
    """

    def __init__(self) -> None:
        """Start without images."""
        self._found: dict[tuple[int, int], UsedImage] = {}
        # The forms and patterns whose resources were looked at already.
        self._seen: set[tuple[int, int]] = set()

    @property
    def images(self) -> list[UsedImage]:
        """The images found so far."""
        return list(self._found.values())

    def add_page(self, page: pikepdf.Page, *, scale: float = 1.0, left_out: Collection[int] = ()) -> None:
        """Add those of a page, but for those of the annotations left out (their places in its /Annots).

        Scale says how much larger than it is the page is shown, for a page kept as the drawing of an annotation.
        """
        unit = number(page.obj.get("/UserUnit")) or 1.0  # A very large page has units larger than a point (PDF 1.6).
        for picture in _drawn(page.obj, page.resources, IDENTITY):
            self._add_drawn(picture, unit * scale)
        self._add_held(page.resources, MAX_DEPTH)
        annotations = page.obj.get("/Annots")
        if not isinstance(annotations, pikepdf.Array):
            return
        for index in range(len(annotations)):
            annotation = annotations[index]
            if index not in left_out and isinstance(annotation, pikepdf.Dictionary):
                self._add_annotation(annotation, unit * scale)

    def _add_annotation(self, annotation: pikepdf.Dictionary, scale: float) -> None:
        """Add those of the drawings of an annotation, which are stretched to its rectangle (12.5.5)."""
        rectangle = numbers(annotation.get("/Rect"))
        appearances = annotation.get("/AP")
        if rectangle is None or len(rectangle) != RECTANGLE_SIZE:
            return
        width, height = abs(rectangle[2] - rectangle[0]), abs(rectangle[3] - rectangle[1])
        for appearance in _drawings(appearances):
            box = drawn_box(appearance)
            if box is not None:
                stretched = (width / (box[2] - box[0]), 0.0, 0.0, height / (box[3] - box[1]), 0.0, 0.0)
                found: list[_Picture] = []
                _draw_object(appearance, appearance, stretched, found, MAX_DEPTH)
                for picture in found:
                    self._add_drawn(picture, scale)
            self._add_held(appearance.get("/Resources"), MAX_DEPTH)

    def _add_drawn(self, picture: _Picture, scale: float) -> None:
        if picture.image is None:
            return
        width, height = picture.size
        if not (math.isfinite(width) and math.isfinite(height)):
            return
        known = self._found.get(picture.image.objgen)
        largest = (0.0, 0.0) if known is None or known.size is None else known.size
        size = max(width * scale, largest[0]), max(height * scale, largest[1])
        self._found[picture.image.objgen] = UsedImage(picture.image, size)

    def _add_held(self, resources: object, depth: int) -> None:
        """Add the images that some resources hold, themselves or in their forms and patterns."""
        for held in _held(resources, "/XObject"):
            if held.get("/Subtype") == pikepdf.Name.Image:
                self._found.setdefault(held.objgen, UsedImage(held))
            else:
                self._add_held_in(held, depth)
        for pattern in _held(resources, "/Pattern"):
            self._add_held_in(pattern, depth)

    def _add_held_in(self, drawing: pikepdf.Stream, depth: int) -> None:
        if depth > 0 and drawing.objgen not in self._seen:
            self._seen.add(drawing.objgen)
            self._add_held(drawing.get("/Resources"), depth - 1)


def _held(resources: object, kind: str) -> Iterator[pikepdf.Stream]:
    """The streams that some resources hold of a kind (images and forms, or patterns)."""
    objects = resources.get(kind) if isinstance(resources, pikepdf.Dictionary) else None
    if isinstance(objects, pikepdf.Dictionary):
        yield from (held for _name, held in objects.items() if isinstance(held, pikepdf.Stream))


def _drawings(appearances: object) -> Iterator[pikepdf.Stream]:
    """The drawings of an annotation (/AP): each it has, normal or not, or one for each of its states."""
    if not isinstance(appearances, pikepdf.Dictionary):
        return
    for _name, appearance in appearances.items():
        if isinstance(appearance, pikepdf.Stream):
            yield appearance
        elif isinstance(appearance, pikepdf.Dictionary):
            yield from (drawing for _state, drawing in appearance.items() if isinstance(drawing, pikepdf.Stream))


def picture_areas(page: pikepdf.Page) -> list[Rectangle]:
    """Where the pictures of a page are, on the page as shown (from the top left corner of its crop box, turned)."""
    frame = PageFrame.of(page)
    return [area for area, _picture in _placed(page, frame)]


def scan_resolution(page: pikepdf.Page) -> float | None:
    """How sharp a scanned page is: the pixels per inch of its picture that covers almost all of it.

    Across or down, the sharper. None if no picture covers almost all of the page (it is not a scanned page), or the
    size of that picture in pixels cannot be read.
    """
    frame = PageFrame.of(page)
    width, height = frame.size
    resolutions = [
        resolution
        for (left, top, right, bottom), picture in _placed(page, frame)
        if (right - left) * (bottom - top) >= SCANNED_SHARE * width * height
        and (resolution := _resolution(picture)) is not None
    ]
    return max(resolutions, default=None)


def _resolution(picture: _Picture) -> float | None:
    """The pixels per inch of a picture as it is drawn, across or down, the sharper; None if it cannot be told."""
    if picture.pixels is None:
        return None
    across, down = picture.size
    if not across or not down:
        return None
    pixels_across, pixels_down = picture.pixels
    return max(pixels_across / across, pixels_down / down) * POINTS_PER_INCH


def _placed(page: pikepdf.Page, frame: PageFrame) -> list[tuple[Rectangle, _Picture]]:
    """The pictures of a page with where they are on the page as shown; those that are not on it are left out."""
    pictures = _drawn(page.obj, page.resources, IDENTITY)
    placed = [(frame.place(pikepdf.Array(_unit_square(picture.matrix))), picture) for picture in pictures]
    return [(area, picture) for area, picture in placed if area is not None]


def _drawn(content: pikepdf.Object, resources: pikepdf.Object, matrix: Matrix) -> list[_Picture]:
    """The pictures a page (or a content stream) draws, on it or not, starting from a transformation."""
    found: list[_Picture] = []
    if _may_draw_pictures(content, resources, MAX_DEPTH):
        _read(content, resources, matrix, found, MAX_DEPTH)
    return found


def _read(
    content: pikepdf.Object, resources: pikepdf.Object, matrix: Matrix, found: list[_Picture], depth: int
) -> None:
    """Add where the pictures a content stream (or a page) draws are, in PDF units, starting from a transformation."""
    stack: list[Matrix] = []
    try:
        instructions = pikepdf.parse_content_stream(content, OPERATORS)
    except (pikepdf.PdfError, pikepdf.DataDecodingError, TypeError, ValueError):
        return  # A content that cannot be read shows no pictures.
    for instruction in instructions:
        operator = instruction.operator
        if operator == INLINE_IMAGE:
            found.append(_Picture(matrix, _inline_pixels(instruction)))
        elif operator == pikepdf.Operator("q"):
            stack.append(matrix)
        elif operator == pikepdf.Operator("Q"):
            matrix = stack.pop() if stack else matrix
        elif operator == pikepdf.Operator("cm"):
            values = numbers(pikepdf.Array(instruction.operands))
            if values is not None and len(values) == len(IDENTITY):
                matrix = _times(_matrix(values), matrix)
        elif operator == pikepdf.Operator("Do") and instruction.operands:
            _draw_object(_object(resources, instruction.operands[0]), resources, matrix, found, depth)


def _may_draw_pictures(content: pikepdf.Object, resources: pikepdf.Object, depth: int) -> bool:
    """Whether a content (or a page) has images among its resources or inline, itself or in its forms.

    Reading a content takes long on a heavy page (a third of a second for 100 000 lines): pages that cannot draw a
    picture, such as plans and charts, are not read.
    """
    try:
        data = b"".join(part.read_bytes() for part in _streams(content))
    except (pikepdf.PdfError, pikepdf.DataDecodingError):
        return False
    if b"ID" in data and b"BI" in data:
        return True
    objects = resources.get("/XObject") if isinstance(resources, pikepdf.Dictionary) else None
    if not isinstance(objects, pikepdf.Dictionary):
        return False
    for _name, drawn in objects.items():
        if not isinstance(drawn, pikepdf.Stream):
            continue
        if drawn.get("/Subtype") == pikepdf.Name.Image:
            return True
        if drawn.get("/Subtype") == pikepdf.Name.Form and depth > 0:
            own = drawn.get("/Resources")
            if _may_draw_pictures(drawn, own if isinstance(own, pikepdf.Dictionary) else resources, depth - 1):
                return True
    return False


def _streams(content: pikepdf.Object) -> list[pikepdf.Stream]:
    """The streams of a content: a form's, or a page's (one or several)."""
    if isinstance(content, pikepdf.Stream):
        return [content]
    contents = content.get("/Contents") if isinstance(content, pikepdf.Dictionary) else None
    if isinstance(contents, pikepdf.Stream):
        return [contents]
    if isinstance(contents, pikepdf.Array):
        parts = [contents[index] for index in range(len(contents))]
        return [part for part in parts if isinstance(part, pikepdf.Stream)]
    return []


def _draw_object(
    drawn: pikepdf.Object | None, resources: pikepdf.Object, matrix: Matrix, found: list[_Picture], depth: int
) -> None:
    """Add the picture an object is, or those of a form, drawn with a transformation."""
    if not isinstance(drawn, pikepdf.Stream):
        return
    subtype = drawn.get("/Subtype")
    if subtype == pikepdf.Name.Image:
        found.append(_Picture(matrix, _pixels(drawn.get("/Width"), drawn.get("/Height")), drawn))
    elif subtype == pikepdf.Name.Form and depth > 0:
        values = numbers(drawn.get("/Matrix"))
        form_matrix = _matrix(values) if values is not None and len(values) == len(IDENTITY) else IDENTITY
        own = drawn.get("/Resources")
        _read(
            drawn,
            own if isinstance(own, pikepdf.Dictionary) else resources,
            _times(form_matrix, matrix),
            found,
            depth - 1,
        )


def _pixels(width: object, height: object) -> tuple[int, int] | None:
    """The size of an image in pixels, from its width and height; None unless both are positive whole numbers."""
    across, down = number(width), number(height)
    if across is None or down is None or across <= 0 or down <= 0:
        return None
    if not across.is_integer() or not down.is_integer():
        return None
    return int(across), int(down)


def _inline_pixels(
    instruction: pikepdf.ContentStreamInstruction | pikepdf.ContentStreamInlineImage,
) -> tuple[int, int] | None:
    """The size in pixels of an inline image; None if it cannot be read."""
    try:
        image = instruction.iimage  # type: ignore[union-attr]
        return _pixels(image.width, image.height)
    except (pikepdf.PdfError, AttributeError, TypeError, ValueError):
        return None


def _object(resources: pikepdf.Object, name: object) -> pikepdf.Object | None:
    """The object a name stands for among the XObjects of some resources."""
    if not isinstance(resources, pikepdf.Dictionary) or not isinstance(name, pikepdf.Name):
        return None
    objects = resources.get("/XObject")
    return objects.get(name) if isinstance(objects, pikepdf.Dictionary) else None


def _matrix(values: list[float]) -> Matrix:
    a, b, c, d, e, f = values
    return (a, b, c, d, e, f)


def _times(first: Matrix, then: Matrix) -> Matrix:
    """The transformation that does first, then the other."""
    a1, b1, c1, d1, e1, f1 = first
    a2, b2, c2, d2, e2, f2 = then
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )


def _unit_square(matrix: Matrix) -> Rectangle:
    """Where an image is drawn: the square from 0 to 1, transformed (left, bottom, right, top in PDF units)."""
    a, b, c, d, e, f = matrix
    corners = [(a * x + c * y + e, b * x + d * y + f) for x, y in ((0, 0), (1, 0), (0, 1), (1, 1))]
    xs, ys = [x for x, _y in corners], [y for _x, y in corners]
    return min(xs), min(ys), max(xs), max(ys)
