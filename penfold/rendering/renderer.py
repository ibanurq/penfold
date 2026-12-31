"""Page rendering with Poppler in worker threads, with a texture cache.

The interface never waits for Poppler: it says which pieces of which pages it wants, and the renderer draws them in the
background, nearest first, and announces each one with the "tile-rendered" signal. Each worker thread opens its own
copy of the source PDFs, because a Poppler document must not be shared between threads.

A page is drawn whole while it is small enough; at high zoom it is drawn in square tiles, so that it stays sharp without
using too much memory.

The interface asks for pages by their position in the document; the layout says which source page that is (its
source index) and its turn. Drawn tiles are kept by source index and turn, so moving pages does not draw them again.

Poppler draws all that a page has but what Penfold shows instead: the form fields, which the view shows as widgets to
fill in, and the annotations of the PDFs that Penfold draws (changed) or that were deleted. When these change, the pages
they are on are drawn again. So are the pages of a source read from a new version of its PDF.
"""

import math
import threading
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import ClassVar

import cairo
from gi.repository import Gdk, GLib, GObject, Poppler

from penfold.document.annotations import Annotation
from penfold.document.forms import FormField
from penfold.document.geometry import Rectangle, Size, turned_size
from penfold.document.pages import Page
from penfold.document.sources import SourceSpan, Spans
from penfold.rendering.layout import PageLayout
from penfold.rendering.poppler_sources import DrawnAnnotation, PopplerSources

# All that Poppler can draw on a page: its annotations, and the form fields and the signatures, which are too.
ALL_ANNOTATIONS = Poppler.RenderAnnotsFlags.ALL  # type: ignore[attr-defined]
# A page larger than this, in pixels, is drawn in tiles.
MAX_WHOLE_PAGE_PIXELS = 16 * 1024 * 1024
TILE_SIZE = 1024
CACHE_LIMIT_BYTES = 384 * 1024 * 1024
BYTES_PER_PIXEL = 4
SCALE_DECIMALS = 4
# The type of the annotations that are the form fields, the signatures and the buttons, as DrawnAnnotation has it.
WIDGET = "Widget"
# Poppler draws one page at a time, even with a document per thread: drawing in parallel corrupted its memory now and
# then ("double free" in page.render with three workers drawing at once). The workers still prepare and hand over the
# tiles in parallel. Anything else that draws with Poppler (printing) takes this lock too.
POPPLER_DRAWING = threading.Lock()


@dataclass(frozen=True, order=True)
class TileKey:
    """One rendered piece of a page.

    The page is its source index (document/sources.py), drawn with a turn; the scale is in pixels per PDF point; the
    column and row place the tile in the page. A page drawn whole is the single tile (0, 0).
    """

    source: int
    rotation: int
    scale: float
    column: int = 0
    row: int = 0


@dataclass(frozen=True)
class TileGrid:
    """How a page is cut into tiles at one scale, in pixels."""

    width: int
    height: int
    tile_size: int

    @property
    def columns(self) -> int:
        """Number of tile columns."""
        return math.ceil(self.width / self.tile_size)

    @property
    def rows(self) -> int:
        """Number of tile rows."""
        return math.ceil(self.height / self.tile_size)

    def tile_rectangle(self, column: int, row: int) -> tuple[int, int, int, int]:
        """Return the x, y, width and height of a tile, in pixels of the page."""
        x, y = column * self.tile_size, row * self.tile_size
        return x, y, min(self.tile_size, self.width - x), min(self.tile_size, self.height - y)


def round_scale(scale: float) -> float:
    """Round a scale so that tiles asked for at almost the same zoom share their cache entry."""
    return round(scale, SCALE_DECIMALS)


class Renderer(GObject.Object):
    """Draws the pages of a document in the background and keeps the latest results."""

    __gsignals__: ClassVar = {
        # The source index of the page a tile belongs to.
        "tile-rendered": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
    }

    def __init__(self, sources: Spans, pages: Iterable[Page] | None = None, *, worker_count: int = 3) -> None:
        """Open the source PDFs for rendering, showing these pages; by default, all of theirs in order, unturned.

        Raises:
            GLib.Error: Poppler cannot open one of them.
        """
        super().__init__()
        self._spans: Spans = ()
        self._main_sources = PopplerSources(lambda: self._spans)
        self._source_sizes: list[Size] = []
        self._add_sources(sources)
        self.layout = PageLayout(self._source_sizes, pages)
        self._cache: OrderedDict[TileKey, Gdk.Texture] = OrderedDict()
        self._cache_bytes = 0
        # Tiles of pages whose hidden annotations changed, shown until they are drawn again.
        self._stale: dict[TileKey, Gdk.Texture] = {}
        # What each part of the interface wants (the document, the thumbnails…), so they do not replace each other.
        self._wanted: dict[str, dict[TileKey, int]] = {}
        self._in_progress: set[TileKey] = set()
        # What Poppler leaves out of each page, by source index: annotations, and form fields. And how many times what
        # each page shows changed (those, or its PDF), so that a tile drawn before is not kept.
        self._hidden: dict[int, frozenset[DrawnAnnotation]] = {}
        self._hidden_fields: dict[int, frozenset[DrawnAnnotation]] = {}
        self._page_changes: dict[int, int] = {}
        self._condition = threading.Condition()
        self._closed = False
        self._threads = [
            threading.Thread(target=self._work, name=f"penfold-render-{number}", daemon=True)
            for number in range(worker_count)
        ]
        for thread in self._threads:
            thread.start()

    @property
    def sources(self) -> Spans:
        """The source PDFs, to open them again in other threads (the search)."""
        return self._spans

    @property
    def poppler(self) -> PopplerSources:
        """Poppler's copies of the source PDFs for the main thread (links, text), never used by the workers."""
        return self._main_sources

    @property
    def page_sizes(self) -> list[Size]:
        """The size of each page of the document as it is shown, in points."""
        return self.layout.sizes

    def set_pages(self, pages: Iterable[Page], sources: Spans) -> None:
        """Show the pages of the document in their new order and turn (after an edit), with any source added.

        The pages of a source read from another version of its PDF are measured and drawn again: a page may have
        another turn of its own there (text_layers.py).

        Raises:
            GLib.Error: Poppler cannot open a source added, or the new version of one.
        """
        known = len(self._spans)
        replaced = [span for before, span in zip(self._spans, sources[:known], strict=True) if span.path != before.path]
        self._spans = (*sources[:known],)
        for span in replaced:
            self._source_sizes[span.start : span.start + span.page_count] = self._page_sizes(span)
        self._add_sources(sources[known:])
        self.layout = PageLayout(self._source_sizes, pages)
        self._draw_again({index for span in replaced for index in range(span.start, span.start + span.page_count)})

    def _add_sources(self, added: Spans) -> None:
        """Take sources added after the known ones, reading the size of their pages."""
        self._spans = (*self._spans, *added)
        for span in added:
            self._source_sizes.extend(self._page_sizes(span))

    def _page_sizes(self, span: SourceSpan) -> list[Size]:
        """The size of each page of a source, as Poppler shows it (with its own turn), in points."""
        if not span.page_count:
            return []  # The PDF without pages a merged document is built on.
        document, _start = self._main_sources.document(span.start)
        return _sizes(document, span.page_count)

    def tile_key(self, position: int, scale: float, column: int = 0, row: int = 0) -> TileKey:
        """The key of a tile of the page shown at a position of the document."""
        page = self.layout[position]
        return TileKey(page.source, page.rotation, scale, column, row)

    def key_grid(self, key: TileKey) -> TileGrid:
        """How the page of a tile is cut into tiles at the tile's scale."""
        return grid(turned_size(self._source_sizes[key.source], key.rotation), key.scale)

    def texture(self, key: TileKey) -> Gdk.Texture | None:
        """Return a tile if it has already been drawn."""
        texture = self._cache.get(key)
        if texture is not None:
            self._cache.move_to_end(key)
        return texture

    def closest_textures(self, position: int, scale: float) -> list[tuple[TileKey, Gdk.Texture]]:
        """Return the drawn tiles of the page at a position, at the cached scale nearest to the one wanted.

        They are shown, stretched, while the tiles at the right scale are being drawn, so a page is never blank after
        zooming.
        """
        page = self.layout[position]
        tiles = [
            (key, texture)
            for key, texture in {**self._stale, **self._cache}.items()
            if key.source == page.source and key.rotation == page.rotation
        ]
        if not tiles:
            return []
        nearest = min({key.scale for key, _texture in tiles}, key=lambda cached: abs(math.log(cached / scale)))
        return [(key, texture) for key, texture in tiles if key.scale == nearest]

    def hide_annotations(self, annotations: Iterable[Annotation]) -> None:
        """Have Poppler leave out these annotations of the PDFs, and draw again the pages whose hidden ones changed.

        Until the new tiles are drawn, the old ones are still shown (closest_textures).
        """
        found: dict[int, set[DrawnAnnotation]] = {}
        for annotation in annotations:
            if annotation.drawn_place is not None:
                drawn = DrawnAnnotation(
                    annotation.subtype, annotation.drawn_place, annotation.name, annotation.pdf_rect
                )
                found.setdefault(annotation.page, set()).add(drawn)
        hidden = {page: frozenset(drawn) for page, drawn in found.items()}
        changed = _different(self._hidden, hidden)
        with self._condition:
            self._hidden = hidden
        self._draw_again(changed)

    def hide_fields(self, fields: Iterable[FormField]) -> None:
        """Have Poppler leave out these form fields of the PDFs, which the view shows, and draw their pages again.

        The other widgets of a form are drawn as the PDF has them: the signatures, the places left to sign and the push
        buttons.
        """
        found: dict[int, set[DrawnAnnotation]] = {}
        for field in fields:
            for widget in field.widgets:
                drawn = DrawnAnnotation(WIDGET, widget.drawn_place, widget.unique_name, widget.pdf_rect)
                found.setdefault(widget.page, set()).add(drawn)
        hidden = {page: frozenset(drawn) for page, drawn in found.items()}
        changed = _different(self._hidden_fields, hidden)
        with self._condition:
            self._hidden_fields = hidden
        self._draw_again(changed)

    def _draw_again(self, changed: set[int]) -> None:
        """Draw again the pages whose look changed, by source index; the old tiles are shown until then."""
        if not changed:
            return
        with self._condition:
            for source in changed:
                self._page_changes[source] = self._page_changes.get(source, 0) + 1
        for key in [key for key in self._cache if key.source in changed]:
            self._stale[key] = self._cache.pop(key)
        for source in changed:
            self.emit("tile-rendered", source)

    def request(self, wanted: dict[TileKey, int], channel: str = "view") -> None:
        """Ask for these tiles, with their priority (lower first), for one part of the interface.

        Tiles that part asked for earlier and that are not drawn yet are dropped. The document view goes first, then
        the other parts in alphabetical order (thumbnails).
        """
        with self._condition:
            self._wanted[channel] = {key: priority for key, priority in wanted.items() if key not in self._cache}
            self._condition.notify_all()

    def close(self) -> None:
        """Stop the worker threads and forget the drawn pages."""
        with self._condition:
            self._closed = True
            self._wanted.clear()
            self._condition.notify_all()
        self._cache.clear()
        self._stale.clear()
        self._cache_bytes = 0

    def _next_request(self) -> tuple[TileKey, frozenset[DrawnAnnotation], int] | None:
        """Wait for a tile to draw and take it; None when the renderer is closed.

        It comes with the annotations to hide on its page, and how many times those changed.
        """
        with self._condition:
            while not self._closed:
                for channel in sorted(self._wanted, key=lambda name: (name != "view", name)):
                    wanted = self._wanted[channel]
                    pending = [key for key in wanted if key not in self._in_progress]
                    if pending:
                        key = min(pending, key=lambda candidate: (wanted[candidate], candidate))
                        self._in_progress.add(key)
                        return key, self._hidden_on(key.source), self._page_changes.get(key.source, 0)
                self._condition.wait()
            return None

    def _hidden_on(self, source: int) -> frozenset[DrawnAnnotation]:
        """What Poppler leaves out of a page, by its source index."""
        nothing: frozenset[DrawnAnnotation] = frozenset()
        return self._hidden.get(source, nothing) | self._hidden_fields.get(source, nothing)

    def _work(self) -> None:
        """Body of a worker thread: draw the requested tiles one after another."""
        sources = PopplerSources(lambda: self._spans)
        while (request := self._next_request()) is not None:
            key, hidden, changes = request
            with POPPLER_DRAWING:
                sources.hide_annotations(key.source, hidden)
            texture = draw_tile(sources.page(key.source), key)
            GLib.idle_add(self._deliver, key, texture, changes)

    def _deliver(self, key: TileKey, texture: Gdk.Texture, changes: int) -> bool:
        """Store a drawn tile and announce it, in the main thread.

        One drawn before what its page shows changed (its hidden annotations, its PDF) is dropped, and drawn again
        when it is asked for.
        """
        with self._condition:
            self._in_progress.discard(key)
            if self._closed:
                return GLib.SOURCE_REMOVE
            outdated = changes != self._page_changes.get(key.source, 0)
            if not outdated:
                for wanted in self._wanted.values():
                    wanted.pop(key, None)
        if outdated:
            self.emit("tile-rendered", key.source)
            return GLib.SOURCE_REMOVE
        self._cache[key] = texture
        self._stale.pop(key, None)
        self._cache_bytes += texture.get_width() * texture.get_height() * BYTES_PER_PIXEL
        self._trim_cache()
        self.emit("tile-rendered", key.source)
        return GLib.SOURCE_REMOVE

    def _trim_cache(self) -> None:
        """Forget the tiles used longest ago until the cache fits in its limit."""
        while self._cache_bytes > CACHE_LIMIT_BYTES and len(self._cache) > 1:
            _key, texture = self._cache.popitem(last=False)
            self._cache_bytes -= texture.get_width() * texture.get_height() * BYTES_PER_PIXEL


def _different(before: dict[int, frozenset[DrawnAnnotation]], after: dict[int, frozenset[DrawnAnnotation]]) -> set[int]:
    """The pages, by source index, of which something else is left out."""
    return {source for source in {*before, *after} if before.get(source) != after.get(source)}


def measure(span: SourceSpan) -> list[Size]:
    """The size of each page of a source PDF, as Poppler shows it, opened apart: whether its pages can be drawn.

    Raises:
        GLib.Error: Poppler cannot open the PDF.
        ValueError: Poppler finds fewer pages than it has (_sizes).
    """
    uri = GLib.filename_to_uri(str(span.path.resolve()), None)
    return _sizes(Poppler.Document.new_from_file(uri, span.password or None), span.page_count)


def _sizes(document: Poppler.Document, page_count: int) -> list[Size]:
    """The size of each of the pages of a PDF read with Poppler, in points.

    Raises:
        ValueError: Poppler finds fewer: its page tree counts fewer pages (/Count) than it has, which pikepdf finds.
    """
    found = document.get_n_pages()
    if found < page_count:
        message = f"Poppler finds {found} pages of {page_count}"
        raise ValueError(message)
    return [document.get_page(index).get_size() for index in range(page_count)]


def grid(page_size: Size, scale: float) -> TileGrid:
    """Return how a page of this size, in points, is cut into tiles at a scale."""
    width = max(1, math.ceil(page_size[0] * scale))
    height = max(1, math.ceil(page_size[1] * scale))
    tile_size = max(width, height) if width * height <= MAX_WHOLE_PAGE_PIXELS else TILE_SIZE
    return TileGrid(width, height, tile_size)


def draw_tile(page: Poppler.Page, key: TileKey) -> Gdk.Texture:
    """Draw one tile of a page, turned, on a white background and return it as a texture (in any thread)."""
    tile_grid = grid(turned_size(page.get_size(), key.rotation), key.scale)
    x, y, width, height = tile_grid.tile_rectangle(key.column, key.row)
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    _draw(page, surface, (x, y), scale=key.scale, rotation=key.rotation, annotations=ALL_ANNOTATIONS)
    return Gdk.MemoryTexture.new(
        width,
        height,
        Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
        GLib.Bytes.new(bytes(surface.get_data())),
        surface.get_stride(),
    )


def draw_page(page: Poppler.Page, rotation: int, scale: float, *, straighten: float = 0.0) -> cairo.ImageSurface:
    """Draw a whole page, turned, on a white background, without its annotations or form fields (in any thread).

    The scale is in pixels per PDF point; the picture has the page's size at that scale, rounded to whole pixels. With
    straighten, the page is drawn turned that many degrees counterclockwise about its centre too (as it will look once
    straightened: text_layers.py), on the same picture: its corners go out of it, and white comes in.
    """
    width, height = turned_size(page.get_size(), rotation)
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, max(1, round(width * scale)), max(1, round(height * scale)))
    context = cairo.Context(surface)
    if straighten:
        centre = surface.get_width() / 2, surface.get_height() / 2
        context.translate(*centre)
        context.rotate(-math.radians(straighten))  # cairo's y goes down: its angles turn clockwise.
        context.translate(-centre[0], -centre[1])
    none = Poppler.RenderAnnotsFlags.NONE  # type: ignore[attr-defined]
    _draw(page, surface, (0, 0), scale=scale, rotation=rotation, annotations=none, context=context)
    return surface


def draw_area(page: Poppler.Page, area: Rectangle, scale: float) -> cairo.ImageSurface:
    """Draw an area of a page (in points, from its top left corner), with its annotations and form fields.

    It is on a white background, in any thread. The scale is in pixels per PDF point; the picture has the area's size at
    that scale, rounded to whole pixels.
    """
    left, top, right, bottom = area
    width, height = max(1, round((right - left) * scale)), max(1, round((bottom - top) * scale))
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, width, height)
    context = cairo.Context(surface)
    context.translate(-left * scale, -top * scale)
    _draw(page, surface, (0, 0), scale=scale, rotation=0, annotations=ALL_ANNOTATIONS, context=context)
    return surface


def _draw(  # noqa: PLR0913 (where the piece of the page is, and how it is drawn)
    page: Poppler.Page,
    surface: cairo.ImageSurface,
    corner: tuple[int, int],
    *,
    scale: float,
    rotation: int,
    annotations: Poppler.RenderAnnotsFlags,  # type: ignore[name-defined]
    context: cairo.Context | None = None,
) -> None:
    """Draw the piece of a page that starts at a corner (in pixels of the page turned and scaled) on a white surface.

    With a context, through it: on top of what it already does to the drawing.
    """
    source_size = page.get_size()
    if context is None:
        context = cairo.Context(surface)
    context.set_source_rgb(1, 1, 1)
    context.paint()
    context.translate(-corner[0], -corner[1])
    context.scale(scale, scale)
    _turn(context, source_size, rotation)
    with POPPLER_DRAWING:
        page.render_full(context, False, annotations)  # type: ignore[attr-defined]  # False: not printing
    surface.flush()


def _turn(context: cairo.Context, source_size: Size, rotation: int) -> None:
    """Turn the drawing clockwise, keeping the turned page at the top left corner (as layout.turn_point does)."""
    width, height = source_size
    origin = {90: (height, 0.0), 180: (width, height), 270: (0.0, width)}.get(rotation)
    if origin is not None:
        context.translate(*origin)
        context.rotate(math.radians(rotation))
