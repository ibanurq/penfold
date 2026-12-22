"""The drawing of a text box: a faint background and a border in its colour, and black Liberation Sans.

Text boxes of other programs in Courier New, as a typewriter's, are drawn in Liberation Mono, which has its measures.

New ones have both and 11-point letters; its Format panel can make the background white or take it away, take away the
border or make it cloudy, and change the size of the letters. A cloudy border is drawn round the box, outside it, as a
cloudy rectangle's (rendering/annotation_painter.py, document/appearance.py), filled with the background: the box
itself then has only its text.

The same drawing is shown on the screen and saved in the PDF: Pango lays out the text in both, with the same font and
the same measures, so the lines break in the same places, and with the fonts Penfold draws its own text with
(system/fonts.py). Characters Liberation Sans lacks are drawn with other fonts of the system (fallback); in the PDF,
every font used goes inside it, only with the characters used.
"""

import io
from dataclasses import replace

import cairo
from gi.repository import Pango, PangoCairo

from penfold.document.annotations import (
    TEXT_BOX_BORDER,
    TEXT_BOX_FONT_SIZE,
    TEXT_BOX_PADDING,
    Annotation,
    Style,
    Typeface,
)
from penfold.document.appearance import background_color
from penfold.document.callouts import rejoined
from penfold.document.geometry import Size, turn_point, turned_size
from penfold.document.reshaping import Handle, Point
from penfold.rendering.layout import ShownPage
from penfold.system.fonts import font_map

FONT_SIZE = TEXT_BOX_FONT_SIZE
# Measures in points: inner space and border.
PADDING = TEXT_BOX_PADDING
BORDER = TEXT_BOX_BORDER
BLACK = (0.0, 0.0, 0.0)
# The width a text box gets with a click instead of a drag, and the narrowest one, in points.
DEFAULT_WIDTH = 200.0
# The width of a new callout's box: narrower, as it says less, next to what it points at.
CALLOUT_WIDTH = 0.65 * DEFAULT_WIDTH
NARROWEST = 2 * (PADDING + BORDER) + FONT_SIZE

Color = tuple[float, float, float]


def text_height(text: str, width: float, font_size: float = FONT_SIZE, typeface: Typeface = Typeface.SANS) -> float:
    """The height of a text box of this width with this text, in points: it grows with the text."""
    context = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
    layout = _layout(context, text, width, font_size, typeface)
    _ink, logical = layout.get_extents()
    return 2 * (PADDING + BORDER) + logical.height / Pango.SCALE


def paint_text_box(
    context: cairo.Context, text: str, size: tuple[float, float], color: Color, style: Style | None = None
) -> None:
    """Paint a text box from the context's origin, measured in points: background, border and text.

    The border keeps its place without a border, so that taking it away does not move the text; a cloudy border, and the
    background inside it, are painted round the box apart.
    """
    style = style or Style()
    width, height = size
    context.save()
    behind = None if style.cloudy else background_color(color, style.background)
    if behind is not None:
        context.set_source_rgb(*behind)
        context.rectangle(0, 0, width, height)
        context.fill()
    if style.border and not style.cloudy:
        context.set_source_rgb(*color)
        context.set_line_width(BORDER)
        context.rectangle(BORDER / 2, BORDER / 2, width - BORDER, height - BORDER)
        context.stroke()
    context.set_source_rgb(*BLACK)
    context.move_to(BORDER + PADDING, BORDER + PADDING)
    PangoCairo.show_layout(context, _layout(context, text, width, style.font_size, style.typeface))
    context.restore()


def text_box_pdf(text: str, size: tuple[float, float], color: Color, style: Style | None = None) -> bytes:
    """A one-page PDF of the size of a text box with its drawing, the fonts it uses inside: its saved appearance."""
    output = io.BytesIO()
    surface = cairo.PDFSurface(output, *size)
    paint_text_box(cairo.Context(surface), text, size, color, style)
    surface.finish()
    return output.getvalue()


def redrawn(annotation: Annotation) -> Annotation:
    """A text box with its saved drawing made again, after its text, colour or format changed.

    It is drawn upright in its own box: across the page if its text reads turned a quarter (text_turn).
    """
    left, top, right, bottom = annotation.rectangle
    width, height = right - left, bottom - top
    size = (height, width) if annotation.text_turn % 180 else (width, height)
    return replace(annotation, drawing=text_box_pdf(annotation.text, size, annotation.color or BLACK, annotation.style))


def written_frame(annotation: Annotation, source_size: Size) -> tuple[tuple[float, float], float]:
    """Where a text box's text starts and how wide it is, on its page turned as when it was written (text_turn).

    On that page the box is upright: its top left corner, in points, and its width.
    """
    left, top, right, _bottom = ShownPage(annotation.page, source_size, annotation.text_turn).from_source(
        annotation.rectangle
    )
    return (left, top), right - left


def with_text(annotation: Annotation, text: str, source_size: Size) -> Annotation:
    """A text box with another text: as wide, from the same corner, as tall as the text needs (draw it with redrawn).

    It grows or shrinks downwards as its text reads, whatever the turn of the page now.
    """
    corner, width = written_frame(annotation, source_size)
    return _framed(replace(annotation, text=text), corner, width, source_size)


def side_handles(annotation: Annotation, source_size: Size) -> dict[Handle, Point]:
    """Where the handles of a text box are: in the middle of the sides where its lines start and end."""
    (left, top), width = written_frame(annotation, source_size)
    height = written_height(annotation)
    written = ShownPage(annotation.page, source_size, annotation.text_turn)
    middle = top + height / 2
    return {Handle.LEFT: written.to_source(left, middle), Handle.RIGHT: written.to_source(left + width, middle)}


def with_side(annotation: Annotation, side: Handle, point: Point, source_size: Size) -> Annotation:
    """A text box with a side taken to a point of its page: only its width changes, and its height follows.

    The other side stays where it was; the box is never narrower than NARROWEST nor wider than its page (draw it with
    redrawn).

    Raises:
        ValueError: the handle is not a side.
    """
    if side not in {Handle.LEFT, Handle.RIGHT}:
        message = f"{side} is not a side of a text box"
        raise ValueError(message)
    (left, top), width = written_frame(annotation, source_size)
    right = left + width
    page_width, _page_height = turned_size(source_size, annotation.text_turn)
    x, _y = turn_point(*point, source_size, annotation.text_turn)
    narrowest = min(NARROWEST, page_width)
    if side is Handle.LEFT:
        left = min(max(x, 0.0), max(right - narrowest, 0.0))
    else:
        right = max(min(x, page_width), min(left + narrowest, page_width))
    return _framed(annotation, (left, top), right - left, source_size)


def written_height(annotation: Annotation) -> float:
    """The height of a text box as its text reads: across the page if the text reads turned a quarter."""
    left, top, right, bottom = annotation.rectangle
    return right - left if annotation.text_turn % 180 else bottom - top


def _framed(annotation: Annotation, corner: Point, width: float, source_size: Size) -> Annotation:
    """A text box from a corner and as wide as given, as its text reads, as tall as its text needs.

    A callout's line then joins it where it should (document/callouts.py).
    """
    left, top = corner
    height = text_height(annotation.text, width, annotation.style.font_size, annotation.style.typeface)
    written = ShownPage(annotation.page, source_size, annotation.text_turn)
    corners = [written.to_source(left, top), written.to_source(left + width, top + height)]
    rectangle = (
        min(x for x, _y in corners),
        min(y for _x, y in corners),
        max(x for x, _y in corners),
        max(y for _x, y in corners),
    )
    return rejoined(replace(annotation, rectangle=rectangle))


def _layout(context: cairo.Context, text: str, width: float, font_size: float, typeface: Typeface) -> Pango.Layout:
    """The text laid out for a box of this width, split into lines by words (or within a word too long)."""
    options = cairo.FontOptions()
    # Measures that do not depend on the screen, so that the lines break as in the PDF at any zoom.
    options.set_hint_metrics(cairo.HINT_METRICS_OFF)
    options.set_hint_style(cairo.HINT_STYLE_NONE)
    layout = Pango.Layout.new(font_map().create_context())
    PangoCairo.update_context(context, layout.get_context())
    PangoCairo.context_set_font_options(layout.get_context(), options)
    # Glyphs placed to the fraction of a point, not rounded to whole units (points, in the PDF).
    layout.get_context().set_round_glyph_positions(False)
    layout.context_changed()
    font = Pango.FontDescription.from_string(typeface.value)
    font.set_absolute_size(font_size * Pango.SCALE)
    layout.set_font_description(font)
    layout.set_width(round(max(1.0, width - 2 * (PADDING + BORDER)) * Pango.SCALE))
    layout.set_wrap(Pango.WrapMode.WORD_CHAR)
    layout.set_text(text, -1)
    return layout
