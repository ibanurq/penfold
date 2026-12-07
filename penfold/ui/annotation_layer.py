"""The annotations Penfold paints over a drawn page: on the pages of the document and on their thumbnails.

Poppler draws a page with the annotations of its PDF that are left as they are. Penfold paints the others on top: those
it manages (made or changed in Penfold) and those of the PDF moved as they are, with the drawing their program made. The
page and its thumbnail paint the same ones the same way.

In night mode they follow the look of the pages, and the images among them the look of the images (see dark_pages).
"""

import itertools
from collections.abc import Callable, Iterable

import cairo
from gi.repository import Graphene, Gsk, Gtk

from penfold.document.annotations import Annotation, Kind
from penfold.document.appearance import stroke_curves
from penfold.document.geometry import turn_point
from penfold.rendering.annotation_painter import highlight_areas, highlight_tint, paint_annotations
from penfold.rendering.kept_look import KeptLooks, paint_look
from penfold.rendering.layout import ShownPage
from penfold.ui.dark_pages import NO_LOOKS, DarkLooks, filtered

# Where a page is drawn: the left and top of the page, and how many pixels a point of the page takes.
Placement = tuple[float, float, float]
# Where the page is drawn again, tinted: a rectangle, or a path's stroke.
type Clip = Graphene.Rect | tuple[Gsk.Path, Gsk.Stroke]


class AnnotationLayer:
    """The annotations Penfold paints over the pages, by the source index of their page."""

    def __init__(self) -> None:
        """Start with none; update gives them, and kept_looks the drawings of those changed as they are."""
        self.painted: dict[int, list[Annotation]] = {}
        # The images Poppler draws with their page (those of the PDF left as they are), by the source index of the page.
        self.drawn_images: dict[int, list[Annotation]] = {}
        self.kept_looks: KeptLooks | None = None

    def update(self, annotations: Iterable[Annotation], left_out: Annotation | None = None) -> set[int]:
        """Paint these annotations, but for one left out (being edited); return the source pages that changed."""
        old, self.painted, self.drawn_images = self.painted, {}, {}
        for annotation in annotations:
            if not annotation.managed and not annotation.changed_as_is:
                if annotation.kind is Kind.IMAGE:
                    self.drawn_images.setdefault(annotation.page, []).append(annotation)
            elif annotation is not left_out:
                self.painted.setdefault(annotation.page, []).append(annotation)
        return {source for source in {*old, *self.painted} if old.get(source) != self.painted.get(source)}

    def snapshot(  # noqa: PLR0913 (where the page is, how to draw it again, one being made and the looks)
        self,
        snapshot: Gtk.Snapshot,
        page: ShownPage,
        placement: Placement,
        draw_page: Callable[[Gtk.Snapshot], None],
        *,
        also: Annotation | None = None,
        looks: DarkLooks = NO_LOOKS,
    ) -> None:
        """Paint the annotations of a page over it, as they will be saved, and one more (being made) if given.

        A highlight or a highlighter multiplies the page under it by its colour: GTK paints a node apart from what is
        under it, so the page is drawn again (draw_page) in each area, or in a highlighter's strokes, tinted. In dark
        style, each with the look of the pages, but images with theirs.
        """
        annotations = self.painted.get(page.source, [])
        if also is not None and also.page == page.source:
            annotations = [*annotations, also]
        no_offset = Graphene.Vec4().init(0, 0, 0, 0)
        for annotation in annotations:
            if not annotation.multiplied or not annotation.managed:
                continue
            tint = Graphene.Matrix().init_scale(*highlight_tint(annotation))
            for clip in _clips(page, annotation, placement):
                _push_clip(snapshot, clip)
                with filtered(snapshot, looks.page):
                    snapshot.push_color_matrix(tint, no_offset)
                    draw_page(snapshot)
                    snapshot.pop()
                snapshot.pop()
        # Those moved as they are first, then those Penfold manages: in runs, the images apart if they look different.
        kept = [item for item in annotations if not item.managed and self._kept_look(item) is not None]
        managed = [item for item in annotations if item.managed and not item.multiplied]
        for images, run in itertools.groupby(
            [*kept, *managed], key=lambda item: looks.images_apart and item.kind is Kind.IMAGE
        ):
            with filtered(snapshot, looks.images if images else looks.page):
                self._paint(snapshot, page, placement, list(run))

    def _kept_look(self, annotation: Annotation) -> cairo.RecordingSurface | None:
        return None if self.kept_looks is None else self.kept_looks.look(annotation)

    def _paint(
        self, snapshot: Gtk.Snapshot, page: ShownPage, placement: Placement, annotations: list[Annotation]
    ) -> None:
        """Paint annotations with cairo, in order: those moved as they are with their drawing, others as Penfold."""
        x, y, zoom = placement
        width, height = page.size
        context = snapshot.append_cairo(Graphene.Rect().init(x, y, width * zoom, height * zoom))
        context.translate(x, y)
        context.scale(zoom, zoom)
        for annotation in annotations:
            if annotation.managed:
                paint_annotations(context, page, [annotation], highlights=False)
            elif (look := self._kept_look(annotation)) is not None:
                paint_look(context, page, annotation, look)


def _clips(page: ShownPage, annotation: Annotation, placement: Placement) -> list[Clip]:
    """Where a highlight or a highlighter tints the page in the view.

    Its areas (a highlighter's rectangle), or a highlighter's strokes, all as one line, as in the PDF.
    """
    if annotation.kind is Kind.FREEHAND:
        return [_strokes(page, annotation, placement)]
    x, y, zoom = placement
    return [
        Graphene.Rect().init(x + left * zoom, y + top * zoom, (right - left) * zoom, (bottom - top) * zoom)
        for left, top, right, bottom in highlight_areas(page, annotation)
    ]


def _push_clip(snapshot: Gtk.Snapshot, clip: Clip) -> None:
    if isinstance(clip, Graphene.Rect):
        snapshot.push_clip(clip)
    else:
        snapshot.push_stroke(*clip)


def _strokes(page: ShownPage, annotation: Annotation, placement: Placement) -> tuple[Gsk.Path, Gsk.Stroke]:
    """A freehand drawing's strokes in the view, as smooth curves, and their line, with round ends and corners."""
    x, y, zoom = placement

    def shown(point: tuple[float, float]) -> tuple[float, float]:
        turned_x, turned_y = turn_point(*point, page.source_size, page.rotation)
        return x + turned_x * zoom, y + turned_y * zoom

    builder = Gsk.PathBuilder()
    for points in annotation.strokes:
        builder.move_to(*shown(points[0]))
        curves = stroke_curves(list(points))
        for first, second, end in curves:
            builder.cubic_to(*shown(first), *shown(second), *shown(end))
        if not curves:
            builder.line_to(*shown(points[0]))  # A dot.
    stroke = Gsk.Stroke.new(annotation.style.line_width * zoom)
    stroke.set_line_cap(Gsk.LineCap.ROUND)
    stroke.set_line_join(Gsk.LineJoin.ROUND)
    return builder.to_path(), stroke
