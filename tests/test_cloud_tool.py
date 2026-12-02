"""Drawing clouds click by click with the Cloud tool."""

from typing import TYPE_CHECKING

import pytest
from gi.repository import Gdk, Gio

from penfold import config
from penfold.document.annotations import Kind, LineStyle, Style
from penfold.ui.annotation_icons import KIND_ICONS, kind_names, shown_kind
from penfold.ui.annotation_toolbar import HIDDEN_TOOLS_KEY, TOOL_GROUPS, Tool, hidden_tools
from tests.test_document_window import window
from tests.test_polyline_tool import click, flat, hover, press_key, preview
from tests.test_shape_drawing import choose, made, shape_window

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

__all__ = ["shape_window", "window"]


def test_it_comes_after_the_polygon_and_before_the_arrow_with_its_icon_and_name() -> None:
    shapes = next(group for group in TOOL_GROUPS if Tool.POLYGON in group)
    assert shapes.index(Tool.CLOUD) == shapes.index(Tool.POLYGON) + 1
    assert shapes.index(Tool.ARROW) == shapes.index(Tool.CLOUD) + 1
    assert Tool.CLOUD.kind is Kind.CLOUD
    assert (KIND_ICONS[Kind.CLOUD], kind_names()[Kind.CLOUD]) == ("penfold-type-cloud-symbolic", "Cloud")


@pytest.mark.usefixtures("shape_window")  # Its settings.
def test_it_is_left_out_of_the_bar_by_default_but_not_for_who_chose_tools_before() -> None:
    assert Tool.CLOUD in hidden_tools(Gio.Settings(schema_id=config.APP_ID).get_strv(HIDDEN_TOOLS_KEY))
    assert Tool.CLOUD not in hidden_tools(["squiggly", "polygon"])  # Chosen before it was made: it is shown.


def test_it_shows_with_its_bumps_as_it_is_drawn_and_a_double_click_finishes_it(shape_window: "PenfoldWindow") -> None:
    window = shape_window
    choose(window, Tool.CLOUD)
    click(window, (100, 100))
    hover(window, (200, 150))
    shown = preview(window)
    assert shown is not None
    assert shown.kind is Kind.POLYLINE  # One stretch, to the pointer.
    click(window, (200, 150))
    hover(window, (150, 250))
    shown = preview(window)
    assert shown is not None
    assert (shown.kind, shown.style.cloudy) == (Kind.POLYGON, True)  # Closed, with its bumps, back to the first.
    assert flat(shown.vertices) == pytest.approx([100, 100, 200, 150, 150, 250])
    click(window, (150, 250))
    click(window, (150, 250), n_press=2)  # The second press of a double click: it puts no vertex.
    (cloud,) = made(window)
    assert (cloud.kind, cloud.subtype, cloud.page, shown_kind(cloud)) == (Kind.POLYGON, "Polygon", 0, Kind.CLOUD)
    assert flat(cloud.vertices) == pytest.approx([100, 100, 200, 150, 150, 250])
    assert cloud.style == Style(line_style=LineStyle.CLOUDY)  # A polygon with a cloudy line: 1 point, not filled.
    assert preview(window) is None
    assert window.annotating.tool is Tool.CLOUD  # It stays.


def test_a_click_on_its_first_vertex_or_enter_closes_it(shape_window: "PenfoldWindow") -> None:
    window = shape_window
    choose(window, Tool.CLOUD)
    for point in ((100, 100), (200, 100), (200, 200)):
        click(window, point)
    click(window, (102, 101))  # Near enough to the first: it puts no vertex.
    (cloud,) = made(window)
    assert flat(cloud.vertices) == pytest.approx([100, 100, 200, 100, 200, 200])
    click(window, (300, 300))
    click(window, (400, 300))
    click(window, (350, 400))
    press_key(window, Gdk.KEY_Return)
    assert [shown_kind(item) for item in made(window)] == [Kind.CLOUD, Kind.CLOUD]


def test_with_two_vertices_nothing_is_made(shape_window: "PenfoldWindow") -> None:
    window = shape_window
    choose(window, Tool.CLOUD)
    click(window, (100, 100))
    click(window, (200, 100))
    press_key(window, Gdk.KEY_Return)
    assert made(window) == []
