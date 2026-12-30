"""Drawing the document view: its pages, and what goes over them.

The tiles the renderer has ready, the annotations Penfold paints, the text selected, the matches of Find and the
outline of the annotation whose menu is open. Measures are in logical pixels unless they say "points" (PDF units) or
"device pixels".
"""

import functools
from collections.abc import Callable
from typing import TYPE_CHECKING

from gi.repository import Adw, Gdk, Graphene, Gsk, Gtk

from penfold.rendering.renderer import TileKey, grid, round_scale
from penfold.rendering.text_search import SearchResult
from penfold.ui.dark_pages import NO_LOOKS, DarkLooks, NightModeWatch, image_areas, paint_page
from penfold.ui.page_placement import PageBox
from penfold.ui.text_selection import source_selection

if TYPE_CHECKING:
    from penfold.ui.document_view import DocumentView

# Pages drawn ahead of the visible ones, so they are ready when scrolling.
PRELOAD_PAGES = 2
# A thin edge that fades outwards, like a soft shadow, drawn as plain rectangles: GTK's shadow and border nodes fail
# now and then with some of its renderers (invalid damage regions).
PAGE_EDGE_OPACITIES = (0.2, 0.08, 0.03)
WHITE = (1, 1, 1, 1)
SELECTION_OPACITY = 0.35
# Matches of Find on the page: all of them in yellow, the current one in orange (GNOME's palette).
MATCH_COLOR = (0.97, 0.89, 0.36, 0.45)
CURRENT_MATCH_COLOR = (1.0, 0.47, 0.0, 0.5)
# The outline of the annotation whose menu is open: its margin, width and corner radius, in pixels.
MARK_MARGIN = 3.0
MARK_WIDTH = 2.0
MARK_RADIUS = 4.0


def rgba(color: tuple[float, float, float, float]) -> Gdk.RGBA:
    """Build a Gdk.RGBA from red, green, blue and opacity between 0 and 1."""
    value = Gdk.RGBA()
    value.red, value.green, value.blue, value.alpha = color
    return value


def append_page_edge(snapshot: Gtk.Snapshot, x: float, y: float, width: float, height: float) -> None:
    """Draw the edge around a page, which fades outwards like a soft shadow (the document and the thumbnails)."""
    for distance, opacity in enumerate(PAGE_EDGE_OPACITIES, start=1):
        color = rgba((0, 0, 0, opacity))
        left, top = x - distance, y - distance
        ring_width, ring_height = width + 2 * distance, height + 2 * distance
        for edge in (
            (left, top, ring_width, 1),
            (left, top + ring_height - 1, ring_width, 1),
            (left, top + 1, 1, ring_height - 2),
            (left + ring_width - 1, top + 1, 1, ring_height - 2),
        ):
            snapshot.append_color(color, Graphene.Rect().init(*edge))


def append_paper(snapshot: Gtk.Snapshot, x: float, y: float, width: float, height: float) -> None:
    """Draw the white paper of a page, under what Poppler draws of it."""
    snapshot.append_color(rgba(WHITE), Graphene.Rect().init(x, y, width, height))


class ViewDrawing:
    """Draws the pages a document view shows, with the tiles the renderer has ready, and what goes over them."""

    def __init__(self, view: "DocumentView") -> None:
        """Nothing drawn until the view has a document; no matches of Find."""
        self._view = view
        # How the pages look now in night mode, found at each drawing (none until the first).
        self.looks: DarkLooks = NO_LOOKS
        self._matches: dict[int, list[SearchResult]] = {}
        self._current_match: SearchResult | None = None
        # Logical pixels of one device pixel, and the scale of the tiles at the current zoom (set at each draw).
        self._pixel, self._scale = 1.0, 1.0
        # How the pages look in night mode: the looks are found at each drawing, and a change draws again.
        self._night_mode = NightModeWatch(view.queue_draw)

    def draw_pages(self, snapshot: Gtk.Snapshot, offset: tuple[float, float]) -> None:
        """Draw the visible pages, the view scrolled by offset, and ask the renderer for the tiles they need."""
        assert self._view.renderer is not None
        self.looks = self._night_mode.looks()
        offset_x, offset_y = offset
        device_scale = self._device_scale()
        scale = round_scale(self._view.zoom * device_scale)
        visible = self._view.visible_boxes()
        wanted: dict[TileKey, int] = {}
        self._pixel = 1 / device_scale
        self._scale = scale
        for box in visible:
            # On whole device pixels, so tiles are copied pixel for pixel instead of resampled (sharp text).
            x = round((box.x - offset_x) * device_scale) / device_scale
            y = round((box.y - offset_y) * device_scale) / device_scale
            ready, missing = [], False
            for key in self._visible_tiles(box, scale, offset_x, offset_y):
                texture = self._view.renderer.texture(key)
                if texture is None:
                    wanted[key] = abs(box.page - self._view.current_page)
                    missing = True
                else:
                    ready.append((key, texture))
            draw_tiles = functools.partial(self._draw_tiles, origin=(x, y), box=box, ready=ready, missing=missing)
            self._draw_page(snapshot, x, y, box, draw_tiles)
            self._draw_over_page(snapshot, x, y, box, draw_tiles)
            if not self._view.presenting:
                self._draw_matches(snapshot, x, y, box)
                self._draw_selection(snapshot, x, y, box)
                shown = self._view.renderer.layout[box.page]
                self._view.area_drawer.snapshot(snapshot, shown, (x, y), self._view.zoom)
        for page in self._nearby_pages(visible):
            for key in self._all_tiles(page, scale):
                wanted.setdefault(key, PRELOAD_PAGES + abs(page - self._view.current_page))
        self._view.renderer.request(wanted)

    def _device_scale(self) -> float:
        """Device pixels per logical pixel (2 on a HiDPI screen, 1.25 with fractional scaling…)."""
        native = self._view.get_native()
        surface = native.get_surface() if native else None
        return surface.get_scale() if surface else float(self._view.get_scale_factor())

    def _draw_over_page(
        self, snapshot: Gtk.Snapshot, x: float, y: float, box: PageBox, draw_tiles: Callable[[Gtk.Snapshot], None]
    ) -> None:
        """Draw what goes over a page: its annotations, the one outlined, and what is being edited or placed on it."""
        assert self._view.renderer is not None
        shown = self._view.renderer.layout[box.page]
        if self._view.handle_editor is not None:
            self._view.handle_editor.snapshot_frame(snapshot, shown, (x, y), self._view.zoom)
        self._draw_annotations(snapshot, x, y, box, draw_tiles)
        self._draw_mark(snapshot, x, y, box)
        if self._view.image_placer is not None:
            self._view.image_placer.snapshot(snapshot, box.page, (x, y), self._view.zoom)
        if self._view.handle_editor is not None:
            self._view.handle_editor.snapshot_handles(snapshot, shown, (x, y), self._view.zoom)

    def _draw_page(
        self, snapshot: Gtk.Snapshot, x: float, y: float, box: PageBox, draw_tiles: Callable[[Gtk.Snapshot], None]
    ) -> None:
        """Draw the edge of a page, and its white paper with its tiles over it, with their looks in night mode.

        Only the page and its annotations take the looks: the selection, the matches, the handles and the frames keep
        their colours.
        """
        if not self._view.presenting:
            append_page_edge(snapshot, x, y, box.width, box.height)

        def draw(snapshot: Gtk.Snapshot) -> None:
            append_paper(snapshot, x, y, box.width, box.height)
            draw_tiles(snapshot)

        paint_page(snapshot, self.looks, draw, self._image_areas(x, y, box))

    def _image_areas(self, x: float, y: float, box: PageBox) -> list[Graphene.Rect]:
        """Where the images Poppler draws on a page are in the view, if they look different from the page."""
        if not self.looks.images_apart or self._view.renderer is None or self._view.document is None:
            return []
        page = self._view.renderer.layout[box.page]
        drawn = self._view.annotation_layer.drawn_images.get(page.source, [])
        return image_areas(self._view.document, drawn, page, (x, y, self._view.zoom))

    def _visible_tiles(self, box: PageBox, scale: float, offset_x: float, offset_y: float) -> list[TileKey]:
        """Tiles of a page that intersect the visible part of the view."""
        assert self._view.renderer is not None
        tiles = grid(self._view.renderer.page_sizes[box.page], scale)
        pixels_per_logical = scale / self._view.zoom
        left = max(0.0, (offset_x - box.x) * pixels_per_logical)
        top = max(0.0, (offset_y - box.y) * pixels_per_logical)
        right = min(tiles.width, (offset_x + self._view.get_width() - box.x) * pixels_per_logical)
        bottom = min(tiles.height, (offset_y + self._view.get_height() - box.y) * pixels_per_logical)
        return [
            self._view.renderer.tile_key(box.page, scale, column, row)
            for row in range(int(top // tiles.tile_size), min(tiles.rows, int(bottom // tiles.tile_size) + 1))
            for column in range(int(left // tiles.tile_size), min(tiles.columns, int(right // tiles.tile_size) + 1))
        ]

    def _all_tiles(self, page: int, scale: float) -> list[TileKey]:
        """Tiles of a page drawn ahead of time: only pages drawn whole, so preloading never eats much memory."""
        assert self._view.renderer is not None
        tiles = grid(self._view.renderer.page_sizes[page], scale)
        return [self._view.renderer.tile_key(page, scale)] if tiles.columns == tiles.rows == 1 else []

    def _nearby_pages(self, visible: list[PageBox]) -> list[int]:
        if not visible:
            return []
        first, last = visible[0].page, visible[-1].page
        return [
            page
            for page in range(max(0, first - PRELOAD_PAGES), min(self._view.page_count, last + PRELOAD_PAGES + 1))
            if not first <= page <= last
        ]

    def _draw_placeholder(self, snapshot: Gtk.Snapshot, x: float, y: float, box: PageBox, scale: float) -> None:
        """While tiles of a page are missing, show the same page drawn at another zoom, stretched."""
        assert self._view.renderer is not None
        snapshot.push_clip(Graphene.Rect().init(x, y, box.width, box.height))
        for key, texture in self._view.renderer.closest_textures(box.page, scale):
            if key.scale != scale:
                self._append_tile(snapshot, x, y, key, texture)
        snapshot.pop()

    def _append_tile(self, snapshot: Gtk.Snapshot, x: float, y: float, key: TileKey, texture: Gdk.Texture) -> None:
        """Draw a tile; exact tiles (at the current zoom) one texture pixel per device pixel, others stretched."""
        assert self._view.renderer is not None
        tile_x, tile_y, width, height = self._view.renderer.key_grid(key).tile_rectangle(key.column, key.row)
        exact = key.scale == self._scale
        logical = self._pixel if exact else self._view.zoom / key.scale
        bounds = Graphene.Rect().init(x + tile_x * logical, y + tile_y * logical, width * logical, height * logical)
        scaling = Gsk.ScalingFilter.NEAREST if exact else Gsk.ScalingFilter.LINEAR
        snapshot.append_scaled_texture(texture, scaling, bounds)

    def add_matches(self, results: list[SearchResult]) -> None:
        """Highlight more matches of Find on their pages."""
        for result in results:
            self._matches.setdefault(result.page, []).append(result)
        if any(box.page in self._matches for box in self._view.visible_boxes()):
            self._view.queue_draw()

    def set_current_match(self, result: SearchResult | None) -> None:
        """Highlight the current match of Find differently from the others."""
        self._current_match = result
        self._view.queue_draw()

    def clear_matches(self) -> None:
        """Remove every highlight of Find."""
        self._matches, self._current_match = {}, None
        self._view.queue_draw()

    @property
    def has_matches(self) -> bool:
        """Whether matches of Find are highlighted."""
        return bool(self._matches)

    def _draw_tiles(
        self,
        snapshot: Gtk.Snapshot,
        *,
        origin: tuple[float, float],
        box: PageBox,
        ready: list[tuple[TileKey, Gdk.Texture]],
        missing: bool,
    ) -> None:
        """Draw the tiles of a page at the current zoom, over the page at another zoom if some are missing."""
        x, y = origin
        if missing:
            self._draw_placeholder(snapshot, x, y, box, self._scale)
        for key, texture in ready:
            self._append_tile(snapshot, x, y, key, texture)

    def _draw_annotations(
        self, snapshot: Gtk.Snapshot, x: float, y: float, box: PageBox, draw_tiles: Callable[[Gtk.Snapshot], None]
    ) -> None:
        """Paint the annotations Penfold paints of a page over it, and the one being made."""
        assert self._view.renderer is not None
        page = self._view.renderer.layout[box.page]
        self._view.annotation_layer.snapshot(
            snapshot, page, (x, y, self._view.zoom), draw_tiles, also=self._view.preview, looks=self.looks
        )

    def _draw_mark(self, snapshot: Gtk.Snapshot, x: float, y: float, box: PageBox) -> None:
        """Outline the marked annotation, if it is on this page, in the accent colour."""
        if self._view.marked is None or self._view.renderer is None:
            return
        page = self._view.renderer.layout[box.page]
        bounds = self._view.annotation_bounds(page, self._view.marked)
        if bounds is None:
            return
        left, top, right, bottom = bounds
        zoom = self._view.zoom
        outline = Gsk.RoundedRect()  # init_from_rect fills it in place (what it returns is empty in Python).
        outline.init_from_rect(
            Graphene.Rect().init(
                x + left * zoom - MARK_MARGIN,
                y + top * zoom - MARK_MARGIN,
                (right - left) * zoom + 2 * MARK_MARGIN,
                (bottom - top) * zoom + 2 * MARK_MARGIN,
            ),
            MARK_RADIUS,
        )
        color = Adw.StyleManager.get_default().get_accent_color_rgba()
        snapshot.append_border(outline, [MARK_WIDTH] * 4, [color] * 4)

    def _draw_matches(self, snapshot: Gtk.Snapshot, x: float, y: float, box: PageBox) -> None:
        for result in self._matches.get(box.page, []):
            color = rgba(CURRENT_MATCH_COLOR if result is self._current_match else MATCH_COLOR)
            for left, top, right, bottom in result.rectangles:
                bounds = Graphene.Rect().init(
                    x + left * self._view.zoom,
                    y + top * self._view.zoom,
                    (right - left) * self._view.zoom,
                    (bottom - top) * self._view.zoom,
                )
                snapshot.append_color(color, bounds)

    def _draw_selection(self, snapshot: Gtk.Snapshot, x: float, y: float, box: PageBox) -> None:
        """Highlight the selected text of a page with the accent colour."""
        if self._view.selection is None or self._view.content is None or self._view.renderer is None:
            return
        selection = self._view.selection.page_selections(self._view.renderer.page_sizes).get(box.page)
        if selection is None:
            return
        color = Adw.StyleManager.get_default().get_accent_color_rgba()
        color.alpha = SELECTION_OPACITY
        page = self._view.renderer.layout[box.page]
        rectangles = self._view.content.selection_rectangles(
            page.source, source_selection(page, selection), self._view.selection.style
        )
        for left, top, right, bottom in (page.from_source(rectangle) for rectangle in rectangles):
            bounds = Graphene.Rect().init(
                x + left * self._view.zoom,
                y + top * self._view.zoom,
                (right - left) * self._view.zoom,
                (bottom - top) * self._view.zoom,
            )
            snapshot.append_color(color, bounds)
