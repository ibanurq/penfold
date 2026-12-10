"""Painting the annotations Penfold manages on the pages shown, with cairo, as they look once saved.

They are painted over the page.

The measurements are those of their drawing in the PDF (document/appearance.py). Poppler paints the PDF's own
annotations with the page; these are painted on top of it.
"""

import contextlib
import math
from collections.abc import Iterable, Iterator

import cairo

from penfold.document.annotations import (
    FILL_STRENGTH,
    KEPT_DRAWINGS,
    LINE_WIDTH,
    TEXT_BOX_BORDER,
    TEXT_BOXES,
    Annotation,
    Kind,
    LineEnds,
    tint,
)
from penfold.document.appearance import (
    ATTACHMENT_SQUARE,
    BUBBLE,
    BUBBLE_GRID,
    BUBBLE_LINES,
    COMMENT_LINE_WIDTH,
    COMMENT_SIZE,
    COMMENT_TEXT_LINE_WIDTH,
    PAPERCLIP,
    PAPERCLIP_LINE_WIDTH,
    arrowhead_wings,
    arrowheads,
    background_color,
    dashes,
    squiggle,
    stroke_curves,
)
from penfold.document.callouts import drawn_line
from penfold.document.clouds import Bump, cloud_bumps, ellipse_bumps, rectangle_bumps
from penfold.document.geometry import Rectangle
from penfold.rendering.image_look import paint_kept_drawing
from penfold.rendering.layout import ShownPage
from penfold.rendering.text_box import paint_text_box

BLACK = (0.0, 0.0, 0.0)
Point = tuple[float, float]


def paint_annotations(
    context: cairo.Context, page: ShownPage, annotations: Iterable[Annotation], *, highlights: bool = True
) -> None:
    """Paint annotations of a page on a context measured in the page's points as shown, from its top left corner.

    Highlights and highlighters multiply their colour with what is under them on the context. Where the page is not on
    the context (on the screen, GTK paints each node apart), leave them out and tint the page with highlight_tint
    instead.
    """
    for annotation in annotations:
        if annotation.multiplied and not highlights:
            continue
        context.save()
        # Saving does not keep the path: one left by the one before (where a text box's text starts) would be joined
        # by a straight line to the first arc of a circle or a cloud.
        context.new_path()
        if annotation.kind is Kind.COMMENT:
            _paint_comment(context, page, annotation)  # Upright, whatever the turn.
        elif annotation.kind is Kind.FILE_ATTACHMENT:
            _paint_file_attachment(context, page, annotation)  # Upright too.
        elif annotation.kind in TEXT_BOXES:
            context.save()
            context.transform(turn_matrix(page))
            paint_callout_line(context, annotation)
            _paint_box_cloud(context, annotation)
            context.restore()
            _paint_text_box(context, page, annotation)
        elif annotation.kind in KEPT_DRAWINGS:
            context.transform(turn_matrix(page))
            paint_kept_drawing(context, annotation)
        else:
            context.transform(turn_matrix(page))
            if annotation.highlighter:
                context.set_operator(cairo.OPERATOR_MULTIPLY)
            _paint_on_unturned_page(context, annotation)
        context.restore()


def highlight_tint(annotation: Annotation) -> tuple[float, float, float]:
    """What a highlight or a highlighter multiplies each colour of the page by: its colour, at its opacity."""
    red, green, blue = tint(annotation.color or BLACK, annotation.style.opacity)
    return red, green, blue


def highlight_areas(page: ShownPage, annotation: Annotation) -> list[Rectangle]:
    """The areas a highlight marks on the page as shown, or a highlighter's rectangle (a freehand drawing has none)."""
    if annotation.highlighter:
        return [page.from_source(annotation.rectangle)] if annotation.kind is Kind.RECTANGLE else []
    return [page.from_source(quad) for quad in annotation.quads]


def turn_matrix(page: ShownPage) -> cairo.Matrix:
    """From the page unturned to the page as shown, turned clockwise by Penfold."""
    width, height = page.source_size
    match page.rotation:
        case 90:
            return cairo.Matrix(0, 1, -1, 0, height, 0)
        case 180:
            return cairo.Matrix(-1, 0, 0, -1, width, height)
        case 270:
            return cairo.Matrix(0, -1, 1, 0, 0, width)
        case _:
            return cairo.Matrix()


def _paint_on_unturned_page(context: cairo.Context, annotation: Annotation) -> None:
    """Paint an annotation drawn with lines or areas, at its opacity, as each part is painted in the PDF."""
    context.set_source_rgba(*(annotation.color or BLACK), annotation.style.opacity)
    context.set_line_width(annotation.style.line_width)
    match annotation.kind:
        case Kind.HIGHLIGHT:
            _paint_highlight(context, annotation)
        case Kind.UNDERLINE | Kind.STRIKE_OUT:
            _paint_text_lines(context, annotation)
        case Kind.SQUIGGLY:
            _paint_squiggles(context, annotation)
        case Kind.RECTANGLE | Kind.CIRCLE:
            _paint_shape(context, annotation)
        case Kind.POLYGON:
            _paint_closed_shape(context, annotation)
        case Kind.ARROW:
            if annotation.line is not None:
                _paint_open_line(context, annotation, [annotation.line[:2], annotation.line[2:]])
        case Kind.POLYLINE:
            _paint_open_line(context, annotation, list(annotation.vertices), round_corners=True)
        case Kind.FREEHAND:
            _paint_freehand(context, annotation)


def _paint_highlight(context: cairo.Context, annotation: Annotation) -> None:
    """The marked areas, multiplied over the text, so that it stays as dark as it was."""
    context.set_operator(cairo.OPERATOR_MULTIPLY)
    for left, top, right, bottom in annotation.quads:
        context.rectangle(left, top, right - left, bottom - top)
    context.fill()


def _paint_text_lines(context: cairo.Context, annotation: Annotation) -> None:
    """A line under each marked area (lifted by half the line, inside it), or across its middle."""
    for left, top, right, bottom in annotation.quads:
        y = bottom - annotation.style.line_width / 2 if annotation.kind is Kind.UNDERLINE else (top + bottom) / 2
        context.move_to(left, y)
        context.line_to(right, y)
    context.stroke()


def _paint_squiggles(context: cairo.Context, annotation: Annotation) -> None:
    """A zigzag along the bottom of each marked area, inside it, with round corners."""
    context.set_line_join(cairo.LINE_JOIN_ROUND)
    for left, top, right, bottom in annotation.quads:
        first, *others = squiggle((left, bottom), (right, bottom), (left, top), annotation.style.line_width)
        context.move_to(*first)
        for point in others:
            context.line_to(*point)
    context.stroke()


def _paint_shape(context: cairo.Context, annotation: Annotation) -> None:
    """A line just inside the rectangle, or the ellipse it holds, with a soft fill inside if it has one.

    The paths start where the PDF's do, so that the dashes fall in the same places: the rectangle at its bottom left
    corner, going right; the ellipse at its top, clockwise. A highlighter's rectangle is filled with its colour, without
    a line. A cloudy one's bumps go round its rectangle, or the ellipse it holds, outside it, as a cloud's round its
    vertices.
    """
    if annotation.highlighter:
        left, top, right, bottom = annotation.rectangle
        context.rectangle(left, top, right - left, bottom - top)
        context.fill()
        return
    if annotation.style.cloudy:
        left, top, right, bottom = annotation.rectangle
        width = annotation.style.line_width
        context.set_line_join(cairo.LINE_JOIN_ROUND)
        shape_bumps = rectangle_bumps if annotation.kind is Kind.RECTANGLE else ellipse_bumps
        _cloud_path(context, shape_bumps((left, bottom, right, top), width))
        context.close_path()
        _fill_and_stroke(context, annotation)
        return
    context.set_dash(dashes(annotation.style))
    inset = annotation.style.line_width / 2
    left, top, right, bottom = annotation.rectangle
    left, top, right, bottom = left + inset, top + inset, right - inset, bottom - inset
    if annotation.kind is Kind.RECTANGLE:
        context.move_to(left, bottom)
        for corner in ((right, bottom), (right, top), (left, top)):
            context.line_to(*corner)
        context.close_path()
    elif right > left and bottom > top:
        context.save()
        context.translate((left + right) / 2, (top + bottom) / 2)
        context.scale((right - left) / 2, (bottom - top) / 2)
        context.arc(0, 0, 1, -math.pi / 2, 3 * math.pi / 2)
        context.restore()  # Before stroking, so that the line keeps its width all round.
    _fill_and_stroke(context, annotation)


def _paint_closed_shape(context: cairo.Context, annotation: Annotation) -> None:
    """A polygon (a cloud, with a cloudy line), with round corners, as in the PDF."""
    if not annotation.vertices:
        return
    context.set_line_join(cairo.LINE_JOIN_ROUND)
    if annotation.style.cloudy:
        _cloud_path(context, cloud_bumps(annotation.vertices, annotation.style.line_width))
    else:
        _polygon_path(context, annotation)
    context.close_path()
    _fill_and_stroke(context, annotation)


def _polygon_path(context: cairo.Context, annotation: Annotation) -> None:
    """Straight lines from vertex to vertex (the last back to the first, as it is closed), solid or dashed."""
    context.set_dash(dashes(annotation.style))
    start, *others = annotation.vertices
    context.move_to(*start)
    for vertex in others:
        context.line_to(*vertex)


def _cloud_path(context: cairo.Context, bumps: tuple[Bump, ...]) -> None:
    """The bumps of a cloudy line, always solid (document/clouds.py).

    Each starts where the one before ended; where one was left out, a straight line joins them.
    """
    for bump in bumps:
        draw_arc = context.arc if bump.sweep > 0 else context.arc_negative
        draw_arc(*bump.centre, bump.radius, bump.start, bump.end)


def _fill_and_stroke(context: cairo.Context, annotation: Annotation) -> None:
    """Stroke the path of a closed shape, after filling it with a soft tint of its colour if it is filled."""
    if annotation.style.filled:
        line = context.get_source()
        context.set_source_rgba(*tint(annotation.color or BLACK, FILL_STRENGTH), annotation.style.opacity)
        context.fill_preserve()
        context.set_source(line)
    context.stroke()


def _paint_open_line(
    context: cairo.Context, annotation: Annotation, points: list[Point], *, round_corners: bool = False
) -> None:
    """The line of an arrow or a polyline through its points, then its open arrowheads, solid and with round ends.

    Its corners are round if asked, as in the PDF (document/appearance.py).
    """
    if not points:
        return
    context.set_dash(dashes(annotation.style))
    if round_corners:
        context.set_line_join(cairo.LINE_JOIN_ROUND)
    start, *others = points
    context.move_to(*start)
    for point in others:
        context.line_to(*point)
    context.stroke()
    context.set_dash([])
    context.set_line_cap(cairo.LINE_CAP_ROUND)
    context.set_line_join(cairo.LINE_JOIN_ROUND)
    for tip, tail in arrowheads(points, annotation.style.line_ends):
        first, second = arrowhead_wings(tip, tail, annotation.style.line_width)
        context.move_to(*first)
        context.line_to(*tip)
        context.line_to(*second)
        context.stroke()


def _paint_freehand(context: cairo.Context, annotation: Annotation) -> None:
    """Each stroke as a smooth curve through its points, with round ends and corners (a lone point, a dot).

    A highlighter's strokes are one line, as in the PDF: where they cross, its colour is not multiplied twice.
    """
    context.set_dash(dashes(annotation.style))
    context.set_line_cap(cairo.LINE_CAP_ROUND)
    context.set_line_join(cairo.LINE_JOIN_ROUND)
    for stroke in annotation.strokes:
        first = stroke[0]
        context.move_to(*first)
        curves = stroke_curves(list(stroke))
        for curve in curves:
            context.curve_to(*(coordinate for point in curve for coordinate in point))
        if not curves:
            context.line_to(*first)
        if not annotation.highlighter:
            context.stroke()
    if annotation.highlighter:
        context.stroke()


def paint_callout_line(context: cairo.Context, annotation: Annotation) -> None:
    """A callout's line, a point wide and in its colour, and its open arrowhead at its tip, as in the PDF.

    The context is measured in the page's points unturned; its box is painted over it. A text box has no line.
    """
    line = drawn_line(annotation)
    if not line:
        return
    context.set_source_rgb(*(annotation.color or BLACK))
    context.set_line_width(LINE_WIDTH)
    context.set_line_cap(cairo.LINE_CAP_ROUND)
    context.set_line_join(cairo.LINE_JOIN_ROUND)
    start, *others = line
    context.move_to(*start)
    for point in others:
        context.line_to(*point)
    context.stroke()
    for tip, tail in arrowheads(line, LineEnds.END):
        first, second = arrowhead_wings(tip, tail, LINE_WIDTH)
        context.move_to(*first)
        context.line_to(*tip)
        context.line_to(*second)
        context.stroke()


def _paint_box_cloud(context: cairo.Context, annotation: Annotation) -> None:
    """A text box's cloudy border, if it has one: its bumps round its box, filled with its background, as in the PDF.

    The context is measured in the page's points unturned; the box is painted over it, without its background.
    """
    if not annotation.style.cloudy:
        return
    left, top, right, bottom = annotation.rectangle
    color = annotation.color or BLACK
    context.set_line_join(cairo.LINE_JOIN_ROUND)
    _cloud_path(context, rectangle_bumps((left, bottom, right, top), TEXT_BOX_BORDER))
    context.close_path()
    behind = background_color(color, annotation.style.background)
    if behind is not None:
        context.set_source_rgb(*behind)
        context.fill_preserve()
    context.set_source_rgb(*color)
    context.set_line_width(TEXT_BOX_BORDER)
    context.stroke()


def _paint_text_box(context: cairo.Context, page: ShownPage, annotation: Annotation) -> None:
    """The text box, turned as its text reads: turned with the page since it was written (text_turn)."""
    left, top, right, bottom = page.from_source(annotation.rectangle)
    turn = (page.rotation - annotation.text_turn) % 360
    shown_width, shown_height = right - left, bottom - top
    size = (shown_height, shown_width) if turn % 180 else (shown_width, shown_height)
    context.translate((left + right) / 2, (top + bottom) / 2)
    context.rotate(math.radians(turn))
    context.translate(-size[0] / 2, -size[1] / 2)
    paint_text_box(context, annotation.text, size, annotation.color or BLACK, annotation.style)


def _paint_comment(context: cairo.Context, page: ShownPage, annotation: Annotation) -> None:
    """The speech bubble, filled with its colour and outlined in black, with three lines of text.

    Upright, it keeps the corner that is its top left on the unturned page, as viewers do with NoRotate (12.5.3).
    """
    corner = _icon_corner(page, annotation)
    _paint_icon_outline(context, corner, annotation, BUBBLE)
    with _icon_grid(context, corner):
        for start_x, start_y, end_x, end_y in BUBBLE_LINES:
            context.move_to(start_x, start_y)
            context.line_to(end_x, end_y)
    context.set_line_width(COMMENT_TEXT_LINE_WIDTH)
    context.stroke()


def _paint_file_attachment(context: cairo.Context, page: ShownPage, annotation: Annotation) -> None:
    """The square, filled with its colour and outlined in black, with the paperclip inside; upright, as a comment."""
    corner = _icon_corner(page, annotation)
    _paint_icon_outline(context, corner, annotation, ATTACHMENT_SQUARE)
    with _icon_grid(context, corner):
        _icon_path(context, PAPERCLIP)
    context.set_line_width(PAPERCLIP_LINE_WIDTH)
    context.stroke()


def _icon_corner(page: ShownPage, annotation: Annotation) -> Point:
    """Where an icon's top left corner is on the page shown: that of its rectangle on the unturned page."""
    left, top, _right, _bottom = annotation.rectangle
    corner_x, corner_y, _x, _y = page.from_source((left, top, left, top))
    return corner_x, corner_y


def _paint_icon_outline(
    context: cairo.Context, corner: Point, annotation: Annotation, outline: tuple[tuple[str, tuple[float, ...]], ...]
) -> None:
    """An icon's outline, closed, filled with its colour and outlined in black with round ends and joins."""
    with _icon_grid(context, corner):
        _icon_path(context, outline)
        context.close_path()
    context.set_source_rgb(*(annotation.color or BLACK))
    context.fill_preserve()
    context.set_source_rgb(*BLACK)
    context.set_line_width(COMMENT_LINE_WIDTH)
    context.set_line_cap(cairo.LINE_CAP_ROUND)
    context.set_line_join(cairo.LINE_JOIN_ROUND)
    context.stroke()


@contextlib.contextmanager
def _icon_grid(context: cairo.Context, corner: Point) -> Iterator[None]:
    """Draw paths in an icon's grid, from its corner; they stay, and lines are then as wide in points as in the PDF."""
    context.save()
    context.translate(*corner)
    context.scale(COMMENT_SIZE / BUBBLE_GRID, COMMENT_SIZE / BUBBLE_GRID)
    try:
        yield
    finally:
        context.restore()


def _icon_path(context: cairo.Context, path: tuple[tuple[str, tuple[float, ...]], ...]) -> None:
    """A path of an icon's grid (document/appearance.py), with its moves, lines and curves."""
    for operator, coordinates in path:
        if operator == "m":
            context.move_to(*coordinates)
        elif operator == "l":
            context.line_to(*coordinates)
        else:
            context.curve_to(*coordinates)
