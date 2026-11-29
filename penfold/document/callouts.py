"""Callouts: text boxes with a callout line that points at something of the page (/IT /FreeTextCallout, 12.5.6.6).

The line goes from its tip, which has an open arrowhead, as an arrow's, to its knee, and from there to where it joins
the box: the middle of the side of the box that faces the knee. When the box changes (its text, its width, its letters),
the tip and the knee stay, and only the joint moves (rejoined); the knee never goes into the box. The tip and the knee
are moved with their handles (with_tip, with_knee), within the page. A new one is drawn from its tip to where its line
joins its box (placed_box), and Penfold puts its knee (born_line). The box itself is a text box's
(rendering/text_box.py).

Points and rectangles are those of the annotations: in points of the page as shown, from its top left corner.
"""

from dataclasses import replace

from penfold.document.annotations import Annotation, Kind, Point
from penfold.document.geometry import Rectangle, Size, bounds

# How far a new callout's knee is from its box, straight out from the side its line joins, in points.
KNEE_LENGTH = 12.0


def joint(box: Rectangle, knee: Point) -> Point:
    """Where a callout's line joins its box: the middle of the side that faces its knee (_facing)."""
    left, top, right, bottom = box
    middle_x, middle_y = (left + right) / 2, (top + bottom) / 2
    return ((left, middle_y), (right, middle_y), (middle_x, top), (middle_x, bottom))[_facing(box, knee)]


def _facing(box: Rectangle, point: Point) -> int:
    """The side of a box that faces a point: left, right, top or bottom (0 to 3).

    The left or right side when the point is to that side of the box; the top or bottom one when it is just above or
    below it; the nearest side when it is inside (which the box's handles do not let happen for a knee).
    """
    left, top, right, bottom = box
    x, y = point
    if x < left:
        return 0
    if x > right:
        return 1
    if y < top:
        return 2
    if y > bottom:
        return 3
    return min((x - left, 0), (right - x, 1), (y - top, 2), (bottom - y, 3))[1]


def rejoined(annotation: Annotation) -> Annotation:
    """A callout whose line joins its box where it should now, after the box changed; the tip and knee stay.

    A knee the box has grown over is taken out to the nearest point of its edge. Any other annotation stays as it is.
    """
    if annotation.kind is not Kind.CALLOUT or not annotation.callout:
        return annotation
    tip, knee, _joint = annotation.callout
    knee = outside(annotation.rectangle, knee)
    return replace(annotation, callout=(tip, knee, joint(annotation.rectangle, knee)))


def outside(box: Rectangle, point: Point) -> Point:
    """A point out of a box: as it is, if it is not inside; else the nearest point of the box's edge."""
    left, top, right, bottom = box
    x, y = point
    if not (left < x < right and top < y < bottom):
        return point
    return ((left, y), (right, y), (x, top), (x, bottom))[_facing(box, point)]


def with_tip(annotation: Annotation, point: Point, page_size: Size) -> Annotation:
    """A callout with its tip taken to a point of its page; its knee and its box stay."""
    _tip, knee, where = annotation.callout
    return replace(annotation, callout=(_inside_page(point, page_size), knee, where))


def with_knee(annotation: Annotation, point: Point, page_size: Size) -> Annotation:
    """A callout with its knee taken to a point of its page, but not into its box (it stops at its edge).

    Its line then joins the box at the middle of the side that faces the knee; its tip and its box stay.
    """
    tip, _knee, where = annotation.callout
    knee = _inside_page(point, page_size)
    return rejoined(replace(annotation, callout=(tip, knee, where)))


def _inside_page(point: Point, page_size: Size) -> Point:
    width, height = page_size
    return min(max(point[0], 0.0), width), min(max(point[1], 0.0), height)


def callout_bounds(annotation: Annotation) -> Rectangle:
    """The rectangle a callout takes on its page: its box and its line (its rectangle alone, for any other)."""
    return bounds([annotation.rectangle, *((x, y, x, y) for x, y in annotation.callout)])


def drawn_line(annotation: Annotation) -> list[Point]:
    """A callout's line as it is drawn: from its joint to its knee and its tip, where its arrowhead is."""
    return list(reversed(annotation.callout))


def line_alone(annotation: Annotation) -> Annotation:
    """A callout as only its line is drawn, by Penfold: to show it while its box is written over."""
    style = replace(annotation.style, background=False, border=False)
    return replace(annotation, managed=True, text="", style=style)


def born_line(box: Rectangle, tip: Point, page_size: Size) -> tuple[Point, Point, Point]:
    """The line of a new callout pointing at a tip: from the middle of the side of its box that faces the tip.

    Its knee is KNEE_LENGTH out from that side, straight (within the page); its line goes from the tip to the knee and
    the joint.
    """
    x, y = joint(box, tip)
    out_x, out_y = ((-1.0, 0.0), (1.0, 0.0), (0.0, -1.0), (0.0, 1.0))[_facing(box, tip)]
    knee = _inside_page((x + out_x * KNEE_LENGTH, y + out_y * KNEE_LENGTH), page_size)
    return tip, knee, (x, y)


def placed_box(tip: Point, pointer: Point, size: Size, page_size: Size) -> Rectangle:
    """Where the box of a callout being drawn goes: the pointer is where its line joins it, the box beyond.

    Beside the pointer, away from the tip; above or below it when the tip is more below or above than aside, and within
    half the box's width aside. It is moved into the page as far as it needs.
    """
    width, height = size
    across, down = pointer[0] - tip[0], pointer[1] - tip[1]
    if abs(down) > abs(across) and abs(across) < width / 2:
        left = pointer[0] - width / 2
        top = pointer[1] if down > 0 else pointer[1] - height
    else:
        left = pointer[0] if across >= 0 else pointer[0] - width
        top = pointer[1] - height / 2
    page_width, page_height = page_size
    left = min(max(left, 0.0), max(page_width - width, 0.0))
    top = min(max(top, 0.0), max(page_height - height, 0.0))
    return left, top, left + width, top + height
