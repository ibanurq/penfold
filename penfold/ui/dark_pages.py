"""How the pages look while the app is in dark style: as they are, black, dark gray or sepia; and their images.

The interface follows the dark style on its own; the pages of a PDF are left white unless asked otherwise in
Preferences. Each look is a colour filter that GTK applies on the screen as it paints (a colour matrix): nothing of the
document changes, so saving, printing and extracting never see it.

Every filter is affine (a matrix and an offset), so it can be applied to the page and, apart, to what is painted over
it: blending a colour over the filtered page gives the same as filtering the blend. The images of a page can have a
look of their own (as the page, unchanged or dimmed): the page is drawn again in each image, with its filter.
"""

from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum

from gi.repository import Adw, Gio, Graphene, Gtk

from penfold import config
from penfold.document.annotations import Annotation
from penfold.document.document import OpenDocument
from penfold.document.geometry import Rectangle, Size
from penfold.rendering.layout import ShownPage

PAGES_KEY = "dark-pages"
IMAGES_KEY = "dark-images"
# An image that covers this share of its page or more is taken as the page itself, so that a scanned page darkens.
WHOLE_PAGE_SHARE = 0.9
# How bright dimmed images are.
DIMMED_BRIGHTNESS = 0.62

# How much each of red, green and blue counts in the lightness of a colour (the gray of sepia).
LUMA = (0.299, 0.587, 0.114)

type Row = tuple[float, float, float]
type Matrix = tuple[Row, Row, Row]


class PageLook(StrEnum):
    """How the pages look in dark style (the values of the dark-pages setting)."""

    UNCHANGED = "unchanged"
    BLACK = "black"
    DARK_GRAY = "dark-gray"
    SEPIA = "sepia"


class ImageLook(StrEnum):
    """How the images of the pages look in dark style (the values of the dark-images setting)."""

    SAME = "same"
    UNCHANGED = "unchanged"
    DIMMED = "dimmed"


@dataclass(frozen=True)
class ColorFilter:
    """A colour filter: each red, green and blue becomes matrix times colour, plus offset (alpha is left as it is)."""

    matrix: Matrix
    offset: Row

    def apply(self, color: Row) -> Row:
        """The colour this filter turns a colour into, kept between 0 and 1 as the screen does."""
        red, green, blue = (
            sum(weight * part for weight, part in zip(row, color, strict=True)) + offset
            for row, offset in zip(self.matrix, self.offset, strict=True)
        )
        return (_clamped(red), _clamped(green), _clamped(blue))

    def push(self, snapshot: Gtk.Snapshot) -> None:
        """Filter what is drawn on the snapshot until its pop.

        GTK multiplies the colour by the transpose of its matrix: the columns of this filter's matrix are its rows.
        """
        (rr, rg, rb), (gr, gg, gb), (br, bg, bb) = self.matrix
        matrix = Graphene.Matrix().init_from_float([rr, gr, br, 0, rg, gg, bg, 0, rb, gb, bb, 0, 0, 0, 0, 1])
        snapshot.push_color_matrix(matrix, Graphene.Vec4().init(*self.offset, 0))


def _clamped(part: float) -> float:
    return min(1.0, max(0.0, part))


def _row(parts: Iterable[float]) -> Row:
    red, green, blue = parts
    return (red, green, blue)


def _matrix(rows: Iterable[Iterable[float]]) -> Matrix:
    red, green, blue = rows
    return (_row(red), _row(green), _row(blue))


def _between(dark: Row, light: Row, matrix: Matrix, offset: Row = (0.0, 0.0, 0.0)) -> ColorFilter:
    """A filter that turns colours by matrix and offset, then takes black to dark and white to light."""
    spans = _row(top - bottom for bottom, top in zip(dark, light, strict=True))
    return ColorFilter(
        matrix=_matrix([[span * weight for weight in row] for span, row in zip(spans, matrix, strict=True)]),
        offset=_row(bottom + span * part for bottom, span, part in zip(dark, spans, offset, strict=True)),
    )


# Half a turn of the hue, keeping lightness (the usual approximation of a hue rotation by a matrix).
HALF_TURN: Matrix = (
    (-0.574, 1.430, 0.144),
    (0.426, 0.430, 0.144),
    (0.426, 1.430, -0.856),
)
# Inverted, then half a turn of the hue: white turns black and black white, and each colour keeps its hue (an orange
# stays orange). Every row of the half turn adds up to 1, so 1 minus a colour, turned, is 1 minus the turned colour.
INVERTED = _matrix([[-weight for weight in row] for row in HALF_TURN])
# Some of its colour left, the rest gray.
FADED = _matrix([[0.55 * (row == column) + 0.45 * LUMA[column] for column in range(3)] for row in range(3)])

PAGE_FILTERS: dict[PageLook, ColorFilter | None] = {
    PageLook.UNCHANGED: None,
    PageLook.BLACK: _between((0.0, 0.0, 0.0), (1.0, 1.0, 1.0), INVERTED, (1.0, 1.0, 1.0)),
    PageLook.DARK_GRAY: _between((0.14, 0.14, 0.15), (0.85, 0.85, 0.85), INVERTED, (1.0, 1.0, 1.0)),
    PageLook.SEPIA: _between((0.28, 0.2, 0.12), (0.96, 0.91, 0.8), FADED),
}
DIMMED = ColorFilter(
    matrix=_matrix([[DIMMED_BRIGHTNESS * (row == column) for column in range(3)] for row in range(3)]),
    offset=(0.0, 0.0, 0.0),
)


@dataclass(frozen=True)
class DarkLooks:
    """The filters of the pages and of their images now (None: as they are)."""

    page: ColorFilter | None = None
    images: ColorFilter | None = None

    @property
    def images_apart(self) -> bool:
        """Whether the images look different from the rest of the page."""
        return self.images != self.page


NO_LOOKS = DarkLooks()


class DarkStyleWatch:
    """Tells when the looks may have changed: a choice in Preferences, or the app turning light or dark."""

    def __init__(self, changed: Callable[[], None]) -> None:
        """Watch the settings at once; start and stop watch the style while the widget is in a window."""
        self._changed = changed
        self._settings = Gio.Settings(schema_id=config.APP_ID)
        for key in (PAGES_KEY, IMAGES_KEY):
            self._settings.connect(f"changed::{key}", lambda _settings, _key: changed())
        self._style_handler = 0

    def start(self) -> None:
        """Follow the style, light or dark (when the widget is put in a window)."""
        self._style_handler = Adw.StyleManager.get_default().connect(
            "notify::dark", lambda _manager, _property: self._changed()
        )

    def stop(self) -> None:
        """Stop following the style (when the widget leaves its window)."""
        if self._style_handler:
            Adw.StyleManager.get_default().disconnect(self._style_handler)
            self._style_handler = 0

    def looks(self) -> DarkLooks:
        """The looks now."""
        return dark_looks(self._settings)


def dark_looks(settings: Gio.Settings) -> DarkLooks:
    """The filters chosen in Preferences, while the app is in dark style (in light style, none)."""
    if not Adw.StyleManager.get_default().get_dark():
        return NO_LOOKS
    page = PAGE_FILTERS[PageLook(settings.get_string(PAGES_KEY))]
    images = {ImageLook.SAME: page, ImageLook.UNCHANGED: None, ImageLook.DIMMED: DIMMED}
    return DarkLooks(page, images[ImageLook(settings.get_string(IMAGES_KEY))])


@contextmanager
def filtered(snapshot: Gtk.Snapshot, color_filter: ColorFilter | None) -> Iterator[None]:
    """Filter what is drawn on the snapshot inside the with block (nothing if there is no filter)."""
    if color_filter is None:
        yield
        return
    color_filter.push(snapshot)
    try:
        yield
    finally:
        snapshot.pop()


def photos(areas: Iterable[Rectangle], page_size: Size) -> list[Rectangle]:
    """The images of a page that keep their own look: all but those that cover almost all of it (a scanned page)."""
    width, height = page_size
    return [
        (left, top, right, bottom)
        for left, top, right, bottom in areas
        if (right - left) * (bottom - top) < WHOLE_PAGE_SHARE * width * height
    ]


def image_areas(
    document: OpenDocument, drawn: Iterable[Annotation], page: ShownPage, placement: tuple[float, float, float]
) -> list[Graphene.Rect]:
    """Where the images Poppler draws on a page are, for a page drawn at a place (left, top, pixels a point).

    The pictures of its PDF, but one that covers almost all of it (a scanned page), and the image annotations Poppler
    draws (drawn); those Penfold paints get their look as they are painted (see annotation_layer).
    """
    x, y, zoom = placement
    pictures = photos(document.pictures(page.source), page.size)
    return [
        Graphene.Rect().init(x + left * zoom, y + top * zoom, (right - left) * zoom, (bottom - top) * zoom)
        for left, top, right, bottom in (
            page.from_source(area) for area in [*pictures, *(item.rectangle for item in drawn)]
        )
    ]


def paint_page(
    snapshot: Gtk.Snapshot, looks: DarkLooks, draw: Callable[[Gtk.Snapshot], None], images: Iterable[Graphene.Rect]
) -> None:
    """Draw a page (draw) with the look of the pages, and again in each of its images with theirs if it differs."""
    with filtered(snapshot, looks.page):
        draw(snapshot)
    if not looks.images_apart:
        return
    for area in images:
        snapshot.push_clip(area)
        with filtered(snapshot, looks.images):
            draw(snapshot)
        snapshot.pop()
