"""Callouts: text boxes with a callout line that points at something of the page (/IT /FreeTextCallout, 12.5.6.6).

The line goes from its tip, which has an open arrowhead, as an arrow's, to its knee, and from there to where it joins
the box: the middle of the side of the box that faces the knee. When the box changes (its text, its width, its letters),
the tip and the knee stay, and only the joint moves (rejoined). The box itself is a text box's (rendering/text_box.py).

Points and rectangles are those of the annotations: in points of the page as shown, from its top left corner.
"""

from dataclasses import replace

from penfold.document.annotations import Annotation, Kind, Point
from penfold.document.geometry import Rectangle, bounds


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

    Any other annotation stays as it is.
    """
    if annotation.kind is not Kind.CALLOUT or not annotation.callout:
        return annotation
    tip, knee, _joint = annotation.callout
    return replace(annotation, callout=(tip, knee, joint(annotation.rectangle, knee)))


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
