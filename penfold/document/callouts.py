"""Callouts: text boxes with a callout line that points at something of the page (/IT /FreeTextCallout, 12.5.6.6).

The line goes from its tip, which has an open arrowhead, as an arrow's, to its knee, and from there to where it joins
the box: the middle of the side of the box that faces the knee. When the box changes (its text, its width, its letters),
the tip and the knee stay, and only the joint moves (rejoined); the knee never goes into the box. The tip and the knee
are moved with their handles (with_tip, with_knee), within the page. The box itself is a text box's
(rendering/text_box.py).

Points and rectangles are those of the annotations: in points of the page as shown, from its top left corner.
"""

from dataclasses import replace

from penfold.document.annotations import Annotation, Kind, Point
from penfold.document.geometry import Rectangle, Size, bounds


def joint(box: Rectangle, knee: Point) -> Point:
    """Where a callout's line joins its box: the middle of the side that faces its knee.

    The left or right side when the knee is to that side of the box; the top or bottom one when it is just above or
    below it; the nearest side when it is inside (which the box's handles do not let happen).
    """
    left, top, right, bottom = box
    x, y = knee
    middle_x, middle_y = (left + right) / 2, (top + bottom) / 2
    if x < left:
        return left, middle_y
    if x > right:
        return right, middle_y
    if y < top:
        return middle_x, top
    if y > bottom:
        return middle_x, bottom
    nearest = min((x - left, 0), (right - x, 1), (y - top, 2), (bottom - y, 3))[1]
    return ((left, middle_y), (right, middle_y), (middle_x, top), (middle_x, bottom))[nearest]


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
    nearest = min((x - left, 0), (right - x, 1), (y - top, 2), (bottom - y, 3))[1]
    return ((left, y), (right, y), (x, top), (x, bottom))[nearest]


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
