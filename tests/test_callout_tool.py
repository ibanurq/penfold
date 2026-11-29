"""Drawing callouts with the annotation bar: from the tip to where the line joins the box, then writing its text."""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gdk, GLib

from penfold.document.annotations import Annotation, Kind
from penfold.document.callouts import KNEE_LENGTH, born_line, placed_box
from penfold.document.commands.pages import RotatePages
from penfold.rendering.text_box import DEFAULT_WIDTH, text_height
from penfold.ui.annotation_toolbar import TOOL_GROUPS, Tool
from tests.gtk_helpers import process_pending_events
from tests.sample_pdfs import make_pdf
from tests.test_document_window import open_and_wait, window
from tests.test_shape_drawing import drag

if TYPE_CHECKING:
    from penfold.ui.text_box_editor import TextBoxEditor
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]
A4 = (595.0, 842.0)
SIZE = (200.0, 30.0)


@pytest.fixture
def callout_tool_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf", page_count=2))
    window.activate_action("win.annotation-tool", GLib.Variant.new_string(Tool.CALLOUT.value))
    return window


def editor_after(window: "PenfoldWindow", start: tuple[float, float], end: tuple[float, float]) -> "TextBoxEditor":
    drag(window, 0, start, end)
    process_pending_events()
    editor = window.document_view.text_editor
    assert editor is not None
    return editor


def made(window: "PenfoldWindow") -> list[Annotation]:
    assert window.document is not None
    return [annotation for annotation in window.document.annotations if annotation.managed]


def test_its_button_comes_after_text_box() -> None:
    assert (Tool.COMMENT, Tool.TEXT_BOX, Tool.CALLOUT) in TOOL_GROUPS
    assert Tool.CALLOUT.kind is Kind.CALLOUT


def test_its_box_goes_beyond_the_pointer_away_from_the_tip() -> None:
    assert placed_box((100, 300), (200, 280), SIZE, A4) == (200, 265, 400, 295)  # The tip to the left: box right.
    assert placed_box((500, 300), (400, 320), SIZE, A4) == (200, 305, 400, 335)  # The tip to the right: box left.
    assert placed_box((300, 100), (320, 200), SIZE, A4) == (220, 200, 420, 230)  # The tip above: box below.
    assert placed_box((300, 500), (280, 400), SIZE, A4) == (180, 370, 380, 400)  # The tip below: box above.
    assert placed_box((300, 100), (450, 200), SIZE, A4)[0] == 395  # More aside than half its width: beside, inside.
    assert placed_box((10, 10), (580, 830), SIZE, A4) == (395, 812, 595, 842)  # Moved into the page.


def test_penfold_puts_its_knee_straight_out_from_the_side_facing_the_tip() -> None:
    box = (200.0, 265.0, 400.0, 295.0)
    assert born_line(box, (100, 300), A4) == ((100, 300), (200 - KNEE_LENGTH, 280), (200, 280))
    assert born_line(box, (300, 100), A4) == ((300, 100), (300, 265 - KNEE_LENGTH), (300, 265))
    assert born_line(box, (300, 500), A4) == ((300, 500), (300, 295 + KNEE_LENGTH), (300, 295))
    assert born_line((0, 0, 200, 30), (300, 15), A4)[1] == (212, 15)


def test_a_drag_from_the_tip_draws_it_and_its_text_is_written_in_its_box(callout_tool_window: "PenfoldWindow") -> None:
    window = callout_tool_window
    view = window.document_view
    editor = editor_after(window, (100, 300), (200, 280))
    assert (*editor.corner, editor.width) == pytest.approx((200, 280 - text_height("", 200) / 2, DEFAULT_WIDTH))
    preview = view._preview
    assert preview is not None
    assert (preview.kind, preview.text) == (Kind.CALLOUT, "")
    assert preview.callout[0] == pytest.approx((100, 300))  # Its line, shown.
    editor.text_view.get_buffer().set_text("Two lines\nof text")
    process_pending_events()
    grown = view._preview
    assert grown is not None
    assert grown.callout[2][1] > preview.callout[2][1]  # The line follows the box as it grows.
    editor.finish(apply=True)
    (callout,) = made(window)
    assert (callout.kind, callout.text, callout.text_turn) == (Kind.CALLOUT, "Two lines\nof text", 0)
    left, top, right, bottom = callout.rectangle
    assert (left, top, right - left) == pytest.approx((200, editor.corner[1], 200))
    assert bottom - top == pytest.approx(text_height("Two lines\nof text", 200))
    middle = (top + bottom) / 2
    assert [value for point in callout.callout for value in point] == pytest.approx(
        [100, 300, 200 - KNEE_LENGTH, middle, 200, middle]
    )
    assert callout.drawing.startswith(b"%PDF")
    assert (view.text_editor is None, view._preview is None) == (True, True)
    assert window.annotating.tool is Tool.CALLOUT  # It stays chosen.
    window.activate_action("win.undo", None)
    assert made(window) == []


def test_a_click_or_a_short_drag_makes_nothing(callout_tool_window: "PenfoldWindow") -> None:
    window = callout_tool_window
    drag(window, 0, (100, 100), (101, 101))
    process_pending_events()
    assert window.document_view.text_editor is None
    assert made(window) == []


def test_escape_cancels_and_a_blank_one_makes_nothing(callout_tool_window: "PenfoldWindow") -> None:
    window = callout_tool_window
    editor = editor_after(window, (100, 100), (200, 150))
    editor.text_view.get_buffer().set_text("Gone")
    assert editor._on_key_pressed(None, Gdk.KEY_Escape, 0, Gdk.ModifierType(0))  # type: ignore[arg-type]
    assert window.document_view._preview is None
    editor = editor_after(window, (100, 300), (200, 350))
    editor.text_view.get_buffer().set_text("   ")
    assert editor._on_key_pressed(None, Gdk.KEY_Return, 0, Gdk.ModifierType.CONTROL_MASK)  # type: ignore[arg-type]
    assert made(window) == []


def test_on_a_turned_page_its_box_is_upright(callout_tool_window: "PenfoldWindow") -> None:
    window = callout_tool_window
    document = window.document
    assert document is not None
    document.execute(RotatePages(document, [0], 90))
    process_pending_events()
    editor = editor_after(window, (100, 300), (200, 280))
    editor.text_view.get_buffer().set_text("Upright")
    editor.finish(apply=True)
    (callout,) = made(window)
    assert callout.text_turn == 90
    left, top, right, bottom = callout.rectangle
    assert right - left == pytest.approx(text_height("Upright", 200))  # Across the unturned page.
    assert bottom - top == pytest.approx(200)
