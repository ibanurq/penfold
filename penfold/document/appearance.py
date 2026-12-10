"""Writing the annotations made in Penfold into a PDF, with their own drawing (/AP) and the standard's entries.

Every entry ISO 32000-1 (12.5) asks for is written, so that any viewer shows them as Penfold does and any editor can
change them.

New ones look as docs/specification.md describes ("Annotation types and how they are saved"); the comment is the speech
bubble of GNOME's icon collection, and the file attachment a square of its colour with that collection's paperclip.
Their style changes the opacity, the lines, the fill, the arrowheads and the text box's letters, background and border.
Texts are written in UTF-16, so that no character can break the file. An image is written with the drawing it keeps
(images.py), stretched to its rectangle, and so is a stamp of another program. A callout is a text box with its line
and arrowhead drawn round it (callouts.py); a cloud, a polygon with its bumps drawn round it instead of its line
(clouds.py), and so is a cloudy rectangle or circle, and a text box with a cloudy border. A highlighter's colour (a
rectangle's or a freehand drawing's of another program) multiplies the text under it, as a highlight's does.
"""

import io
import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field

import pikepdf

from penfold.document.annotations import (
    CALLOUT_HEAD,
    CALLOUT_INTENT,
    FEWEST_POLYGON_VERTICES,
    FEWEST_VERTICES,
    FILL_STRENGTH,
    HIGHLIGHTER_INTENTS,
    ICON_SIZE,
    ICONS,
    KEPT_DRAWINGS,
    KEPT_FLAGS,
    LINE_WIDTH,
    TEXT_BOX_BACKGROUND,
    TEXT_BOX_BORDER,
    WHITE,
    Annotation,
    Background,
    Kind,
    LineEnds,
    Style,
    Typeface,
    tint,
)
from penfold.document.callouts import drawn_line
from penfold.document.clouds import (
    CLOUD_INTENSITY,
    CLOUD_INTENT,
    SAME_POINT,
    Bump,
    cloud_bumps,
    cloud_reach,
    ellipse_bumps,
    rectangle_bumps,
)
from penfold.document.geometry import HALF_TURN, Rectangle
from penfold.document.images import DRAWING, STAMP_IMAGE
from penfold.document.page_frame import PageFrame
from penfold.document.pdf_values import numbers, pdf_date

# The line width of the comment's outline, in points (the others are in each annotation's style), and of the lines of
# text inside it.
COMMENT_LINE_WIDTH = 1.5
COMMENT_TEXT_LINE_WIDTH = 1.0
# In a text box's default appearance (/DA), the standard font with the measures of its own (Helvetica, Courier).
STANDARD_FONTS = {Typeface.SANS: "Helv", Typeface.MONO: "Cour"}
# The arrowhead: the length of its two strokes with a line of 1 point, how much more for each point wider, and their
# angle with the line.
ARROWHEAD_LENGTH = 10.0
ARROWHEAD_GROWTH = 2.5
ARROWHEAD_ANGLE = math.pi / 6
# Dashed lines: the length of each dash and of each gap, for each point of width.
DASH = 4.0
GAP = 3.0
# The zigzag of a squiggly underline: how tall it is, as a share of the height of the marked text, and at least, in
# points. Each of its strokes goes up or down as much as it goes along.
SQUIGGLE_SHARE = 1 / 6
SQUIGGLE_MINIMUM = 1.5
# A comment (any icon) is a square of this side, in points.
COMMENT_SIZE = ICON_SIZE
# The pop-up window of a comment, where other viewers show its text: its width and height, and its gap from the comment.
POPUP_SIZE = (180.0, 120.0)
POPUP_GAP = 10.0
# What PDF 2.0 says a stamp that is not an image is (/IT).
STAMP_INTENT = "Stamp"
# Annotation flags (/F, 12.5.3): "Print", it is printed; "NoRotate", it stays upright when the page is turned.
PRINT_FLAG = 4
NO_ROTATE_FLAG = 16
# A comment's pop-up window, as other programs write it: printed (if open), not zoomed, not turned.
NO_ZOOM_FLAG = 8
POPUP_FLAGS = PRINT_FLAG | NO_ZOOM_FLAG | NO_ROTATE_FLAG
# A circle drawn with four Bézier curves: how far the control points are from the ends.
KAPPA = 0.5522848
DECIMALS = 3
# The speech bubble of GNOME's icon collection (icon-development-kit, CC0), in its 16-point grid from the top.
BUBBLE_GRID = 16.0
BUBBLE: tuple[tuple[str, tuple[float, ...]], ...] = (
    ("m", (1, 4)),
    ("l", (1, 10)),
    ("c", (1, 11.1045694, 1.89543045, 12, 3, 12)),
    ("l", (3.6, 12)),
    ("c", (4.37319851, 12, 5, 12.6268015, 5, 13.4)),
    ("l", (5, 14.1715727)),
    ("c", (5, 14.5929308, 5.26614189, 14.9683294, 5.66374731, 15.1078014)),
    ("c", (6.06135273, 15.2472744, 6.50368404, 15.1203947, 6.76690435, 14.7913694)),
    ("l", (8.37530518, 12.7808685)),
    ("c", (8.77015018, 12.2873125, 9.36793995, 12, 10, 12)),
    ("l", (13, 12)),
    ("c", (14.1045694, 12, 15, 11.1045694, 15, 10)),
    ("l", (15, 4)),
    ("c", (15, 2.89543056, 14.1045694, 2, 13, 2)),
    ("l", (3, 2)),
    ("c", (1.89543045, 2, 1, 2.89543056, 1, 4)),
)
# Penfold's three lines of text inside the bubble, the last one shorter, as from (x, y) to (x, y) in the same grid.
BUBBLE_LINES: tuple[tuple[float, float, float, float], ...] = ((4.5, 5, 11.5, 5), (4.5, 7, 11.5, 7), (4.5, 9, 8.5, 9))
# A file attachment, in the same grid: a square with round corners, filled with its colour and outlined in black as the
# comment, with the paperclip of GNOME's icon collection ("attachment", icon-development-kit, CC0) inside: its line,
# two thirds its size, in black, with round ends and joins.
ATTACHMENT_SQUARE: tuple[tuple[str, tuple[float, ...]], ...] = (
    ("m", (3.5, 1)),
    ("l", (12.5, 1)),
    ("c", (13.8807, 1, 15, 2.1193, 15, 3.5)),
    ("l", (15, 12.5)),
    ("c", (15, 13.8807, 13.8807, 15, 12.5, 15)),
    ("l", (3.5, 15)),
    ("c", (2.1193, 15, 1, 13.8807, 1, 12.5)),
    ("l", (1, 3.5)),
    ("c", (1, 2.1193, 2.1193, 1, 3.5, 1)),
)
PAPERCLIP: tuple[tuple[str, tuple[float, ...]], ...] = (
    ("m", (3.512, 8.528)),
    ("l", (3.512, 11.168)),
    ("c", (3.512, 11.897, 4.103, 12.488, 4.832, 12.488)),
    ("l", (6.5386, 12.488)),
    ("c", (7.1363, 12.488, 7.7094, 12.2506, 8.132, 11.828)),
    ("l", (11.9421, 8.0179)),
    ("c", (12.6711, 7.2889, 12.6711, 6.107, 11.9421, 5.3779)),
    ("l", (10.6221, 4.0579)),
    ("c", (9.893, 3.3289, 8.7111, 3.3289, 7.9821, 4.0579)),
    ("l", (5.7611, 6.2789)),
    ("c", (5.248, 6.792, 5.248, 7.624, 5.7611, 8.1371)),
    ("l", (5.8829, 8.2589)),
    ("c", (6.396, 8.772, 7.228, 8.772, 7.7411, 8.2589)),
    ("l", (9.1131, 6.8869)),
)
# The width of the paperclip's line, in points: that of the collection's icon (2 in its grid), two thirds as big.
PAPERCLIP_LINE_WIDTH = 1.65
# The icon of the standard most like Penfold's, for viewers that do not use its drawing (12.5.6.15).
ATTACHMENT_ICON = "Paperclip"

Point = tuple[float, float]


def write_annotation(
    pdf: pikepdf.Pdf,
    annotation: Annotation,
    page: pikepdf.Page,
    frame: PageFrame,
    file_specification: pikepdf.Object | None = None,
) -> pikepdf.Dictionary:
    """Add an annotation made in Penfold to a page of the PDF, placed with the frame of the page as shown; return it.

    It keeps the flags that say what may be done with it (KEPT_FLAGS). A comment gets its pop-up window, where other
    viewers show its text: closed, or open if it is a reply, so that they show it unfolded in its conversation. What it
    answers (/IRT) is written by saving, which knows where that annotation is; so does the file specification of a
    file attachment (with its file), which saving gives.

    Raises:
        ValueError: it is not one Penfold writes, a text box has no drawing, or a file attachment no file.
    """
    if annotation.kind is Kind.FILE_ATTACHMENT and file_specification is None:
        message = "a file attachment needs its file"
        raise ValueError(message)
    if annotation.kind is Kind.TEXT_BOX:
        entries, appearance = _text_box(pdf, annotation, frame)
    elif annotation.kind is Kind.CALLOUT:
        entries, appearance = _callout(pdf, annotation, frame)
    elif annotation.kind in KEPT_DRAWINGS:
        entries, appearance = _kept_drawing(pdf, annotation, frame)
    else:
        entries, appearance = _drawn(pdf, annotation, frame)
    dictionary = pikepdf.Dictionary(_common_entries(annotation, page))
    for key, value in entries.items():
        dictionary[key] = value
    dictionary.F = int(dictionary.F) | (annotation.flags & KEPT_FLAGS)
    dictionary.AP = pikepdf.Dictionary(N=appearance)
    if annotation.kind is Kind.FILE_ATTACHMENT:
        dictionary.FS = file_specification
    annots = page.obj.get("/Annots")
    if not isinstance(annots, pikepdf.Array):
        page.obj.Annots = annots = pdf.make_indirect(pikepdf.Array())
    written = pdf.make_indirect(dictionary)
    annots.append(written)
    if annotation.kind is Kind.COMMENT:
        written.Popup = popup = pdf.make_indirect(_popup(written, page, frame, is_open=bool(annotation.in_reply_to)))
        annots.append(popup)
    return written


def _popup(comment: pikepdf.Dictionary, page: pikepdf.Page, frame: PageFrame, *, is_open: bool) -> pikepdf.Dictionary:
    """The pop-up window of a written comment: beside it, on its right or else on its left, within the page."""
    page_left, page_bottom, page_right, page_top = frame.crop_box
    left, _bottom, right, top = numbers(comment.Rect) or (0.0, 0.0, 0.0, 0.0)
    width, height = POPUP_SIZE
    x = right + POPUP_GAP if right + POPUP_GAP + width <= page_right else left - POPUP_GAP - width
    x = max(page_left, min(x, page_right - width))
    y = max(page_bottom + height, min(top, page_top))
    return pikepdf.Dictionary(
        Type=pikepdf.Name.Annot,
        Subtype=pikepdf.Name.Popup,
        P=page.obj,
        Parent=comment,
        Rect=pikepdf.Array(_rounded((x, y - height, x + width, y))),
        F=POPUP_FLAGS,
        Open=is_open,
    )


def _drawn(pdf: pikepdf.Pdf, annotation: Annotation, frame: PageFrame) -> tuple[dict[str, object], pikepdf.Object]:
    """The entries of an annotation drawn here, and its drawing in the page's units inside its /Rect."""
    writers = {
        Kind.HIGHLIGHT: _text_markup,
        Kind.UNDERLINE: _text_markup,
        Kind.SQUIGGLY: _text_markup,
        Kind.STRIKE_OUT: _text_markup,
        Kind.RECTANGLE: _rectangle_or_circle,
        Kind.CIRCLE: _rectangle_or_circle,
        Kind.POLYGON: _polygon,
        Kind.ARROW: _arrow,
        Kind.POLYLINE: _polyline,
        Kind.FREEHAND: _freehand,
        Kind.COMMENT: _comment,
        Kind.FILE_ATTACHMENT: _file_attachment,
    }
    writer = _highlighted_area if annotation.highlighter and annotation.kind is Kind.RECTANGLE else None
    writer = writer or writers.get(annotation.kind)
    if writer is None:
        message = f"annotations of type {annotation.subtype} are not written yet"
        raise ValueError(message)
    written = writer(annotation, frame)
    if annotation.highlighter:
        written.entries["/IT"] = pikepdf.Name(f"/{HIGHLIGHTER_INTENTS[annotation.subtype]}")
    opacity = annotation.style.opacity
    if annotation.kind not in ICONS and (opacity < 1 or annotation.multiplied):
        written.entries["/CA"] = opacity
        # The opacity goes in the drawing too: Poppler and Ghostscript only paint the drawing's (as Poppler writes).
        state = pikepdf.Dictionary(Type=pikepdf.Name.ExtGState, CA=opacity)
        state.ca = opacity
        if annotation.multiplied:
            state.BM = pikepdf.Name.Multiply
        written.resources = pikepdf.Dictionary(ExtGState=pikepdf.Dictionary(Look=state))
        written.drawing.insert(0, "/Look gs")
    stream = pikepdf.Stream(pdf, "\n".join(written.drawing).encode())
    stream.Type = pikepdf.Name.XObject
    stream.Subtype = pikepdf.Name.Form
    stream.BBox = written.entries["/Rect"]
    stream.Resources = written.resources
    return written.entries, pdf.make_indirect(stream)


def _text_box(pdf: pikepdf.Pdf, annotation: Annotation, frame: PageFrame) -> tuple[dict[str, object], pikepdf.Object]:
    """A text box (FreeText): its entries, and its drawing: its box's, or with its cloudy border round it.

    A cloudy border's bumps go round the box, outside it: in its inner margins (/RD), as a cloudy rectangle's.
    """
    entries, box = _box(pdf, annotation, frame)
    if not annotation.style.cloudy:
        return entries, box
    box_left, box_bottom, box_right, box_top = _pdf_box(annotation, frame)
    margin = _cloud_margin(TEXT_BOX_BORDER)
    entries["/Rect"] = pikepdf.Array(
        _rounded((box_left - margin, box_bottom - margin, box_right + margin, box_top + margin))
    )
    entries["/RD"] = pikepdf.Array([margin] * 4)
    entries["/BE"] = pikepdf.Dictionary(S=pikepdf.Name.C, I=CLOUD_INTENSITY)
    drawing = [*_box_cloud(annotation, (box_left, box_bottom, box_right, box_top)), _placed_box(annotation, frame)]
    return entries, _boxed_drawing(pdf, entries, drawing, box)


def _box(pdf: pikepdf.Pdf, annotation: Annotation, frame: PageFrame) -> tuple[dict[str, object], pikepdf.Object]:
    """A text box's entries, and the drawing of its box made with Pango, with the fonts it uses inside.

    The drawing is upright in its own box; its matrix turns it as the text reads on the page (12.5.5).
    """
    if not annotation.drawing:
        message = "a text box needs its drawing"
        raise ValueError(message)
    bounds = _bounds(_rectangle_points(annotation.rectangle, frame))
    (width, height), (cos, sin) = _upright_box(annotation, frame)
    with pikepdf.open(io.BytesIO(annotation.drawing)) as box:
        appearance = pdf.copy_foreign(box.make_indirect(box.pages[0].as_form_xobject()))
    appearance.BBox = pikepdf.Array(_rounded((0, 0, width, height)))
    appearance.Matrix = pikepdf.Array([cos, sin, -sin, cos, 0, 0])
    style = annotation.style
    entries: dict[str, object] = {
        "/Rect": bounds,
        "/BS": _border(style.line_width if style.border else 0),
        "/DA": pikepdf.String(f"0 g /{STANDARD_FONTS[style.typeface]} {style.font_size:g} Tf"),
        "/DS": pikepdf.String(f"font: {style.font_size:g}pt '{style.typeface.value}'; color: #000000"),
        "/Q": 0,
    }
    # Without a background, an /IC without a colour (transparent, as /C, 12.5.2): else its /C would read as one.
    behind = background_color(annotation.color or (0.0, 0.0, 0.0), style.background)
    entries["/IC"] = pikepdf.Array(_rounded(behind) if behind is not None else [])
    return entries, appearance


def _upright_box(annotation: Annotation, frame: PageFrame) -> tuple[tuple[float, float], tuple[int, int]]:
    """A text box's size upright, as its text reads, and the cosine and sine of its turn in the PDF."""
    left, top, right, bottom = annotation.rectangle
    across = annotation.text_turn % HALF_TURN != 0
    size = (bottom - top, right - left) if across else (right - left, bottom - top)
    angle = math.radians(annotation.text_turn + frame.rotation)
    return size, (round(math.cos(angle)), round(math.sin(angle)))


def _callout(pdf: pikepdf.Pdf, annotation: Annotation, frame: PageFrame) -> tuple[dict[str, object], pikepdf.Object]:
    """A callout (FreeText, /IT /FreeTextCallout): a text box's entries and its line's, and its drawing.

    The drawing, in the page's units inside its /Rect, has the line, a point wide and in its colour (with or without a
    border), and its open arrowhead at the tip, under the box, drawn as a text box's (12.5.6.6), and its cloudy border
    if it has one, round the box (its line ends at the box). The /Rect holds them all; the box is inside it by its
    inner margins (/RD). The line (/CL) goes from the tip to the knee and the joint.

    Raises:
        ValueError: it has no line of three points, or no drawing.
    """
    if len(annotation.callout) != 3:  # noqa: PLR2004 (tip, knee and joint)
        message = "a callout needs its tip, its knee and its joint"
        raise ValueError(message)
    entries, box = _box(pdf, annotation, frame)
    box_left, box_bottom, box_right, box_top = _pdf_box(annotation, frame)
    line = [frame.pdf_point(*point) for point in drawn_line(annotation)]
    ((tip, tail),) = arrowheads(line, LineEnds.END)
    wings = arrowhead_wings(tip, tail, LINE_WIDTH)
    xs, ys = [x for x, _y in (*line, *wings)], [y for _x, y in (*line, *wings)]
    margin = LINE_WIDTH
    bumps = _cloud_margin(TEXT_BOX_BORDER) if annotation.style.cloudy else 0.0
    left, bottom = min(box_left - bumps, min(xs) - margin), min(box_bottom - bumps, min(ys) - margin)
    right, top = max(box_right + bumps, max(xs) + margin), max(box_top + bumps, max(ys) + margin)
    rectangle = _rounded((left, bottom, right, top))
    entries["/Rect"] = pikepdf.Array(rectangle)
    entries["/RD"] = pikepdf.Array(
        _rounded((box_left - rectangle[0], box_bottom - rectangle[1], rectangle[2] - box_right, rectangle[3] - box_top))
    )
    entries["/IT"] = pikepdf.Name(f"/{CALLOUT_INTENT}")
    entries["/CL"] = pikepdf.Array([value for point in reversed(line) for value in _rounded(point)])
    entries["/LE"] = pikepdf.Name(f"/{CALLOUT_HEAD}")
    drawing = [
        f"{_color(annotation)} RG {LINE_WIDTH:g} w [] 0 d 1 J 1 j",
        f"{_path(line)} S",
        f"{_path([wings[0], tip, wings[1]])} S",
    ]
    if annotation.style.cloudy:
        entries["/BE"] = pikepdf.Dictionary(S=pikepdf.Name.C, I=CLOUD_INTENSITY)
        drawing.extend(_box_cloud(annotation, (box_left, box_bottom, box_right, box_top)))
    drawing.append(_placed_box(annotation, frame))
    return entries, _boxed_drawing(pdf, entries, drawing, box)


def _pdf_box(annotation: Annotation, frame: PageFrame) -> tuple[float, float, float, float]:
    """Where a text box's box is in the PDF, in the page's units: left, bottom, right and top."""
    corners = _rectangle_points(annotation.rectangle, frame)
    xs, ys = [x for x, _y in corners], [y for _x, y in corners]
    return min(xs), min(ys), max(xs), max(ys)


def _box_cloud(annotation: Annotation, box: tuple[float, float, float, float]) -> list[str]:
    """A text box's cloudy border: its bumps round its box (left, bottom, right, top), filled with its background.

    Its line is as wide as a text box's border; the box is drawn over it, without its background (it is inside).
    """
    behind = background_color(annotation.color or (0.0, 0.0, 0.0), annotation.style.background)
    path = f"{_bumps_path(rectangle_bumps(box, TEXT_BOX_BORDER))} h"
    line = f"{_color(annotation)} RG {TEXT_BOX_BORDER:g} w [] 0 d 1 j"
    if behind is None:
        return [line, f"{path} S"]
    return [line, f"{_numbers(behind)} rg", f"{path} B"]


def _placed_box(annotation: Annotation, frame: PageFrame) -> str:
    """Painting a text box's box (/Box) where it is, turned by its matrix: from its own box to where it shows."""
    box_left, box_bottom, _right, _top = _pdf_box(annotation, frame)
    (width, height), (cos, sin) = _upright_box(annotation, frame)
    turned = [(cos * x - sin * y, sin * x + cos * y) for x, y in ((0, 0), (width, 0), (0, height), (width, height))]
    shift = (box_left - min(x for x, _y in turned), box_bottom - min(y for _x, y in turned))
    return f"q 1 0 0 1 {_numbers(shift)} cm /Box Do Q"


def _boxed_drawing(
    pdf: pikepdf.Pdf, entries: dict[str, object], drawing: list[str], box: pikepdf.Object
) -> pikepdf.Object:
    """The drawing of a text box with what goes round its box (a callout's line, a cloud), all inside its /Rect."""
    stream = pikepdf.Stream(pdf, "\n".join(drawing).encode())
    stream.Type = pikepdf.Name.XObject
    stream.Subtype = pikepdf.Name.Form
    stream.BBox = entries["/Rect"]
    stream.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Box=box))
    return pdf.make_indirect(stream)


def _kept_drawing(
    pdf: pikepdf.Pdf, annotation: Annotation, frame: PageFrame
) -> tuple[dict[str, object], pikepdf.Object]:
    """An image or a stamp (Stamp): its entries, and its drawing, which viewers stretch from its box to its /Rect.

    The drawing kept is painted unturned, as it was in its page; its opacity goes in the drawing too, as with the
    others. A stamp keeps its name (/Name).
    """
    if not annotation.drawing:
        message = "an image or a stamp needs its drawing"
        raise ValueError(message)
    with pikepdf.open(io.BytesIO(annotation.drawing)) as kept:
        drawing = pdf.copy_foreign(kept.make_indirect(kept.pages[0].as_form_xobject(handle_transformations=False)))
    entries: dict[str, object] = {"/Rect": _bounds(_rectangle_points(annotation.rectangle, frame))}
    if annotation.kind is Kind.IMAGE:
        entries["/IT"] = pikepdf.Name(f"/{STAMP_IMAGE}")
    else:
        entries["/IT"] = pikepdf.Name(f"/{STAMP_INTENT}")
        entries["/Name"] = pikepdf.Name(f"/{annotation.stamp}")
    resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary({DRAWING: drawing}))
    content = f"q {DRAWING} Do Q"
    opacity = annotation.style.opacity
    if opacity < 1:
        entries["/CA"] = opacity
        state = pikepdf.Dictionary(Type=pikepdf.Name.ExtGState, CA=opacity)
        state.ca = opacity
        resources.ExtGState = pikepdf.Dictionary(Look=state)
        content = f"q /Look gs {DRAWING} Do Q"
        # As a group, the drawing is painted whole and then made faint once: without it, some viewers make it faint
        # again in each drawing nested inside.
        if "/Group" not in drawing:
            drawing.Group = pikepdf.Dictionary(S=pikepdf.Name.Transparency)
    stream = pikepdf.Stream(pdf, content.encode())
    stream.Type = pikepdf.Name.XObject
    stream.Subtype = pikepdf.Name.Form
    stream.BBox = drawing.BBox
    stream.Resources = resources
    return entries, pdf.make_indirect(stream)


@dataclass
class _Written:
    """The entries of one type of annotation, and its drawing, in the page's units inside its /Rect."""

    entries: dict[str, object]
    drawing: list[str]
    resources: pikepdf.Dictionary = field(default_factory=pikepdf.Dictionary)


def _common_entries(annotation: Annotation, page: pikepdf.Page) -> dict[str, object]:
    """What every annotation has: type, page, unique name, author, dates, flags, colour, text and subject."""
    created = pdf_date(annotation.created)
    entries: dict[str, object] = {
        "/Type": pikepdf.Name.Annot,
        "/Subtype": pikepdf.Name(f"/{annotation.subtype}"),
        "/P": page.obj,
        "/NM": pikepdf.String(annotation.name),
        "/T": utf16(annotation.author),
        "/CreationDate": created,
        "/M": pdf_date(annotation.modified) if annotation.modified else created,
        "/F": PRINT_FLAG,
    }
    if annotation.kind is not Kind.IMAGE and (annotation.color or annotation.kind is not Kind.STAMP):
        # An image has no colour, nor a stamp of another program that had none.
        entries["/C"] = pikepdf.Array(_rounded(annotation.color or (0.0, 0.0, 0.0)))
    if annotation.text:
        entries["/Contents"] = utf16(annotation.text)
    if annotation.subject:
        # The title other programs show over it; one read from a PDF keeps its own.
        entries["/Subj"] = utf16(annotation.subject)
    return entries


def _text_markup(annotation: Annotation, frame: PageFrame) -> _Written:
    """Highlight: the marked areas filled, multiplied over the text. The others: a line on each.

    Underline: on its bottom edge. Squiggly: a zigzag there, with round corners, so that they do not stick out of the
    area. Strikethrough: across its middle.
    """
    quads = [_corners(quad, frame) for quad in annotation.quads]
    color = _color(annotation)
    width = annotation.style.line_width
    if annotation.kind is Kind.HIGHLIGHT:
        drawing = [f"{color} rg"]
        drawing += [f"{_path([corners[0], corners[1], corners[3], corners[2]])} h f" for corners in quads]
    else:
        drawing = [f"{color} RG {width:g} w"]
        if annotation.kind is Kind.SQUIGGLY:
            drawing.append("1 j")
        for upper_left, upper_right, lower_left, lower_right in quads:
            if annotation.kind is Kind.SQUIGGLY:
                drawing.append(f"{_path(squiggle(lower_left, lower_right, upper_left, width))} S")
                continue
            if annotation.kind is Kind.UNDERLINE:
                # On the bottom edge, lifted by half the line, so that it is all inside the area.
                lift = _towards(lower_left, upper_left, width / 2)
                start, end = _moved(lower_left, lift), _moved(lower_right, lift)
            else:
                start, end = _middle(upper_left, lower_left), _middle(upper_right, lower_right)
            drawing.append(f"{_path([start, end])} S")
    points = [point for quad in quads for point in quad]
    entries: dict[str, object] = {
        "/Rect": _bounds(points),
        "/QuadPoints": pikepdf.Array([coordinate for point in points for coordinate in _rounded(point)]),
    }
    return _Written(entries, drawing)


def _rectangle_or_circle(annotation: Annotation, frame: PageFrame) -> _Written:
    """A line inside the rectangle, or the ellipse it holds; inside, a soft tint of the colour (/IC) or nothing.

    A cloudy one's bumps go round its rectangle, or the ellipse it holds, outside it: in its inner margins (/RD).
    """
    bounds = _bounds(_rectangle_points(annotation.rectangle, frame))
    left, bottom, right, top = (float(bounds[index]) for index in range(4))
    if annotation.style.cloudy:
        width = annotation.style.line_width
        corners = [(left, bottom), (right, bottom), (right, top), (left, top)]
        shape_bumps = rectangle_bumps if annotation.kind is Kind.RECTANGLE else ellipse_bumps
        written = _cloudy_outline(annotation, corners, shape_bumps((left, bottom, right, top), width))
        margin = _cloud_margin(width)
        written.entries["/RD"] = pikepdf.Array([margin] * 4)
        return written
    style = annotation.style
    inset = style.line_width / 2
    left, bottom, right, top = left + inset, bottom + inset, right - inset, top - inset
    entries: dict[str, object] = {"/Rect": bounds, "/BS": _border(style.line_width, dashed=style.dashed)}
    drawing = [_line_style(annotation)]
    if annotation.kind is Kind.RECTANGLE:
        drawing.append(f"{_numbers([left, bottom, right - left, top - bottom])} re")
    else:
        drawing.append(_ellipse(left, bottom, right, top))
    return _filled(annotation, _Written(entries, drawing))


def _highlighted_area(annotation: Annotation, frame: PageFrame) -> _Written:
    """A highlighter's rectangle: filled with its colour, also its /IC, without a line (/BS of no width)."""
    bounds = _bounds(_rectangle_points(annotation.rectangle, frame))
    left, bottom, right, top = (float(bounds[index]) for index in range(4))
    entries: dict[str, object] = {
        "/Rect": bounds,
        "/BS": _border(0),
        "/IC": pikepdf.Array(_rounded(annotation.color or (0.0, 0.0, 0.0))),
    }
    return _Written(
        entries, [f"{_color(annotation)} rg", f"{_numbers([left, bottom, right - left, top - bottom])} re f"]
    )


def _polygon(annotation: Annotation, frame: PageFrame) -> _Written:
    """Straight lines from vertex to vertex (/Vertices), the last back to the first, with round corners.

    The corners are round as a polyline's are; inside, a soft tint of the colour (/IC) or nothing. With a cloudy line,
    it is a cloud.
    """
    if len(annotation.vertices) < FEWEST_POLYGON_VERTICES:
        message = "a polygon needs three vertices or more"
        raise ValueError(message)
    if annotation.style.cloudy:
        return _cloud(annotation, frame)
    vertices = [frame.pdf_point(*vertex) for vertex in annotation.vertices]
    style = annotation.style
    margin = style.line_width
    xs, ys = [x for x, _y in vertices], [y for _x, y in vertices]
    entries: dict[str, object] = {
        "/Rect": pikepdf.Array(_rounded((min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin))),
        "/Vertices": pikepdf.Array([value for vertex in vertices for value in _rounded(vertex)]),
        "/BS": _border(style.line_width, dashed=style.dashed),
    }
    return _filled(annotation, _Written(entries, [_line_style(annotation), "1 j", f"{_path(vertices)} h"]))


def _cloud(annotation: Annotation, frame: PageFrame) -> _Written:
    """A polygon (/Vertices) with a cloudy border (/IT /PolygonCloud): its bumps round its vertices."""
    vertices = [frame.pdf_point(*vertex) for vertex in annotation.vertices]
    written = _cloudy_outline(annotation, vertices, cloud_bumps(tuple(vertices), annotation.style.line_width))
    written.entries["/Vertices"] = pikepdf.Array([value for vertex in vertices for value in _rounded(vertex)])
    written.entries["/IT"] = pikepdf.Name(f"/{CLOUD_INTENT}")
    return written


def _cloudy_outline(annotation: Annotation, outline: Sequence[Point], bumps: Sequence[Bump]) -> _Written:
    """A cloudy border (/BE): its bumps round an outline (points in the page's units, or round them), round-cornered.

    Its line is solid; inside, a soft tint of the colour (/IC) or nothing. Its /Rect holds its bumps.
    """
    width = annotation.style.line_width
    margin = _cloud_margin(width)
    xs, ys = [x for x, _y in outline], [y for _x, y in outline]
    entries: dict[str, object] = {
        "/Rect": pikepdf.Array(_rounded((min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin))),
        "/BS": _border(width),
        "/BE": pikepdf.Dictionary(S=pikepdf.Name.C, I=CLOUD_INTENSITY),
    }
    line = f"{_color(annotation)} RG {width:g} w [] 0 d"
    return _filled(annotation, _Written(entries, [line, "1 j", f"{_bumps_path(bumps)} h"]))


def _cloud_margin(line_width: float) -> float:
    """How far round its outline a cloud's /Rect goes: its bumps, its line and half a line more, rounded."""
    return round(cloud_reach(line_width) + line_width / 2, DECIMALS)


def _bumps_path(bumps: Sequence[Bump]) -> str:
    """The path of a cloud's bumps, one after the other: each arc as Bézier curves of at most a quarter turn."""
    if not bumps:
        return ""
    end = bumps[0].point(bumps[0].start)
    operations = [f"{_numbers(end)} m"]
    for bump in bumps:
        start = bump.point(bump.start)
        if math.dist(start, end) > SAME_POINT:
            operations.append(f"{_numbers(start)} l")  # Where a bump was left out, the one before ends apart.
        end = bump.point(bump.end)
        pieces = max(1, math.ceil(abs(bump.sweep) / (math.pi / 2)))
        step = bump.sweep / pieces
        reach = 4 / 3 * math.tan(step / 4) * bump.radius  # How far the control points are from the ends.
        for piece in range(pieces):
            first, second = bump.start + step * piece, bump.start + step * (piece + 1)
            (x0, y0), (x3, y3) = bump.point(first), bump.point(second)
            control_1 = (x0 - reach * math.sin(first), y0 + reach * math.cos(first))
            control_2 = (x3 + reach * math.sin(second), y3 - reach * math.cos(second))
            operations.append(f"{_numbers((*control_1, *control_2, x3, y3))} c")
    return " ".join(operations)


def _filled(annotation: Annotation, written: _Written) -> _Written:
    """A closed shape stroked, after it is filled with a soft tint of its colour (/IC) if it is filled."""
    if annotation.style.filled:
        fill = tint(annotation.color or (0.0, 0.0, 0.0), FILL_STRENGTH)
        written.entries["/IC"] = pikepdf.Array(_rounded(fill))
        written.drawing.insert(0, f"{_numbers(fill)} rg")
    written.drawing.append("B" if annotation.style.filled else "S")
    return written


def _arrow(annotation: Annotation, frame: PageFrame) -> _Written:
    """A line from its start to its end, with open arrowheads at its end, at both ends or none (/LE)."""
    if annotation.line is None:
        message = "an arrow needs its line"
        raise ValueError(message)
    start = frame.pdf_point(*annotation.line[:2])
    end = frame.pdf_point(*annotation.line[2:])
    written = _open_line(annotation, [start, end])
    written.entries["/L"] = pikepdf.Array(_rounded((*start, *end)))
    return written


def _polyline(annotation: Annotation, frame: PageFrame) -> _Written:
    """Straight lines from vertex to vertex (/Vertices), with round corners and arrowheads as an arrow's (/LE)."""
    if len(annotation.vertices) < FEWEST_VERTICES:
        message = "a polyline needs two vertices or more"
        raise ValueError(message)
    vertices = [frame.pdf_point(*vertex) for vertex in annotation.vertices]
    written = _open_line(annotation, vertices, round_corners=True)
    written.entries["/Vertices"] = pikepdf.Array([value for vertex in vertices for value in _rounded(vertex)])
    return written


def _open_line(annotation: Annotation, points: list[Point], *, round_corners: bool = False) -> _Written:
    """A line through points, in the PDF's units, then its open arrowheads, solid and round (/LE).

    Its corners are round if asked (a polyline's: sharp ones would stick out past its line, and out of its /Rect).
    """
    style = annotation.style
    drawing = [_line_style(annotation), *(["1 j"] if round_corners else []), f"{_path(points)} S"]
    drawing.append("[] 0 d 1 J 1 j")  # Solid, round arrowheads.
    reached = list(points)
    for tip, tail in arrowheads(points, style.line_ends):
        wings = arrowhead_wings(tip, tail, style.line_width)
        drawing.append(f"{_path([wings[0], tip, wings[1]])} S")
        reached += wings
    margin = style.line_width
    xs, ys = [x for x, _y in reached], [y for _x, y in reached]
    ends = {LineEnds.END: ("/None", "/OpenArrow"), LineEnds.BOTH: ("/OpenArrow",) * 2, LineEnds.NONE: ("/None",) * 2}
    entries: dict[str, object] = {
        "/Rect": pikepdf.Array(_rounded((min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin))),
        "/LE": pikepdf.Array([pikepdf.Name(name) for name in ends[style.line_ends]]),
        "/BS": _border(style.line_width, dashed=style.dashed),
    }
    return _Written(entries, drawing)


def _freehand(annotation: Annotation, frame: PageFrame) -> _Written:
    """Each stroke as a smooth curve through its points, with round ends and corners (a lone point, a dot).

    A highlighter's strokes are one line, so that where they cross its colour is not multiplied twice.
    """
    if not annotation.strokes:
        message = "a freehand drawing needs its strokes"
        raise ValueError(message)
    strokes = [[frame.pdf_point(*point) for point in stroke] for stroke in annotation.strokes]
    drawing = [_line_style(annotation), "1 J 1 j"]
    reached = []
    for stroke in strokes:
        curves = stroke_curves(stroke)
        drawing.append(f"{_numbers(stroke[0])} m")
        drawing += [f"{_numbers(coordinate for point in curve for coordinate in point)} c" for curve in curves]
        if not curves:
            drawing.append(f"{_numbers(stroke[0])} l")
        if not annotation.highlighter:
            drawing.append("S")
        reached += [stroke[0], *(point for curve in curves for point in curve)]
    if annotation.highlighter:
        drawing.append("S")
    margin = annotation.style.line_width
    xs, ys = [x for x, _y in reached], [y for _x, y in reached]
    entries: dict[str, object] = {
        "/Rect": pikepdf.Array(_rounded((min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin))),
        "/InkList": pikepdf.Array(
            [pikepdf.Array([value for point in stroke for value in _rounded(point)]) for stroke in strokes]
        ),
        "/BS": _border(annotation.style.line_width, dashed=annotation.style.dashed),
    }
    return _Written(entries, drawing)


def stroke_curves(points: list[Point]) -> list[tuple[Point, Point, Point]]:
    """The Bézier curves of a smooth line through points, from the first: two control points and the end of each.

    Each curve leaves a point in the direction from the point before it to the point after it (a Catmull-Rom spline),
    so that the line has no corners at the points. A curve stays inside its control points, and so does the line.
    """
    curves = []
    for index in range(len(points) - 1):
        before, start, end = points[max(index - 1, 0)], points[index], points[index + 1]
        after = points[min(index + 2, len(points) - 1)]
        first = (start[0] + (end[0] - before[0]) / 6, start[1] + (end[1] - before[1]) / 6)
        second = (end[0] - (after[0] - start[0]) / 6, end[1] - (after[1] - start[1]) / 6)
        curves.append((first, second, end))
    return curves


def arrowheads(points: Sequence[Point], line_ends: LineEnds) -> list[tuple[Point, Point]]:
    """The arrowheads of a line through points (an arrow, a polyline): the tip of each, and the point it points from.

    That is the nearest other point of the line, so that each arrowhead follows the stretch of line it ends.
    """
    if line_ends is LineEnds.NONE or len(points) < FEWEST_VERTICES:
        return []
    heads = [(points[-1], _nearest_other(points[-1], points[-2::-1]))]
    if line_ends is LineEnds.BOTH:
        heads.append((points[0], _nearest_other(points[0], points[1:])))
    return heads


def _nearest_other(tip: Point, others: Sequence[Point]) -> Point:
    """The first of some points that is not the tip (a vertex put twice makes no stretch to point from)."""
    return next((point for point in others if point != tip), others[0])


def arrowhead_wings(tip: Point, tail: Point, line_width: float) -> tuple[Point, Point]:
    """The ends of the two strokes of an open arrowhead, longer for wider lines."""
    length = ARROWHEAD_LENGTH + ARROWHEAD_GROWTH * (line_width - 1)
    angle = math.atan2(tip[1] - tail[1], tip[0] - tail[0])
    first, second = (
        (tip[0] - length * math.cos(angle + turn), tip[1] - length * math.sin(angle + turn))
        for turn in (-ARROWHEAD_ANGLE, ARROWHEAD_ANGLE)
    )
    return first, second


def squiggle(lower_left: Point, lower_right: Point, upper_left: Point, line_width: float) -> list[Point]:
    """The corners of a squiggly underline's zigzag along the bottom edge of a marked area, inside it.

    It starts and ends low, lifted by half the line as an underline is, with an even number of strokes, as many as fit.
    The area is given by three of its corners, as the text reads, so that it serves on turned pages too.
    """
    up = _towards(lower_left, upper_left, 1.0)
    tall = max(SQUIGGLE_MINIMUM, math.dist(lower_left, upper_left) * SQUIGGLE_SHARE)
    strokes = max(2, 2 * round(math.dist(lower_left, lower_right) / (2 * tall)))
    points = []
    for index in range(strokes + 1):
        along = index / strokes
        lift = line_width / 2 + (tall if index % 2 else 0.0)
        points.append(
            (
                lower_left[0] + (lower_right[0] - lower_left[0]) * along + up[0] * lift,
                lower_left[1] + (lower_right[1] - lower_left[1]) * along + up[1] * lift,
            )
        )
    return points


def background_color(color: tuple[float, float, float], background: Background) -> tuple[float, float, float] | None:
    """The colour behind a text box's letters: a faint tint of its colour, white, or none."""
    if background is Background.NONE:
        return None
    return WHITE if background is Background.WHITE else tint(color, TEXT_BOX_BACKGROUND)


def dashes(style: Style) -> list[float]:
    """The dash pattern of a line: a dash and a gap, as long as the line is wide; none for a solid line."""
    return [DASH * style.line_width, GAP * style.line_width] if style.dashed else []


def _line_style(annotation: Annotation) -> str:
    """The colour, width and dashes of an annotation's line."""
    style = annotation.style
    return f"{_color(annotation)} RG {style.line_width:g} w [{_numbers(dashes(style))}] 0 d"


def _comment(annotation: Annotation, frame: PageFrame) -> _Written:
    """The speech bubble filled with the colour and outlined in black, with three lines of text inside.

    It stays upright however the page is turned. Viewers keep comments upright (NoRotate): Poppler and others do
    even without the flag, which is set anyway.
    """
    placed, rectangle = _icon_place(annotation, frame)
    lines = [f"{placed(line[:2])} m {placed(line[2:])} l" for line in BUBBLE_LINES]
    entries: dict[str, object] = {
        "/Rect": rectangle,
        "/F": PRINT_FLAG | NO_ROTATE_FLAG,
        "/Name": pikepdf.Name.Comment,
        "/Open": False,
    }
    return _Written(
        entries,
        [
            f"{_color(annotation)} rg 0 G {COMMENT_LINE_WIDTH:g} w 1 J 1 j",
            *_icon_path(placed, BUBBLE),
            "h B",
            f"{COMMENT_TEXT_LINE_WIDTH:g} w",
            *lines,
            "S",
        ],
    )


def _file_attachment(annotation: Annotation, frame: PageFrame) -> _Written:
    """The square filled with the colour and outlined in black, with the paperclip inside, as big as a comment.

    It stays upright however the page is turned, as a comment does (NoRotate). Its name is the standard's paperclip.
    """
    placed, rectangle = _icon_place(annotation, frame)
    entries: dict[str, object] = {
        "/Rect": rectangle,
        "/F": PRINT_FLAG | NO_ROTATE_FLAG,
        "/Name": pikepdf.Name(f"/{ATTACHMENT_ICON}"),
    }
    return _Written(
        entries,
        [
            f"{_color(annotation)} rg 0 G {COMMENT_LINE_WIDTH:g} w 1 J 1 j",
            *_icon_path(placed, ATTACHMENT_SQUARE),
            "h B",
            f"{PAPERCLIP_LINE_WIDTH:g} w",
            *_icon_path(placed, PAPERCLIP),
            "S",
        ],
    )


def _icon_place(annotation: Annotation, frame: PageFrame) -> tuple[Callable[[Sequence[float]], str], pikepdf.Array]:
    """Where an icon (a comment, a file attachment) goes: how points of its grid go on the page, and its /Rect.

    The points are from the grid's top left corner; on the page, from the bottom, around the icon's centre.
    """
    left, top, right, bottom = annotation.rectangle
    centre_x, centre_y = frame.pdf_point((left + right) / 2, (top + bottom) / 2)
    scale = COMMENT_SIZE / BUBBLE_GRID

    def placed(coordinates: Sequence[float]) -> str:
        points = [
            (centre_x + (x - BUBBLE_GRID / 2) * scale, centre_y + (BUBBLE_GRID / 2 - y) * scale)
            for x, y in zip(coordinates[::2], coordinates[1::2], strict=True)
        ]
        return _numbers(coordinate for point in points for coordinate in point)

    half = COMMENT_SIZE / 2
    rectangle = pikepdf.Array(_rounded((centre_x - half, centre_y - half, centre_x + half, centre_y + half)))
    return placed, rectangle


def _icon_path(placed: Callable[[Sequence[float]], str], path: tuple[tuple[str, tuple[float, ...]], ...]) -> list[str]:
    """A path of an icon's grid (BUBBLE, ATTACHMENT_SQUARE, PAPERCLIP) as drawing operations on the page."""
    return [f"{placed(coordinates)} {operator}" for operator, coordinates in path]


def utf16(text: str) -> pikepdf.String:
    """A text string in UTF-16 with its byte order mark (7.9.2.2), whatever characters it has."""
    return pikepdf.String(b"\xfe\xff" + text.encode("utf-16-be"))


def _border(width: float, *, dashed: bool = False) -> pikepdf.Dictionary:
    """A border of some width, solid or dashed (12.5.4)."""
    border = pikepdf.Dictionary(Type=pikepdf.Name.Border, W=width, S=pikepdf.Name.D if dashed else pikepdf.Name.S)
    if dashed:
        border.D = pikepdf.Array([DASH * width, GAP * width])
    return border


def _corners(quad: Rectangle, frame: PageFrame) -> tuple[Point, Point, Point, Point]:
    """The corners of a marked area in the PDF, in the order viewers expect.

    Upper left, upper right, lower left, lower right, as the text reads on the page as shown.
    """
    left, top, right, bottom = quad
    return (
        frame.pdf_point(left, top),
        frame.pdf_point(right, top),
        frame.pdf_point(left, bottom),
        frame.pdf_point(right, bottom),
    )


def _rectangle_points(rectangle: Rectangle, frame: PageFrame) -> list[Point]:
    left, top, right, bottom = rectangle
    return [frame.pdf_point(left, top), frame.pdf_point(right, bottom)]


def _bounds(points: Iterable[Point]) -> pikepdf.Array:
    listed = list(points)
    xs, ys = [x for x, _y in listed], [y for _x, y in listed]
    return pikepdf.Array(_rounded((min(xs), min(ys), max(xs), max(ys))))


def _ellipse(left: float, bottom: float, right: float, top: float) -> str:
    """An ellipse in a rectangle, with four Bézier curves from its top."""
    x, y = (left + right) / 2, (bottom + top) / 2
    rx, ry = (right - left) / 2, (top - bottom) / 2
    kx, ky = rx * KAPPA, ry * KAPPA
    curves = [
        (x + kx, y + ry, x + rx, y + ky, x + rx, y),
        (x + rx, y - ky, x + kx, y - ry, x, y - ry),
        (x - kx, y - ry, x - rx, y - ky, x - rx, y),
        (x - rx, y + ky, x - kx, y + ry, x, y + ry),
    ]
    return "\n".join([f"{_numbers([x, y + ry])} m", *(f"{_numbers(curve)} c" for curve in curves)])


def _path(points: list[Point]) -> str:
    """Points joined by straight lines: "x y m x y l …"."""
    first, *others = points
    return " ".join([f"{_numbers(first)} m", *(f"{_numbers(point)} l" for point in others)])


def _towards(start: Point, end: Point, distance: float) -> Point:
    """A move of some distance from one point towards another."""
    length = math.hypot(end[0] - start[0], end[1] - start[1]) or 1.0
    return (end[0] - start[0]) / length * distance, (end[1] - start[1]) / length * distance


def _moved(point: Point, move: Point) -> Point:
    return point[0] + move[0], point[1] + move[1]


def _middle(first: Point, second: Point) -> Point:
    return (first[0] + second[0]) / 2, (first[1] + second[1]) / 2


def _color(annotation: Annotation) -> str:
    return _numbers(annotation.color or (0.0, 0.0, 0.0))


def _rounded(values: Iterable[float]) -> list[float]:
    return [round(value, DECIMALS) for value in values]


def _numbers(values: Iterable[float]) -> str:
    return " ".join(f"{value:g}" for value in _rounded(values))
