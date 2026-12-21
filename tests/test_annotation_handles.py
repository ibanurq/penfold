"""Moving annotations and changing their size with handles on the page."""

from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gdk

from penfold.document.annotations import Annotation, Kind, LineEnds, new_annotation
from penfold.document.commands.annotations import AddAnnotations
from penfold.document.commands.pages import RotatePages
from penfold.document.reshaping import Handle, Vertex
from penfold.rendering.text_box import text_box_pdf, text_height, written_frame
from penfold.ui.annotation_toolbar import Tool
from tests.gtk_helpers import process_pending_events, wait_until
from tests.test_annotation_menu import (
    PAGE_HEIGHT,
    annotated_window,
    callout_window,
    cloud_window,
    cloudy_rectangle_window,
    freehand_window,
    highlighter_window,
    make_annotated_pdf,
    panel_window,
    polygon_window,
    polyline_window,
    right_click,
    show_cloud,
)
from tests.test_document_window import open_and_wait, shown_window, window
from tests.test_shape_drawing import FakeDrag, drag, widget_point
from tests.test_text_box_writing import made

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.handle_editor import HandleEditor
    from penfold.ui.window import PenfoldWindow

__all__ = [
    "annotated_window",
    "callout_window",
    "cloud_window",
    "cloudy_rectangle_window",
    "freehand_window",
    "highlighter_window",
    "panel_window",
    "polygon_window",
    "polyline_window",
    "window",
]
RED = (0.965, 0.38, 0.318)
SQUARE = (100.0, 100.0, 300.0, 200.0)


@pytest.fixture
def square_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    """A document with a rectangle made in Penfold on its first page."""
    from tests.sample_pdfs import make_pdf

    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf", page_count=2))
    document = window.document
    assert document is not None
    document.execute(AddAnnotations(document, [new_annotation(Kind.RECTANGLE, 0, SQUARE, RED, "Iban")]))
    process_pending_events()
    return window


def the_square(window: "PenfoldWindow") -> Annotation:
    assert window.document is not None
    return next(item for item in window.document.annotations if item.kind is Kind.RECTANGLE)


def start_editing(window: "PenfoldWindow", at: tuple[float, float]) -> "HandleEditor":
    """Right-click a point of the first page as shown, and choose Move and Resize."""
    view = window.document_view
    view.view_pointer._ask_for_menu(*widget_point(window, 0, *at))
    process_pending_events()
    window.activate_action("win.reshape-annotation", None)
    process_pending_events()
    editor = view.handle_editor
    assert editor is not None
    return editor


def press_key(window: "PenfoldWindow", keyval: int) -> None:
    window.document_view.view_pointer._on_key_pressed(None, keyval, 0, Gdk.ModifierType(0))  # type: ignore[arg-type]
    process_pending_events()


def test_a_corner_changes_the_size_and_enter_accepts_it_as_one_edit(square_window: "PenfoldWindow") -> None:
    window = square_window
    original = the_square(window)
    editor = start_editing(window, (100, 150))
    assert window.document_view._hidden is original  # Shown as it changes instead.
    drag(window, 0, (300, 200), (350, 260))
    assert editor.annotation.rectangle == pytest.approx((100, 100, 350, 260))
    assert the_square(window) is original  # Not changed until accepted.
    press_key(window, Gdk.KEY_Return)
    view = window.document_view
    assert (view.handle_editor, view._hidden) == (None, None)
    assert the_square(window).rectangle == pytest.approx((100, 100, 350, 260))
    window.activate_action("win.undo", None)
    assert the_square(window) is original


def test_dragging_it_from_inside_moves_it_and_a_click_outside_accepts(square_window: "PenfoldWindow") -> None:
    window = square_window
    start_editing(window, (100, 150))
    drag(window, 0, (200, 150), (230, 190))
    view = window.document_view
    view.view_pointer._on_pressed(None, 1, *widget_point(window, 0, 500, 600))  # type: ignore[arg-type]
    process_pending_events()
    assert view.handle_editor is None
    assert the_square(window).rectangle == pytest.approx((130, 140, 330, 240))


def test_esc_cancels_the_change(square_window: "PenfoldWindow") -> None:
    window = square_window
    original = the_square(window)
    assert window.document is not None
    last_edit = window.document.last_edit
    start_editing(window, (100, 150))
    drag(window, 0, (100, 100), (20, 40))
    press_key(window, Gdk.KEY_Escape)
    assert window.document_view.handle_editor is None
    assert the_square(window) is original
    assert window.document.last_edit is last_edit  # Nothing to undo.


def test_undoing_meanwhile_cancels_the_handles(square_window: "PenfoldWindow") -> None:
    window = square_window
    start_editing(window, (100, 150))
    window.activate_action("win.undo", None)  # Takes the rectangle away.
    process_pending_events()
    assert window.document_view.handle_editor is None


def test_the_handles_follow_a_turned_page(square_window: "PenfoldWindow") -> None:
    window = square_window
    document = window.document
    assert document is not None
    document.execute(RotatePages(document, [0], 90))
    process_pending_events()
    # Turned clockwise, the rectangle's top left corner (100, 100) shows at the top right, at (842 - 100, 100).
    editor = start_editing(window, (842 - 150, 100))
    assert editor.handle_at(*widget_point(window, 0, 742, 100)) is Handle.TOP_LEFT
    drag(window, 0, (742, 100), (702, 60))  # Left and up as shown: left and down on the unturned page.
    press_key(window, Gdk.KEY_Return)
    assert the_square(window).rectangle == pytest.approx((60, 140, 300, 200))


def test_the_cursor_says_what_a_drag_does(square_window: "PenfoldWindow") -> None:
    window = square_window
    editor = start_editing(window, (100, 150))
    assert editor.cursor_at(*widget_point(window, 0, 300, 200)) == "nwse-resize"
    assert editor.cursor_at(*widget_point(window, 0, 300, 100)) == "nesw-resize"
    assert editor.cursor_at(*widget_point(window, 0, 200, 150)) == "move"
    assert editor.cursor_at(*widget_point(window, 0, 500, 500)) is None


def plain_square_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    """The annotations of another program, with a plain square, which Penfold can draw again as it is."""
    import pikepdf

    path = make_annotated_pdf(tmp_path / "annotated.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        square = pdf.pages[0].obj.Annots[1]  # The measure, a plain square instead.
        square.Subtype = pikepdf.Name.Square
        del square["/Vertices"]
        del square["/Measure"]
        pdf.save(path)
    assert open_and_wait(window, path)
    return window


def test_one_of_another_program_moves_keeping_its_own_drawing(window: "PenfoldWindow", tmp_path: Path) -> None:
    window = plain_square_window(window, tmp_path)
    original = the_square(window)
    left, top, right, bottom = original.rectangle
    start_editing(window, (left, top + 50))
    drag(window, 0, (left + 50, top + 50), (left + 60, top + 70))
    press_key(window, Gdk.KEY_Return)
    moved = the_square(window)
    assert (moved.managed, moved.moved_as_is, moved.origin) == (False, True, original.origin)
    assert moved.moved_by == pytest.approx((10, 20))
    assert moved.rectangle == pytest.approx((left + 10, top + 20, right + 10, bottom + 20))
    assert window.document is not None
    assert original in window.document.replaced_annotations  # Poppler leaves it out: Penfold paints it moved.
    assert window.document_view.annotation_layer.painted[0].count(moved) == 1
    window.activate_action("win.undo", None)
    assert the_square(window) is original


def test_a_handle_makes_one_of_another_program_penfolds(window: "PenfoldWindow", tmp_path: Path) -> None:
    window = plain_square_window(window, tmp_path)
    original = the_square(window)
    left, top, right, bottom = original.rectangle
    start_editing(window, (left, top + 50))
    drag(window, 0, (right, bottom), (right + 30, bottom + 10))
    press_key(window, Gdk.KEY_Return)
    changed = the_square(window)
    assert (changed.managed, changed.origin, changed.moved_by) == (True, original.origin, (0.0, 0.0))
    assert changed.rectangle == pytest.approx((left, top, right + 30, bottom + 10))


def test_one_penfold_cannot_draw_again_only_moves_without_a_warning(annotated_window: "PenfoldWindow") -> None:
    window = annotated_window
    original = annotation_of(window, Kind.POLYGON)  # A measure.
    left, top, _right, bottom = original.rectangle
    editor = start_editing(window, (left, (top + bottom) / 2))  # On its line.
    assert editor.handle_at(*widget_point(window, 0, left, top)) is None  # No handles.
    drag(window, 0, (left + 50, top + 50), (left + 40, top + 45))
    press_key(window, Gdk.KEY_Return)
    moved = annotation_of(window, Kind.POLYGON)
    assert (moved.moved_as_is, moved.foreign_look) == (True, original.foreign_look)
    assert moved.moved_by == pytest.approx((-10, -5))


def test_one_moved_without_handles_has_its_frame_outside_it(annotated_window: "PenfoldWindow") -> None:
    window = annotated_window
    measure = annotation_of(window, Kind.POLYGON)  # Only moved.
    left, top, right, bottom = measure.rectangle
    editor = start_editing(window, (left, (top + bottom) / 2))  # On its line.
    view = window.document_view
    page = view.shown_page(0)
    assert page is not None
    outside = 6 / view.zoom  # Six pixels, whatever the zoom.
    assert editor._frame_bounds(page) == pytest.approx(
        (left - outside, top - outside, right + outside, bottom + outside)
    )
    middle = ((left + right) / 2, (top + bottom) / 2)
    assert editor.cursor_at(*widget_point(window, 0, *middle)) == "move"  # Anywhere inside it, not only on its line.
    assert editor.cursor_at(*widget_point(window, 0, left - outside / 2, top + 50)) == "move"  # Up to its frame.
    assert editor.cursor_at(*widget_point(window, 0, left - 2 * outside, top + 50)) is None
    drag(window, 0, middle, (middle[0] + 10, middle[1] + 20))
    press_key(window, Gdk.KEY_Return)
    assert annotation_of(window, Kind.POLYGON).moved_by == pytest.approx((10, 20))


def test_a_polyline_moves_when_its_line_is_dragged(polyline_window: "PenfoldWindow") -> None:
    from penfold.ui.annotation_editing import _can_resize, _reshape_label

    window = polyline_window
    assert window.document is not None
    original = annotation_of(window, Kind.POLYLINE)
    editor = start_editing(window, (150, 842 - 770))
    assert _reshape_label(original) == "_Move and Reshape"  # Its handles change its shape, not its size.
    assert editor.handle_at(*widget_point(window, 0, 101, 842 - 751)) == Vertex(0)  # At its vertices.
    assert editor.cursor_at(*widget_point(window, 0, 200, 842 - 790)) == "crosshair"
    assert editor.cursor_at(*widget_point(window, 0, 150, 842 - 770)) == "move"  # On its line.
    assert not _can_resize(replace(original, foreign_look=("measurement",)))  # Penfold would lose its measure.
    drag(window, 0, (200, 842 - 760), (230, 842 - 700))  # Under its corner: not on it, so the change is accepted.
    assert window.document_view.handle_editor is None
    assert annotation_of(window, Kind.POLYLINE) is original
    start_editing(window, (150, 842 - 770))
    drag(window, 0, (250, 842 - 770), (260, 842 - 750))  # On its second stretch.
    press_key(window, Gdk.KEY_Return)
    moved = annotation_of(window, Kind.POLYLINE)
    assert moved.moved_as_is  # Keeping its own drawing.
    assert moved.moved_by == pytest.approx((10, 20))
    assert [value for vertex in moved.vertices for value in vertex] == pytest.approx([110, 112, 210, 72, 310, 112])


def test_a_filled_polygon_moves_when_its_line_or_its_inside_is_dragged(polygon_window: "PenfoldWindow") -> None:
    from penfold.ui.annotation_editing import _can_resize, _reshape_label

    window = polygon_window
    original = annotation_of(window, Kind.POLYGON)
    editor = start_editing(window, (200, 842 - 765))
    assert _reshape_label(original) == "_Move and Reshape"  # Its handles change its shape, as a polyline's.
    assert editor.handle_at(*widget_point(window, 0, 101, 842 - 751)) == Vertex(0)  # At its vertices.
    assert editor.cursor_at(*widget_point(window, 0, 200, 842 - 790)) == "crosshair"
    assert not _can_resize(replace(original, foreign_look=("measurement",)))  # Penfold would lose its measure.
    assert editor.cursor_at(*widget_point(window, 0, 250, 842 - 770)) == "move"  # On its line.
    assert editor.cursor_at(*widget_point(window, 0, 200, 842 - 765)) == "move"  # On its fill.
    assert editor.cursor_at(*widget_point(window, 0, 120, 842 - 785)) is None  # Outside it, inside its rectangle.
    drag(window, 0, (200, 842 - 765), (210, 842 - 745))
    press_key(window, Gdk.KEY_Return)
    moved = annotation_of(window, Kind.POLYGON)
    assert moved.moved_as_is  # Keeping its own drawing.
    assert moved.moved_by == pytest.approx((10, 20))
    assert [value for vertex in moved.vertices for value in vertex] == pytest.approx([110, 112, 210, 72, 310, 112])


@pytest.mark.parametrize("polygon_window", [False], indirect=True)
def test_an_empty_polygon_moves_only_when_its_line_is_dragged(polygon_window: "PenfoldWindow") -> None:
    window = polygon_window
    original = annotation_of(window, Kind.POLYGON)
    editor = start_editing(window, (250, 842 - 770))
    assert editor.cursor_at(*widget_point(window, 0, 200, 842 - 765)) is None  # Inside it, nothing is drawn.
    drag(window, 0, (200, 842 - 765), (210, 842 - 745))  # So the change is accepted.
    assert window.document_view.handle_editor is None
    assert annotation_of(window, Kind.POLYGON) is original


def test_a_vertex_of_a_polygon_moves_alone_as_one_edit(polygon_window: "PenfoldWindow") -> None:
    window = polygon_window
    original = annotation_of(window, Kind.POLYGON)
    editor = start_editing(window, (250, 842 - 770))
    drag(window, 0, (200, 842 - 790), (200, 842 - 700))  # Its top vertex, under its base: it turns over.
    assert [value for vertex in editor.annotation.vertices for value in vertex] == pytest.approx(
        [100, 92, 200, 142, 300, 92]
    )
    assert annotation_of(window, Kind.POLYGON) is original  # Not changed until accepted.
    press_key(window, Gdk.KEY_Return)
    reshaped = annotation_of(window, Kind.POLYGON)
    assert reshaped.managed  # Penfold draws it again, with its own dashes and fill.
    assert [value for vertex in reshaped.vertices for value in vertex] == pytest.approx([100, 92, 200, 142, 300, 92])
    assert (reshaped.style.dashed, reshaped.style.filled, reshaped.color) == (True, True, original.color)
    window.activate_action("win.undo", None)
    process_pending_events()
    assert annotation_of(window, Kind.POLYGON) is original


def test_a_vertex_of_a_cloud_moves_alone_and_its_bumps_follow(cloud_window: "PenfoldWindow") -> None:
    from penfold.ui.annotation_editing import _reshape_label

    window = cloud_window
    original = annotation_of(window, Kind.POLYGON)  # The cloud, its only annotation.
    assert _reshape_label(original) == "_Move and Reshape"
    editor = start_editing(window, (250, 842 - 770))
    assert editor.handle_at(*widget_point(window, 0, 101, 842 - 751)) == Vertex(0)  # At its vertices.
    assert editor.cursor_at(*widget_point(window, 0, 200, 842 - 745)) == "move"  # On its bumps, outside its base.
    drag(window, 0, (200, 842 - 790), (200, 842 - 820))  # Its top vertex, higher.
    press_key(window, Gdk.KEY_Return)
    reshaped = annotation_of(window, Kind.POLYGON)
    assert reshaped.managed  # Penfold draws it again, with its own bumps.
    assert [value for vertex in reshaped.vertices for value in vertex] == pytest.approx([100, 92, 200, 22, 300, 92])
    assert (reshaped.style.cloudy, reshaped.style.line_width, reshaped.color) == (True, 2.0, original.color)
    window.activate_action("win.undo", None)
    process_pending_events()
    assert annotation_of(window, Kind.POLYGON) is original


def test_a_cloudy_rectangle_has_its_handles_at_the_corners_of_its_outline(
    cloudy_rectangle_window: "PenfoldWindow",
) -> None:
    from penfold.ui.annotation_editing import _reshape_label

    window = cloudy_rectangle_window
    original = annotation_of(window, Kind.RECTANGLE)
    assert _reshape_label(original) == "_Move and Resize"
    editor = start_editing(window, (103, 842 - 770))
    assert editor.handle_at(*widget_point(window, 0, 103, 842 - 797)) is Handle.TOP_LEFT  # Inside its bumps.
    drag(window, 0, (103, 842 - 797), (63, 842 - 817))
    press_key(window, Gdk.KEY_Return)
    resized = annotation_of(window, Kind.RECTANGLE)
    assert resized.managed  # Penfold draws it again, with its own bumps.
    assert resized.rectangle == pytest.approx((63, 842 - 817, 297, 842 - 743))
    assert (resized.style.cloudy, resized.color) == (True, original.color)
    window.activate_action("win.undo", None)
    process_pending_events()
    assert annotation_of(window, Kind.RECTANGLE) is original


def test_a_cloud_moves_when_its_bumps_are_dragged(application: "PenfoldApplication", tmp_path: Path) -> None:
    # In a window of the size every window starts at, as the points tried were chosen with its zoom: in a smaller one,
    # the point inside the cloud is within reach of its bumps.
    with shown_window(application, 1280, 860) as window:
        show_cloud(window, tmp_path)
        editor = start_editing(window, (250, 842 - 770))
        assert editor.cursor_at(*widget_point(window, 0, 200, 842 - 765)) is None  # Inside it, empty: nothing is drawn.
        drag(window, 0, (200, 842 - 745), (210, 842 - 725))
        press_key(window, Gdk.KEY_Return)
        moved = annotation_of(window, Kind.POLYGON)
        assert moved.moved_as_is  # Keeping its own drawing.
        assert [value for vertex in moved.vertices for value in vertex] == pytest.approx([110, 112, 210, 72, 310, 112])


def test_a_vertex_of_a_polyline_moves_alone_as_one_edit(polyline_window: "PenfoldWindow") -> None:
    window = polyline_window
    original = annotation_of(window, Kind.POLYLINE)
    editor = start_editing(window, (150, 842 - 770))
    drag(window, 0, (200, 842 - 790), (200, 842 - 690))  # Its middle vertex, 100 points down.
    assert [value for vertex in editor.annotation.vertices for value in vertex] == pytest.approx(
        [100, 92, 200, 152, 300, 92]
    )
    assert annotation_of(window, Kind.POLYLINE) is original  # Not changed until accepted.
    press_key(window, Gdk.KEY_Return)
    reshaped = annotation_of(window, Kind.POLYLINE)
    assert reshaped.managed  # Penfold draws it again, with its own dashes and arrowhead.
    assert [value for vertex in reshaped.vertices for value in vertex] == pytest.approx([100, 92, 200, 152, 300, 92])
    assert (reshaped.style.dashed, reshaped.style.line_ends, reshaped.color) == (True, LineEnds.END, original.color)
    window.activate_action("win.undo", None)
    process_pending_events()
    assert annotation_of(window, Kind.POLYLINE) is original


def annotation_of(window: "PenfoldWindow", kind: Kind) -> Annotation:
    assert window.document is not None
    return next(item for item in window.document.annotations if item.kind is kind)


def test_a_highlighter_of_another_program_is_drawn_again_when_moved(highlighter_window: "PenfoldWindow") -> None:
    window = highlighter_window
    original = annotation_of(window, Kind.RECTANGLE)
    left, top, right, bottom = original.rectangle
    middle = (top + bottom) / 2
    editor = start_editing(window, (150, middle))
    assert editor.annotation.managed  # Shown as Penfold draws it: multiplied over the page, which its own is not.
    drag(window, 0, (150, middle), (160, middle + 20))
    press_key(window, Gdk.KEY_Return)
    moved = annotation_of(window, Kind.RECTANGLE)
    assert (moved.managed, moved.highlighter, moved.moved_as_is) == (True, True, False)
    assert moved.rectangle == pytest.approx((left + 10, top + 20, right + 10, bottom + 20))


def test_a_freehand_drawing_of_another_program_moves_and_is_stretched(freehand_window: "PenfoldWindow") -> None:
    from penfold.ui.annotation_editing import _reshape_label

    window = freehand_window
    assert window.document is not None
    original = next(item for item in window.document.annotations if item.kind is Kind.FREEHAND)
    editor = start_editing(window, (150, 842 - 770))
    assert _reshape_label(original) == "_Move and Resize"
    assert editor.handle_at(*widget_point(window, 0, 95, 842 - 795)) is Handle.TOP_LEFT  # At its corners.
    drag(window, 0, (200, 842 - 790), (210, 842 - 770))
    press_key(window, Gdk.KEY_Return)
    moved = next(item for item in window.document.annotations if item.kind is Kind.FREEHAND)
    assert moved.moved_as_is
    assert moved.moved_by == pytest.approx((10, 20))
    assert moved.strokes[1][0] == pytest.approx((260, 842 - 680))
    start_editing(window, (160, 842 - 750))
    drag(window, 0, (315, 842 - 675), (415, 842 - 625))  # Its bottom right corner, after it was moved.
    press_key(window, Gdk.KEY_Return)
    stretched = next(item for item in window.document.annotations if item.kind is Kind.FREEHAND)
    assert (stretched.managed, stretched.style.line_width) == (True, 3)  # Drawn again, as wide.
    points = [point for stroke in stretched.strokes for point in stroke]
    assert stretched.rectangle[0] == pytest.approx(105)  # Its left side stays.
    assert (min(x for x, _y in points), max(x for x, _y in points)) == pytest.approx((108, 412))  # 3 points inside.


def test_the_menu_says_move_and_resize_or_move(annotated_window: "PenfoldWindow") -> None:
    from penfold.document.reshaping import can_move
    from penfold.ui.annotation_editing import _can_resize, _reshape_label

    window = annotated_window
    assert window.document is not None
    moved = {item.kind: can_move(item) for item in window.document.annotations}
    resized = {item.kind: _can_resize(item) for item in window.document.annotations}
    assert moved == {
        Kind.HIGHLIGHT: False,  # Marks follow the text instead.
        Kind.POLYGON: True,
        Kind.OTHER: False,
        Kind.COMMENT: True,
        Kind.TEXT_BOX: True,
        Kind.ARROW: True,
    }
    labels = {item.kind: _reshape_label(item) for item in window.document.annotations}
    assert labels == {
        Kind.HIGHLIGHT: "_Adjust Ends",  # It follows the text, it does not move.
        Kind.POLYGON: "_Move",  # A measure: only moved.
        Kind.OTHER: None,
        Kind.COMMENT: "_Move",
        Kind.TEXT_BOX: "_Move and Resize",
        Kind.ARROW: "_Move and Resize",
    }
    assert resized == {
        Kind.HIGHLIGHT: True,  # The text it covers.
        Kind.POLYGON: False,  # A measure: Penfold would lose its number.
        Kind.OTHER: False,
        Kind.COMMENT: False,  # Its size is fixed.
        Kind.TEXT_BOX: True,  # Plain, as Penfold draws them.
        Kind.ARROW: True,
    }


TEXT = "A text long enough to need a few lines in a box of this width, and then some more words."
A4 = (595.0, 842.0)


@pytest.fixture
def text_box_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    """A document with a text box made in Penfold on its first page, 200 points wide from (100, 100)."""
    from tests.sample_pdfs import make_pdf

    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf", page_count=1))
    document = window.document
    assert document is not None
    height = text_height(TEXT, 200)
    box = new_annotation(
        Kind.TEXT_BOX,
        0,
        (100, 100, 300, 100 + height),
        RED,
        "Iban",
        text=TEXT,
        drawing=text_box_pdf(TEXT, (200, height), RED),
    )
    document.execute(AddAnnotations(document, [box]))
    process_pending_events()
    return window


def the_box(window: "PenfoldWindow") -> Annotation:
    assert window.document is not None
    return next(item for item in window.document.annotations if item.kind is Kind.TEXT_BOX)


def test_a_text_box_has_a_handle_at_each_side(text_box_window: "PenfoldWindow") -> None:
    window = text_box_window
    box = the_box(window)
    middle = (box.rectangle[1] + box.rectangle[3]) / 2
    editor = start_editing(window, (200, box.rectangle[1] + 5))
    assert editor.handle_at(*widget_point(window, 0, 100, middle)) is Handle.LEFT
    assert editor.handle_at(*widget_point(window, 0, 300, middle)) is Handle.RIGHT
    assert editor.handle_at(*widget_point(window, 0, 300, box.rectangle[1])) is None  # No corners.
    assert editor.cursor_at(*widget_point(window, 0, 300, middle)) == "ew-resize"


def test_narrower_it_grows_taller_as_it_is_dragged_and_is_drawn_again(text_box_window: "PenfoldWindow") -> None:
    window = text_box_window
    box = the_box(window)
    middle = (box.rectangle[1] + box.rectangle[3]) / 2
    editor = start_editing(window, (200, box.rectangle[1] + 5))
    drag(window, 0, (300, middle), (220, middle + 40))
    shown = editor.annotation  # As the drag ends, before it is accepted: the text laid out again.
    (left, top), width = written_frame(shown, A4)
    assert (left, top, width) == pytest.approx((100, 100, 120))  # The left side stays.
    assert shown.rectangle[3] - shown.rectangle[1] == pytest.approx(text_height(TEXT, 120))
    press_key(window, Gdk.KEY_Return)
    changed = the_box(window)
    assert changed.rectangle == pytest.approx(shown.rectangle)
    assert changed.drawing != box.drawing  # Its saved drawing, made again for the new width.
    window.activate_action("win.undo", None)
    assert the_box(window) is box


def test_a_text_box_moves_as_a_whole(text_box_window: "PenfoldWindow") -> None:
    window = text_box_window
    box = the_box(window)
    start_editing(window, (200, box.rectangle[1] + 5))
    drag(window, 0, (200, box.rectangle[1] + 5), (250, box.rectangle[1] + 35))
    press_key(window, Gdk.KEY_Return)
    left, top, right, bottom = box.rectangle
    assert the_box(window).rectangle == pytest.approx((left + 50, top + 30, right + 50, bottom + 30))


LINE = (100.0, 300.0, 400.0, 500.0)


@pytest.fixture
def arrow_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    """A document with an arrow made in Penfold on its first page, from (100, 300) to (400, 500)."""
    from tests.sample_pdfs import make_pdf

    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf", page_count=1))
    document = window.document
    assert document is not None
    arrow = new_annotation(Kind.ARROW, 0, (100, 300, 400, 500), RED, "Iban", line=LINE)
    document.execute(AddAnnotations(document, [arrow]))
    process_pending_events()
    return window


def the_arrow(window: "PenfoldWindow") -> Annotation:
    assert window.document is not None
    return next(item for item in window.document.annotations if item.kind is Kind.ARROW)


def test_an_arrow_has_a_handle_at_each_end(arrow_window: "PenfoldWindow") -> None:
    window = arrow_window
    editor = start_editing(window, (250, 400))
    assert editor.handle_at(*widget_point(window, 0, 100, 300)) is Handle.START
    assert editor.handle_at(*widget_point(window, 0, 400, 500)) is Handle.END
    assert editor.handle_at(*widget_point(window, 0, 400, 300)) is None  # No corners.
    assert editor.cursor_at(*widget_point(window, 0, 400, 500)) == "crosshair"
    assert editor.cursor_at(*widget_point(window, 0, 250, 400)) == "move"
    assert editor.cursor_at(*widget_point(window, 0, 350, 320)) is None  # Off its line, though within its frame.


def test_an_end_goes_where_it_is_dragged_and_the_other_stays(arrow_window: "PenfoldWindow") -> None:
    window = arrow_window
    original = the_arrow(window)
    start_editing(window, (250, 400))
    drag(window, 0, (400, 500), (450, 250))
    press_key(window, Gdk.KEY_Return)
    changed = the_arrow(window)
    assert changed.line == pytest.approx((100, 300, 450, 250))
    assert changed.rectangle == pytest.approx((100, 250, 450, 300))
    window.activate_action("win.undo", None)
    assert the_arrow(window) is original


def test_dragging_its_line_moves_it_and_a_press_off_its_line_accepts(arrow_window: "PenfoldWindow") -> None:
    window = arrow_window
    start_editing(window, (250, 400))
    drag(window, 0, (250, 400), (270, 380))
    view = window.document_view
    view.view_pointer._on_pressed(None, 1, *widget_point(window, 0, 350, 320))  # type: ignore[arg-type]
    process_pending_events()
    assert view.handle_editor is None
    assert the_arrow(window).line == pytest.approx((120, 280, 420, 480))


COMMENT_SQUARE = (200.0, 200.0, 220.0, 220.0)


@pytest.fixture
def comment_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    """A document with a comment made in Penfold on its first page."""
    from tests.sample_pdfs import make_pdf

    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf", page_count=1))
    document = window.document
    assert document is not None
    comment = new_annotation(Kind.COMMENT, 0, COMMENT_SQUARE, RED, "Iban", text="A note")
    document.execute(AddAnnotations(document, [comment]))
    process_pending_events()
    return window


def the_comment(window: "PenfoldWindow") -> Annotation:
    assert window.document is not None
    return next(item for item in window.document.annotations if item.kind is Kind.COMMENT)


def test_a_comment_has_no_handles_and_moves_keeping_its_size(comment_window: "PenfoldWindow") -> None:
    window = comment_window
    original = the_comment(window)
    editor = start_editing(window, (210, 210))
    assert editor.handle_at(*widget_point(window, 0, 200, 200)) is None
    assert editor.cursor_at(*widget_point(window, 0, 210, 210)) == "move"
    drag(window, 0, (210, 210), (300, 260))
    press_key(window, Gdk.KEY_Return)
    assert the_comment(window).rectangle == pytest.approx((290, 250, 310, 270))
    assert the_comment(window).text == "A note"
    window.activate_action("win.undo", None)
    assert the_comment(window) is original


def test_a_comment_on_a_turned_page_moves_as_the_pointer(comment_window: "PenfoldWindow") -> None:
    window = comment_window
    document = window.document
    assert document is not None
    document.execute(RotatePages(document, [0], 90))
    process_pending_events()
    # Upright on the turned page, it keeps the corner that is its top left unturned: (200, 200) shows at (642, 200).
    start_editing(window, (652, 210))
    drag(window, 0, (652, 210), (612, 250))  # 40 left and 40 down as shown: 40 down and 40 right unturned.
    press_key(window, Gdk.KEY_Return)
    assert the_comment(window).rectangle == pytest.approx((240, 240, 260, 260))


def test_a_handle_taken_back_where_it_was_changes_nothing(window: "PenfoldWindow", tmp_path: Path) -> None:
    window = plain_square_window(window, tmp_path)
    original = the_square(window)
    _left, top, right, bottom = original.rectangle
    start_editing(window, (original.rectangle[0], top + 50))
    drag(window, 0, (right, bottom), (right, bottom))
    press_key(window, Gdk.KEY_Return)
    assert the_square(window) is original


def test_saving_accepts_a_move_not_accepted_yet(square_window: "PenfoldWindow") -> None:
    """Saving with the handles still shown saves what shows (it happened with the Save button)."""
    import pikepdf

    window = square_window
    document = window.document
    assert document is not None
    start_editing(window, (100, 150))
    drag(window, 0, (200, 150), (230, 190))
    window.activate_action("win.save", None)
    assert window.document_view.handle_editor is None
    wait_until(lambda: not document.is_modified)
    with pikepdf.open(document.path) as pdf:
        square = pdf.pages[0].obj.Annots[0]
        assert float(square.Rect[0]) == pytest.approx(130 - 0.5, abs=1)  # Its line, half a point outside.


def test_saving_accepts_a_text_box_being_written(window: "PenfoldWindow", tmp_path: Path) -> None:
    import pikepdf

    from penfold.ui.annotation_toolbar import Tool
    from tests.sample_pdfs import make_pdf
    from tests.test_shape_drawing import choose

    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf", page_count=1))
    document = window.document
    assert document is not None
    choose(window, Tool.TEXT_BOX)
    drag(window, 0, (100, 100), (300, 120))
    process_pending_events()
    editor = window.document_view.text_editor
    assert editor is not None
    editor.text_view.get_buffer().set_text("Written, not applied yet")
    window.activate_action("win.save", None)
    wait_until(lambda: not document.is_modified)
    with pikepdf.open(document.path) as pdf:
        annotations = pdf.pages[0].obj.Annots
        assert [str(annotations[index].Subtype) for index in range(len(annotations))] == ["/FreeText"]


def write_a_text_box(window: "PenfoldWindow", tmp_path: Path) -> None:
    """Open a page and write in a new text box, without accepting it: the document has no change yet."""
    from tests.sample_pdfs import make_pdf
    from tests.test_shape_drawing import choose

    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf", page_count=1))
    choose(window, Tool.TEXT_BOX)
    drag(window, 0, (100, 100), (300, 120))
    process_pending_events()
    editor = window.document_view.text_editor
    assert editor is not None
    editor.text_view.get_buffer().set_text("Written, not applied yet")
    assert window.document is not None
    assert not window.document.is_modified


def test_quitting_accepts_a_text_box_being_written_and_asks_about_it(window: "PenfoldWindow", tmp_path: Path) -> None:
    """As closing the window does: what is written counts as a change, and is not lost without asking."""
    from tests.test_page_editing import answer, unsaved_question

    write_a_text_box(window, tmp_path)
    application = window.get_application()
    assert application is not None
    application.activate_action("quit", None)
    process_pending_events()
    answer(unsaved_question(window), "cancel")
    assert window.get_visible()
    document = window.document
    assert document is not None
    assert window.document_view.text_editor is None
    assert [annotation.kind for annotation in document.annotations] == [Kind.TEXT_BOX]
    assert document.is_modified


def test_opening_another_pdf_asks_about_a_text_box_being_written(window: "PenfoldWindow", tmp_path: Path) -> None:
    from tests.sample_pdfs import make_pdf
    from tests.test_page_editing import answer, unsaved_question

    write_a_text_box(window, tmp_path)
    window.document_opening.open_chosen(make_pdf(tmp_path / "other.pdf"))
    answer(unsaved_question(window), "cancel")
    assert window.document is not None
    assert window.document.file_name == "plain.pdf"


@pytest.fixture
def mark_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    """A page with two lines of text, "Page 1 line 1" and "Page 1 line 2", and the first one highlighted."""
    from penfold.ui.text_selection import PagePoint, TextSelection
    from tests.test_page_content import make_text_pdf

    assert open_and_wait(window, make_text_pdf(tmp_path / "text.pdf"))
    window.document_view.set_selection(TextSelection(PagePoint(0, 95, 70), PagePoint(0, 97, 300)))
    assert window.annotating.mark_selection(Tool.HIGHLIGHT)
    return window


def the_mark(window: "PenfoldWindow") -> Annotation:
    assert window.document is not None
    return next(item for item in window.document.annotations if item.kind is Kind.HIGHLIGHT)


def marked_text(window: "PenfoldWindow") -> str:
    content = window.document_view.content
    assert content is not None
    return content.text_in_areas(0, list(the_mark(window).quads))


def drop_grip(window: "PenfoldWindow", mark: Annotation, handle: Handle) -> tuple[float, float]:
    """The middle of a drop handle of a mark on an upright page, in points of the page."""
    from penfold.document.reshaping import mark_tips
    from penfold.ui.handle_editor import DROP_BODY, DROP_SIZE, DROP_TIPS

    tip_x, tip_y = mark_tips(mark)[handle]
    left, top, right, bottom = DROP_BODY
    across = ((left + right) / 2 - DROP_TIPS[handle][0]) * DROP_SIZE
    down = ((top + bottom) / 2 - DROP_TIPS[handle][1]) * DROP_SIZE
    zoom = window.document_view.zoom
    return tip_x + across / zoom, tip_y + down / zoom


def test_the_end_of_a_mark_covers_more_text_letter_by_letter(mark_window: "PenfoldWindow") -> None:
    from penfold.document.reshaping import mark_handles

    window = mark_window
    original = the_mark(window)
    assert marked_text(window) == "Page 1 line 1"
    editor = start_editing(window, (90, 96))
    end_x, end_y = mark_handles(original)[Handle.END]
    grip_x, grip_y = drop_grip(window, original, Handle.END)
    assert grip_y > end_y  # The drop hangs below the last letter.
    assert editor.handle_at(*widget_point(window, 0, grip_x, grip_y)) is Handle.END
    assert editor.cursor_at(*widget_point(window, 0, grip_x, grip_y)) == "text"
    # Into the second line, just before its "1": the end moves as much as the pointer, wherever the drop is taken.
    drag(window, 0, (grip_x, grip_y), (grip_x + 100 - end_x, grip_y + 116 - end_y))
    press_key(window, Gdk.KEY_Return)
    assert marked_text(window) == "Page 1 line 1 Page"
    assert len(the_mark(window).quads) == 2
    window.activate_action("win.undo", None)
    assert the_mark(window) is original


def test_the_start_of_a_mark_covers_less_text(mark_window: "PenfoldWindow") -> None:
    window = mark_window
    start_editing(window, (90, 96))
    grip_x, grip_y = drop_grip(window, the_mark(window), Handle.START)
    drag(window, 0, (grip_x, grip_y), (grip_x + 40, grip_y))  # Past "Page 1 ".
    press_key(window, Gdk.KEY_Return)
    assert marked_text(window) == "line 1"


def test_the_drops_are_off_the_text(mark_window: "PenfoldWindow") -> None:
    from penfold.document.reshaping import mark_handles

    window = mark_window
    editor = start_editing(window, (90, 96))
    for point in mark_handles(the_mark(window)).values():  # Where the dots were: on the first and last letters.
        assert editor.handle_at(*widget_point(window, 0, *point)) is None


def test_a_press_on_a_mark_does_not_move_it(mark_window: "PenfoldWindow") -> None:
    window = mark_window
    original = the_mark(window)
    start_editing(window, (90, 96))
    drag(window, 0, (100, 96), (150, 200))
    view = window.document_view
    assert view.handle_editor is not None  # Still editing.
    press_key(window, Gdk.KEY_Return)
    assert the_mark(window) is original


def test_a_mark_without_text_under_it_cannot_change(mark_window: "PenfoldWindow") -> None:
    window = mark_window
    document = window.document
    assert document is not None
    empty = new_annotation(Kind.UNDERLINE, 0, (100, 400, 200, 412), RED, "Iban", quads=((100, 400, 200, 412),))
    document.execute(AddAnnotations(document, [empty]))
    process_pending_events()
    view = window.document_view
    view.view_pointer._ask_for_menu(*widget_point(window, 0, 150, 406))
    process_pending_events()
    action = window.lookup_action("reshape-annotation")
    assert action is not None
    assert not action.get_enabled()
    assert window.annotation_editing.menu is not None
    window.annotation_editing.menu.popdown()


def test_move_and_resize_from_the_annotations_panel(panel_window: "PenfoldWindow") -> None:
    """From a row of the panel, the handles show on the page, and the page has the focus for Enter and Esc."""
    window = panel_window
    panel = window.annotations_view
    wait_until(lambda: len(panel.bound_rows()) == 2)
    row = next(row for row in panel.bound_rows() if row.annotation is not None and row.annotation.kind is Kind.TEXT_BOX)
    panel._ask_for_menu(row, 10, 10)
    process_pending_events()
    window.activate_action("win.reshape-annotation", None)
    process_pending_events()
    view = window.document_view
    assert view.handle_editor is not None
    assert view.handle_editor.original is row.annotation
    assert view.has_focus()
    press_key(window, Gdk.KEY_Escape)
    assert view.handle_editor is None


def test_an_image_of_another_program_moves_and_is_resized_keeping_its_proportion(
    window: "PenfoldWindow", tmp_path: Path
) -> None:
    from penfold.document.saving import save
    from penfold.ui.annotation_editing import _reshape_label
    from tests.test_images import BLUE, ORANGE, near, pixel, render, stamp, with_stamps

    path = tmp_path / "image.pdf"
    with_stamps(path, lambda pdf: stamp(pdf, [100, 662, 220, 742]))  # From 100, 100 on the page as shown, 120 by 80.
    assert open_and_wait(window, path)
    assert window.document is not None

    def the_image() -> Annotation:
        assert window.document is not None
        return next(item for item in window.document.annotations if item.kind is Kind.IMAGE)

    original = the_image()
    assert _reshape_label(original) == "_Move and Resize"
    editor = start_editing(window, (160, 140))
    assert editor.handle_at(*widget_point(window, 0, 220, 180)) is Handle.BOTTOM_RIGHT  # At its corners.
    drag(window, 0, (160, 140), (170, 150))
    press_key(window, Gdk.KEY_Return)
    moved = the_image()
    assert moved.moved_as_is  # Its own drawing, moved.
    assert moved.moved_by == pytest.approx((10, 10))
    start_editing(window, (170, 150))
    drag(window, 0, (230, 190), (350, 210))  # Taken furthest across: twice as wide, and as tall as it keeps.
    press_key(window, Gdk.KEY_Return)
    resized = the_image()
    assert resized.managed
    assert resized.rectangle == pytest.approx((110, 110, 350, 270))
    target = tmp_path / "saved.pdf"
    save(window.document.save_plan(target))
    saved = render(target)
    assert near(pixel(saved, 130, 190), BLUE)
    assert near(pixel(saved, 330, 190), ORANGE)  # Its drawing stretched to its new size.


def test_a_callout_moves_with_its_line_when_its_box_or_its_line_is_dragged(callout_window: "PenfoldWindow") -> None:
    window = callout_window
    editor = start_editing(window, (400, 842 - 755))
    assert editor.cursor_at(*widget_point(window, 0, 400, 842 - 755)) == "move"  # In its box.
    assert editor.cursor_at(*widget_point(window, 0, 219, 842 - 727.5)) == "move"  # On its line.
    assert editor.cursor_at(*widget_point(window, 0, 200, 842 - 760)) is None  # Beside its line.
    drag(window, 0, (219, 842 - 727.5), (229, 842 - 707.5))
    press_key(window, Gdk.KEY_Return)
    moved = annotation_of(window, Kind.CALLOUT)
    assert moved.moved_as_is  # Keeping its own drawing.
    assert moved.moved_by == pytest.approx((10, 20))
    assert [value for point in moved.callout for value in point] == pytest.approx([160, 162, 298, 107, 310, 107])


def test_the_tip_and_the_knee_of_a_callout_move_as_one_edit(callout_window: "PenfoldWindow") -> None:
    from penfold.ui.annotation_editing import _reshape_label

    window = callout_window
    original = annotation_of(window, Kind.CALLOUT)
    assert _reshape_label(original) == "_Move and Reshape"
    editor = start_editing(window, (400, 842 - 755))
    tip, knee = (150, 842 - 700), (288, 842 - 755)
    assert editor.handle_at(*widget_point(window, 0, *tip)) is Handle.TIP
    assert editor.handle_at(*widget_point(window, 0, *knee)) is Handle.KNEE
    assert editor.handle_at(*widget_point(window, 0, 500, 842 - 755)) is Handle.RIGHT
    assert editor.cursor_at(*widget_point(window, 0, *tip)) == "crosshair"
    drag(window, 0, tip, (100, 300))
    drag(window, 0, knee, (400, 842 - 800))  # Above the box: the line joins its top.
    press_key(window, Gdk.KEY_Return)
    changed = annotation_of(window, Kind.CALLOUT)
    left, top, right, _bottom = changed.rectangle
    assert changed.managed
    assert [value for point in changed.callout[:2] for value in point] == pytest.approx([100, 300, 400, 42])
    assert changed.callout[2] == pytest.approx(((left + right) / 2, top))
    window.activate_action("win.undo", None)
    assert annotation_of(window, Kind.CALLOUT) is original  # One edit.


def test_a_side_of_a_callout_changes_its_width_and_its_line_follows(callout_window: "PenfoldWindow") -> None:
    window = callout_window
    original = annotation_of(window, Kind.CALLOUT)
    start_editing(window, (400, 842 - 755))
    drag(window, 0, (300, 842 - 755), (380, 842 - 755))  # Narrower from its left side: taller.
    press_key(window, Gdk.KEY_Return)
    changed = annotation_of(window, Kind.CALLOUT)
    left, top, right, bottom = changed.rectangle
    assert (left, right) == pytest.approx((380, 500))
    assert bottom - top == pytest.approx(text_height("Old callout", 120))  # As Penfold draws its text.
    assert changed.callout[:2] == original.callout[:2]  # Its tip and its knee stay; its line joins it where it should.
    assert changed.callout[2] == pytest.approx((left, (top + bottom) / 2))


def text_and_a_highlight(window: "PenfoldWindow", tmp_path: Path) -> Annotation:
    """A PDF with text and links, its first line highlighted: what the last selection started from."""
    from tests.test_page_content import make_text_pdf
    from tests.test_shape_drawing import choose

    assert open_and_wait(window, make_text_pdf(tmp_path / "text.pdf"))
    choose(window, Tool.HIGHLIGHT)
    drag(window, 0, (72, 95), (200, 102))
    process_pending_events()
    (mark,) = made(window)
    return mark


def adjusting_its_ends(window: "PenfoldWindow", mark: Annotation) -> None:
    """Adjust Ends of a mark, chosen in its menu."""
    left, top, right, bottom = mark.rectangle
    right_click(window, (left + right) / 2, PAGE_HEIGHT - (top + bottom) / 2)
    window.activate_action("win.reshape-annotation", None)
    process_pending_events()
    assert window.document_view.handle_editor is not None


def press_shaking(window: "PenfoldWindow", page: int, point: tuple[float, float]) -> None:
    """A click on a point of a page as shown, the hand moving a pixel while the button is down."""
    view = window.document_view
    x, y = widget_point(window, page, *point)
    gesture = FakeDrag(x, y)
    view.view_pointer._on_pressed(None, 1, x, y)  # type: ignore[arg-type]
    view.view_pointer._on_drag_update(gesture, 0, 1)  # type: ignore[arg-type]
    view.view_pointer._on_drag_end(gesture, 0, 1)  # type: ignore[arg-type]
    process_pending_events()


@pytest.mark.parametrize("page", [0, 1])
def test_the_press_that_accepts_adjust_ends_highlights_nothing_else(
    window: "PenfoldWindow", tmp_path: Path, page: int
) -> None:
    """Highlight, Adjust Ends, a click away to accept (on the page or the next): it highlighted from the first mark."""
    mark = text_and_a_highlight(window, tmp_path)
    adjusting_its_ends(window, mark)
    press_shaking(window, page, (300, 600 if page == 0 else 130))
    assert window.document_view.handle_editor is None
    assert [annotation.kind for annotation in made(window)] == [Kind.HIGHLIGHT]
    assert window.document_view.selection is None


def test_a_click_on_a_link_that_accepts_the_handles_does_not_follow_it(window: "PenfoldWindow", tmp_path: Path) -> None:
    from tests.test_shape_drawing import choose

    mark = text_and_a_highlight(window, tmp_path)
    choose(window, Tool.SELECT)
    drag(window, 0, (300, 600), (300, 600))  # A click away from the text: the last press, a click too.
    adjusting_its_ends(window, mark)
    drag(window, 0, (100, 180), (100, 180))  # A click on the link to the second page.
    process_pending_events()
    assert window.document_view.handle_editor is None
    assert window.document_view.current_page == 0
