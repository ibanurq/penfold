"""Putting callouts with the annotation bar: three clicks (tip, knee, box), then writing its text."""

from typing import TYPE_CHECKING

import pytest
from gi.repository import Gdk

from penfold.document.annotations import Kind, LineEnds
from penfold.document.callouts import placed_box
from penfold.document.commands.pages import RotatePages
from penfold.rendering.text_box import CALLOUT_WIDTH, DEFAULT_WIDTH, text_height
from penfold.ui.annotation_toolbar import TOOL_GROUPS, Tool
from tests.gtk_helpers import process_pending_events
from tests.test_document_window import window
from tests.test_polyline_tool import click, flat, hover, press_key, preview
from tests.test_shape_drawing import choose, drag, made, shape_window

if TYPE_CHECKING:
    from penfold.ui.text_box_editor import TextBoxEditor
    from penfold.ui.window import PenfoldWindow

__all__ = ["shape_window", "window"]
A4 = (595.0, 842.0)
SIZE = (200.0, 30.0)


def three_clicks(window: "PenfoldWindow", *points: tuple[float, float]) -> "TextBoxEditor":
    for point in points:
        click(window, point)
    editor = window.document_view.text_editor
    assert editor is not None
    return editor


def test_its_button_comes_after_text_box() -> None:
    assert (Tool.COMMENT, Tool.TEXT_BOX, Tool.CALLOUT) in TOOL_GROUPS
    assert Tool.CALLOUT.kind is Kind.CALLOUT


def test_its_box_goes_beyond_the_pointer_away_from_the_knee() -> None:
    assert placed_box((100, 300), (200, 280), SIZE, A4) == (200, 265, 400, 295)  # The knee to the left: box right.
    assert placed_box((500, 300), (400, 320), SIZE, A4) == (200, 305, 400, 335)  # The knee to the right: box left.
    assert placed_box((300, 100), (320, 200), SIZE, A4) == (220, 200, 420, 230)  # The knee above: box below.
    assert placed_box((300, 500), (280, 400), SIZE, A4) == (180, 370, 380, 400)  # The knee below: box above.
    assert placed_box((300, 100), (450, 200), SIZE, A4)[0] == 395  # More aside than half its width: beside, inside.
    assert placed_box((10, 10), (580, 830), SIZE, A4) == (395, 812, 595, 842)  # Moved into the page.


def test_three_clicks_put_it_and_its_text_is_written_in_its_box(shape_window: "PenfoldWindow") -> None:
    window = shape_window
    choose(window, Tool.CALLOUT)
    click(window, (100, 300))  # Its tip.
    hover(window, (150, 250))
    shown = preview(window)
    assert shown is not None
    assert (shown.kind, shown.style.line_ends) == (Kind.POLYLINE, LineEnds.END)  # Its line alone, to the pointer.
    assert flat(shown.vertices) == pytest.approx([150, 250, 100, 300])  # Its arrowhead at the tip.
    click(window, (150, 250))  # Its knee.
    hover(window, (200, 250))
    shown = preview(window)
    assert shown is not None
    assert shown.kind is Kind.CALLOUT  # With its box, beyond the pointer.
    assert shown.rectangle[0] == pytest.approx(200)
    editor = three_clicks(window, (200, 250))  # Where its line joins its box: now it is written.
    height = text_height("", CALLOUT_WIDTH)
    assert (*editor.corner, editor.width) == pytest.approx((200, 250 - height / 2, CALLOUT_WIDTH))
    assert editor.width == pytest.approx(0.65 * DEFAULT_WIDTH)  # Narrower than a text box's.
    line = preview(window)
    assert line is not None
    assert (line.kind, line.text) == (Kind.CALLOUT, "")  # Its line, shown while it is written.
    editor.text_view.get_buffer().set_text("Two lines\nof text")
    process_pending_events()
    grown = preview(window)
    assert grown is not None
    assert grown.callout[2][1] > line.callout[2][1]  # The line follows the box as it grows.
    editor.finish(apply=True)
    (callout,) = made(window)
    assert (callout.kind, callout.text, callout.text_turn) == (Kind.CALLOUT, "Two lines\nof text", 0)
    left, top, right, bottom = callout.rectangle
    assert (left, top, right - left) == pytest.approx((200, editor.corner[1], CALLOUT_WIDTH))
    assert bottom - top == pytest.approx(text_height("Two lines\nof text", CALLOUT_WIDTH))
    middle = (top + bottom) / 2
    assert flat(callout.callout) == pytest.approx([100, 300, 150, 250, 200, middle])  # The knee where it was put.
    assert callout.drawing.startswith(b"%PDF")
    assert (window.document_view.text_editor is None, preview(window) is None) == (True, True)
    assert window.annotating.tool is Tool.CALLOUT  # It stays chosen.
    window.activate_action("win.undo", None)
    assert made(window) == []


def test_backspace_takes_away_the_last_click_and_escape_cancels(shape_window: "PenfoldWindow") -> None:
    window = shape_window
    choose(window, Tool.CALLOUT)
    click(window, (100, 300))
    click(window, (150, 250))
    assert press_key(window, Gdk.KEY_BackSpace)  # The knee goes.
    assert press_key(window, Gdk.KEY_Return)  # Enter does not finish it: its third click does.
    click(window, (160, 260))  # The knee again.
    vertices = window.document_view.vertex_drawer
    assert vertices is not None
    assert flat(tuple(vertices.vertices)) == pytest.approx([100, 300, 160, 260])
    assert press_key(window, Gdk.KEY_Escape)
    assert preview(window) is None
    assert window.document_view.text_editor is None
    assert made(window) == []


def test_a_double_click_puts_one_click_and_a_drag_puts_none(shape_window: "PenfoldWindow") -> None:
    window = shape_window
    choose(window, Tool.CALLOUT)
    click(window, (100, 300))
    click(window, (100, 300), n_press=2)  # The second press of a double click: nothing.
    vertices = window.document_view.vertex_drawer
    assert vertices is not None
    assert len(vertices.vertices) == 1
    assert press_key(window, Gdk.KEY_Escape)
    drag(window, 0, (100, 100), (300, 200))  # A drag is no gesture of its own: its press is one click.
    process_pending_events()
    assert (window.document_view.text_editor, made(window)) == (None, [])


def test_escape_while_writing_or_a_blank_text_makes_nothing(shape_window: "PenfoldWindow") -> None:
    window = shape_window
    choose(window, Tool.CALLOUT)
    editor = three_clicks(window, (100, 100), (150, 120), (200, 150))
    editor.text_view.get_buffer().set_text("Gone")
    assert editor._on_key_pressed(None, Gdk.KEY_Escape, 0, Gdk.ModifierType(0))  # type: ignore[arg-type]
    assert preview(window) is None
    editor = three_clicks(window, (100, 300), (150, 320), (200, 350))
    editor.text_view.get_buffer().set_text("   ")
    assert editor._on_key_pressed(None, Gdk.KEY_Return, 0, Gdk.ModifierType.CONTROL_MASK)  # type: ignore[arg-type]
    assert made(window) == []


def test_on_a_turned_page_its_box_is_upright(shape_window: "PenfoldWindow") -> None:
    window = shape_window
    document = window.document
    assert document is not None
    document.execute(RotatePages(document, [0], 90))
    process_pending_events()
    choose(window, Tool.CALLOUT)
    editor = three_clicks(window, (100, 300), (150, 290), (200, 280))
    editor.text_view.get_buffer().set_text("Upright")
    editor.finish(apply=True)
    (callout,) = made(window)
    assert callout.text_turn == 90
    left, top, right, bottom = callout.rectangle
    assert right - left == pytest.approx(text_height("Upright", CALLOUT_WIDTH))  # Across the unturned page.
    assert bottom - top == pytest.approx(CALLOUT_WIDTH)
