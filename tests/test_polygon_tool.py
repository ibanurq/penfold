"""Drawing polygons click by click with the Polygon tool."""

from typing import TYPE_CHECKING

import pytest
from gi.repository import Gdk

from penfold.document.annotations import Kind, Style
from penfold.ui.annotation_toolbar import TOOL_GROUPS, Tool
from tests.test_document_window import window
from tests.test_polyline_tool import click, flat, hover, press_key, preview
from tests.test_shape_drawing import choose, made, shape_window

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

__all__ = ["shape_window", "window"]


def test_it_comes_after_the_circle_and_before_the_arrow() -> None:
    shapes = next(group for group in TOOL_GROUPS if Tool.CIRCLE in group)
    assert shapes.index(Tool.POLYGON) == shapes.index(Tool.CIRCLE) + 1
    assert shapes.index(Tool.ARROW) == shapes.index(Tool.POLYGON) + 1


def test_it_shows_closed_as_it_is_drawn_and_a_double_click_finishes_it(shape_window: "PenfoldWindow") -> None:
    window = shape_window
    choose(window, Tool.POLYGON)
    click(window, (100, 100))
    hover(window, (200, 150))
    shown = preview(window)
    assert shown is not None
    assert shown.kind is Kind.POLYLINE  # One stretch, to the pointer.
    assert flat(shown.vertices) == pytest.approx([100, 100, 200, 150])
    click(window, (200, 150))
    hover(window, (150, 250))
    shown = preview(window)
    assert shown is not None
    assert shown.kind is Kind.POLYGON  # Closed: back from the pointer to the first vertex.
    assert flat(shown.vertices) == pytest.approx([100, 100, 200, 150, 150, 250])
    click(window, (150, 250))
    click(window, (150, 250), n_press=2)  # The second press of a double click: it puts no vertex.
    (polygon,) = made(window)
    assert (polygon.kind, polygon.page) == (Kind.POLYGON, 0)
    assert flat(polygon.vertices) == pytest.approx([100, 100, 200, 150, 150, 250])
    assert polygon.rectangle == pytest.approx((100, 100, 200, 250))
    assert polygon.style == Style()  # As new ones are: 1 point, solid, not filled.
    assert preview(window) is None
    assert window.annotating.tool is Tool.POLYGON  # It stays.


def test_a_click_on_its_first_vertex_closes_it(shape_window: "PenfoldWindow") -> None:
    window = shape_window
    choose(window, Tool.POLYGON)
    for point in ((100, 100), (200, 100), (200, 200), (100, 200)):
        click(window, point)
    click(window, (102, 101))  # Near enough to the first: it puts no vertex.
    (polygon,) = made(window)
    assert flat(polygon.vertices) == pytest.approx([100, 100, 200, 100, 200, 200, 100, 200])
    click(window, (102, 101), n_press=2)  # A double click there: its second press starts no other one.
    view = window.document_view
    assert view.vertex_drawer is not None
    assert not view.vertex_drawer.drawing
    assert len(made(window)) == 1


def test_with_fewer_than_three_vertices_nothing_is_made(shape_window: "PenfoldWindow") -> None:
    window = shape_window
    choose(window, Tool.POLYGON)
    click(window, (100, 100))
    click(window, (200, 200))
    assert press_key(window, Gdk.KEY_Return)
    click(window, (100, 100))
    click(window, (200, 200))
    click(window, (100, 100))  # Its first vertex: it is finished, with too few.
    assert (made(window), preview(window)) == ([], None)


def test_a_polyline_is_not_closed_by_a_click_on_its_first_vertex(shape_window: "PenfoldWindow") -> None:
    window = shape_window
    choose(window, Tool.POLYLINE)
    for point in ((100, 100), (200, 100), (200, 200), (100, 100)):
        click(window, point)
    press_key(window, Gdk.KEY_Return)
    (polyline,) = made(window)
    assert polyline.kind is Kind.POLYLINE
    assert flat(polyline.vertices) == pytest.approx([100, 100, 200, 100, 200, 200, 100, 100])
