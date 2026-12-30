"""Selecting an area of a page by dragging, and copying its text or its picture, or saving it."""

import io
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from gi.repository import Gdk, Gio, GLib, Gtk
from PIL import Image

from penfold.document.commands.pages import RotatePages
from penfold.errors import FileInUseError, SaveError
from penfold.ui.annotation_toolbar import Tool
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import make_pdf, make_pdf_with_permissions
from tests.test_document_window import action_enabled, open_and_wait, window
from tests.test_forms import build_form
from tests.test_page_content import make_text_pdf
from tests.test_shape_drawing import FakeDrag, choose, drag, made, widget_point

if TYPE_CHECKING:
    from penfold.ui.area_drawing import SelectedArea
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]
# Around the first line of a page of make_text_pdf, which are 20 points apart; and a place without text.
FIRST_LINE = ((60.0, 85.0), (400.0, 106.0))
NO_TEXT = ((100.0, 300.0), (244.0, 372.0))
KEYVAL_ESCAPE = (Gdk.KEY_Escape, 0, Gdk.ModifierType(0))


class Press(FakeDrag):
    """A press on the view, with the keys held, as a Gtk.GestureDrag tells it."""

    def __init__(self, x: float, y: float, keys: Gdk.ModifierType = Gdk.ModifierType(0)) -> None:  # noqa: B008
        super().__init__(x, y)
        self.keys = keys
        self.state: Gtk.EventSequenceState | None = None

    def get_current_event_state(self) -> Gdk.ModifierType:
        return self.keys

    def set_state(self, state: Gtk.EventSequenceState) -> None:
        self.state = state


@pytest.fixture
def text_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    assert open_and_wait(window, make_text_pdf(tmp_path / "report.pdf"))
    return window


def select(
    window: "PenfoldWindow",
    start: tuple[float, float],
    end: tuple[float, float],
    *,
    page: int = 0,
    keys: Gdk.ModifierType = Gdk.ModifierType(0),  # noqa: B008
) -> bool:
    """Drag from a point of a page as shown to another; return whether an area took the press."""
    drawer = window.document_view.area_drawer
    (start_x, start_y), (end_x, end_y) = widget_point(window, page, *start), widget_point(window, page, *end)
    press: Any = Press(start_x, start_y, keys)
    drawer._on_drag_begin(press, start_x, start_y)
    if press.state is not Gtk.EventSequenceState.CLAIMED:
        assert press.state is Gtk.EventSequenceState.DENIED
        return False
    drawer._on_drag_update(press, (end_x - start_x) / 2, (end_y - start_y) / 2)
    assert is_drawing(window)
    drawer._on_drag_end(press, end_x - start_x, end_y - start_y)
    assert not is_drawing(window)
    return True


def is_drawing(window: "PenfoldWindow") -> bool:
    return window.document_view.area_drawer.is_drawing


def form_answers(window: "PenfoldWindow") -> bool:
    return window.document_view._form_layer.active


def tool_chosen(window: "PenfoldWindow") -> bool:
    action = window.lookup_action("select-area")
    assert action is not None
    state = action.get_state()
    assert state is not None
    assert state.get_boolean() is window.document_view.area_drawer.chosen
    return state.get_boolean()


def choose_area_tool(window: "PenfoldWindow") -> None:
    window.activate_action("win.select-area", None)
    assert tool_chosen(window)


def shown_area(window: "PenfoldWindow") -> "SelectedArea | None":
    return window.document_view.area_drawer.area


def area_of(window: "PenfoldWindow") -> "SelectedArea":
    area = shown_area(window)
    assert area is not None
    return area


def pick(window: "PenfoldWindow", action: str) -> None:
    """Choose an item of the menu open, as a click does: the menu closes, and the action runs."""
    menu = window.area_selecting.menu
    assert menu is not None
    menu.popdown()
    window.activate_action(f"win.{action}", None)
    wait_until(lambda: window.area_selecting.menu is None)


def clipboard_text(window: "PenfoldWindow") -> str:
    return pasted(window, "text/plain;charset=utf-8").decode()


def empty_clipboard(window: "PenfoldWindow") -> None:
    window.document_view.get_clipboard().set_content(None)


def pasted(window: "PenfoldWindow", mime_type: str) -> bytes:
    """What the clipboard gives, as another program gets it, in a format."""
    clipboard = window.document_view.get_clipboard()
    received: list[bytes] = []

    def on_read(_clipboard: Gdk.Clipboard, result: Gio.AsyncResult) -> None:
        stream, _mime_type = clipboard.read_finish(result)
        assert stream is not None
        target = Gio.MemoryOutputStream.new_resizable()

        def on_spliced(_target: Gio.OutputStream, spliced: Gio.AsyncResult) -> None:
            target.splice_finish(spliced)
            received.append(target.steal_as_bytes().get_data() or b"")

        flags = Gio.OutputStreamSpliceFlags.CLOSE_SOURCE | Gio.OutputStreamSpliceFlags.CLOSE_TARGET
        target.splice_async(stream, flags, GLib.PRIORITY_DEFAULT, None, on_spliced)

    clipboard.read_async([mime_type], GLib.PRIORITY_DEFAULT, None, on_read)
    wait_until(lambda: bool(received))
    return received[0]


def test_the_tool_is_for_once_and_copies_the_text(text_window: "PenfoldWindow") -> None:
    window = text_window
    choose_area_tool(window)
    assert select(window, *FIRST_LINE)
    assert area_of(window).rectangle == pytest.approx((60, 85, 400, 106), abs=0.5)
    assert tool_chosen(window)  # The rectangle and the tool stay while the menu is open.
    assert action_enabled(window, "copy-area-text")
    pick(window, "copy-area-text")
    assert clipboard_text(window) == "Page 1 line 1"
    assert shown_area(window) is None
    assert not tool_chosen(window)


def test_with_alt_no_tool_is_needed(text_window: "PenfoldWindow") -> None:
    window = text_window
    assert not select(window, *FIRST_LINE)  # Without Alt nor the tool, the drag is for the text.
    assert not select(window, *FIRST_LINE, keys=Gdk.ModifierType.SHIFT_MASK)
    assert select(window, *FIRST_LINE, keys=Gdk.ModifierType.ALT_MASK)
    assert not tool_chosen(window)
    pick(window, "copy-area-text")
    assert clipboard_text(window) == "Page 1 line 1"
    assert shown_area(window) is None


def test_the_rectangle_stays_on_its_page(text_window: "PenfoldWindow") -> None:
    window = text_window
    choose_area_tool(window)
    assert select(window, (500, 800), (700, 1000))
    area = area_of(window)
    assert area.page.source == 0
    assert area.rectangle == pytest.approx((500, 800, 595, 842), abs=0.5)
    # The menu opens where the rectangle ends, not off the page.
    assert area.end == pytest.approx(widget_point(window, 0, 595, 842), abs=1)


def test_the_mouse_taken_forgets_only_a_rectangle_half_drawn(text_window: "PenfoldWindow") -> None:
    window = text_window
    drawer = window.document_view.area_drawer
    assert select(window, *FIRST_LINE, keys=Gdk.ModifierType.ALT_MASK)
    drawer._gesture.emit("cancel", None)  # As GTK does when the menu opens.
    assert shown_area(window) is not None
    pick(window, "copy-area-text")
    x, y = widget_point(window, 0, 100, 100)
    assert drawer.press(x, y)
    drawer.drag(x + 50, y + 50)
    drawer._gesture.emit("cancel", None)
    assert shown_area(window) is None
    assert not is_drawing(window)


def test_a_click_selects_nothing_and_the_tool_stays(text_window: "PenfoldWindow") -> None:
    window = text_window
    choose_area_tool(window)
    assert select(window, (100, 300), (101, 301))
    assert select(window, (100, 300), (300, 300.5))  # Nor a line.
    assert window.area_selecting.menu is None
    assert shown_area(window) is None
    assert tool_chosen(window)


def test_without_text_only_the_image_can_be_copied(text_window: "PenfoldWindow") -> None:
    window = text_window
    empty_clipboard(window)
    choose_area_tool(window)
    assert select(window, *NO_TEXT)
    assert not action_enabled(window, "copy-area-text")
    assert action_enabled(window, "copy-area-image")
    pick(window, "copy-area-image")
    wait_until(lambda: window.document_view.get_clipboard().get_content() is not None)
    # As it is, with its resolution, and in another format for the programs that do not take it.
    picture = Image.open(io.BytesIO(pasted(window, "image/png")))
    assert picture.size == pytest.approx((600, 300), abs=3)
    assert picture.info["dpi"] == pytest.approx((300, 300), abs=0.01)
    drawn = Image.open(io.BytesIO(pasted(window, "image/bmp")))
    assert drawn.size == picture.size
    assert drawn.info["dpi"] == pytest.approx((300, 300), abs=0.01)


def test_every_format_the_image_is_offered_in_can_be_written(text_window: "PenfoldWindow") -> None:
    """One that cannot, as an icon of more than 256 pixels, makes GTK crash on Windows when Penfold quits."""
    window = text_window
    empty_clipboard(window)
    choose_area_tool(window)
    assert select(window, *NO_TEXT)
    pick(window, "copy-area-image")
    clipboard = window.document_view.get_clipboard()
    wait_until(lambda: clipboard.get_content() is not None)
    content = clipboard.get_content()
    assert content is not None
    offered = content.ref_storable_formats().union_serialize_mime_types().get_mime_types()
    assert offered == ["image/png", "image/bmp"]
    for mime_type in offered:
        assert pasted(window, mime_type), mime_type


def test_closing_the_menu_leaves_the_tool(text_window: "PenfoldWindow") -> None:
    window = text_window
    empty_clipboard(window)
    choose_area_tool(window)
    assert select(window, *FIRST_LINE)
    menu = window.area_selecting.menu
    assert menu is not None
    menu.popdown()  # With Esc, or a click away from it.
    wait_until(lambda: not tool_chosen(window))
    assert shown_area(window) is None
    assert window.document_view.get_clipboard().get_content() is None


def test_escape_leaves_the_tool_and_a_rectangle_being_drawn(text_window: "PenfoldWindow") -> None:
    window = text_window
    choose_area_tool(window)
    window.sidebar.show_view("bookmarks")
    assert window.sidebar_control._on_key_pressed(None, *KEYVAL_ESCAPE)  # type: ignore[arg-type]
    assert not tool_chosen(window)
    drawer = window.document_view.area_drawer
    x, y = widget_point(window, 0, 100, 100)
    assert drawer.press(x, y)
    drawer.drag(x + 50, y + 50)
    assert shown_area(window) is not None
    assert window.sidebar_control._on_key_pressed(None, *KEYVAL_ESCAPE)  # type: ignore[arg-type]
    drawer.drag(x + 80, y + 80)  # The rest of that drag does nothing.
    drawer.release(x + 80, y + 80)
    assert shown_area(window) is None
    assert window.area_selecting.menu is None
    assert not window.sidebar_control._on_key_pressed(None, *KEYVAL_ESCAPE)  # type: ignore[arg-type]


def test_the_annotation_tool_chosen_comes_back(text_window: "PenfoldWindow") -> None:
    window = text_window
    choose(window, Tool.RECTANGLE)
    choose_area_tool(window)
    assert window.annotating.tool is Tool.RECTANGLE
    assert select(window, *FIRST_LINE)
    pick(window, "copy-area-text")
    drag(window, 0, (300, 200), (100, 150))
    assert len(made(window)) == 1  # Only of this drag.
    # Choosing an annotation tool leaves this one, even the one that is chosen already.
    choose_area_tool(window)
    choose(window, Tool.RECTANGLE)
    assert not tool_chosen(window)


def test_the_form_does_not_answer_while_the_tool_is_chosen(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, build_form(tmp_path / "form.pdf"))
    assert form_answers(window)
    choose_area_tool(window)
    assert not form_answers(window)
    window.area_selecting.leave()
    assert form_answers(window)
    choose(window, Tool.RECTANGLE)
    choose_area_tool(window)
    window.area_selecting.leave()
    assert not form_answers(window)  # As with any annotation tool.


def test_it_first_accepts_what_is_being_edited(text_window: "PenfoldWindow") -> None:
    window = text_window
    choose(window, Tool.TEXT_BOX)
    drag(window, 0, (100, 300), (300, 340))
    editor = window.document_view.text_editor
    assert editor is not None
    editor.text_view.get_buffer().set_text("Kept")
    assert select(window, *FIRST_LINE, keys=Gdk.ModifierType.ALT_MASK)
    assert window.document_view.text_editor is None
    assert [annotation.text for annotation in made(window)] == ["Kept"]


def test_on_a_turned_page_it_takes_what_is_seen(text_window: "PenfoldWindow") -> None:
    window = text_window
    assert window.document is not None
    window.document.execute(RotatePages(window.document, [0], 90))
    # Turned clockwise, the lines go down the page, from its right.
    assert select(window, (842 - 106, 60), (842 - 85, 400), keys=Gdk.ModifierType.ALT_MASK)
    pick(window, "copy-area-text")
    assert clipboard_text(window) == "Page 1 line 1"


def test_a_pdf_that_may_not_be_copied_has_it_grey_and_alt_does_nothing(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert not action_enabled(window, "select-area")  # Without a document.
    assert open_and_wait(window, make_pdf_with_permissions(tmp_path / "locked.pdf", "print_lowres"))
    document = window.document
    assert document is not None
    document.respect_permissions(True)
    assert not action_enabled(window, "select-area")
    assert not select(window, *NO_TEXT, keys=Gdk.ModifierType.ALT_MASK)
    document.respect_permissions(False)
    assert action_enabled(window, "select-area")
    choose_area_tool(window)
    document.respect_permissions(True)  # Turned on again in Preferences: the tool goes.
    assert not tool_chosen(window)


def test_the_slides_take_every_click(text_window: "PenfoldWindow") -> None:
    window = text_window
    choose_area_tool(window)
    window.document_view.set_presenting(True)
    assert not select(window, *FIRST_LINE)
    window.document_view.set_presenting(False)


def test_the_menu_goes_with_its_document(text_window: "PenfoldWindow", tmp_path: Path) -> None:
    window = text_window
    empty_clipboard(window)
    assert select(window, *FIRST_LINE, keys=Gdk.ModifierType.ALT_MASK)
    window.document_opening.open_chosen(make_text_pdf(tmp_path / "other.pdf"))
    wait_until(lambda: window.document is not None and window.document.path.name == "other.pdf")
    window.activate_action("win.copy-area-text", None)
    wait_until(lambda: window.area_selecting.menu is None)
    assert shown_area(window) is None
    assert window.document_view.get_clipboard().get_content() is None


def test_a_document_starts_without_it(text_window: "PenfoldWindow", tmp_path: Path) -> None:
    window = text_window
    choose_area_tool(window)
    assert open_and_wait(window, make_pdf(tmp_path / "other.pdf"))
    assert not tool_chosen(window)
    assert action_enabled(window, "select-area")


class FakeSaveDialog:
    """A file chooser that answers with a file, or cancelled."""

    opened: "FakeSaveDialog | None" = None

    def __init__(self, title: str, initial_file: Gio.File) -> None:
        self.title, self.proposed = title, Path(initial_file.get_path() or "")
        self.answer: Path | None = None
        FakeSaveDialog.opened = self

    def save(self, _window: object, _cancellable: object, callback: Callable[..., None]) -> None:
        self.callback = callback

    def save_finish(self, _result: object) -> Gio.File:
        if self.answer is None:
            raise GLib.Error("Dismissed by user")
        return Gio.File.new_for_path(str(self.answer))

    def choose(self, path: Path | None) -> None:
        self.answer = path
        self.callback(self, None)
        process_pending_events()


@pytest.fixture
def saving_window(text_window: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch) -> "PenfoldWindow":
    """A window with the file chooser open to save the picture of an area."""
    monkeypatch.setattr("penfold.ui.area_selecting.png_file_dialog", FakeSaveDialog)
    choose_area_tool(text_window)
    assert select(text_window, *NO_TEXT)
    pick(text_window, "save-area-image")
    return text_window


def test_it_is_saved_as_an_image(
    saving_window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = saving_window
    toasts: list[tuple[str | None, bool]] = []
    monkeypatch.setattr(
        window.toast_overlay, "add_toast", lambda toast: toasts.append((toast.get_title(), toast.get_use_markup()))
    )
    dialog = FakeSaveDialog.opened
    assert dialog is not None
    assert (dialog.title, dialog.proposed) == ("Save as Image", tmp_path / "report_image.png")
    # The rectangle is gone while the file is chosen.
    assert shown_area(window) is None
    target = tmp_path / "a & b.png"
    dialog.choose(target)
    assert not window.document_saving.may_close  # Closing the window waits for it.
    wait_until(lambda: bool(toasts))
    assert toasts == [("Image saved as “a & b.png”", False)]
    with Image.open(target) as picture:
        assert picture.size == pytest.approx((600, 300), abs=3)
    wait_until(lambda: window.document_saving.may_close)
    assert [path.name for path in tmp_path.iterdir() if path.suffix in {".part", ".png"}] == ["a & b.png"]


def test_cancelling_saves_nothing(saving_window: "PenfoldWindow", tmp_path: Path) -> None:
    assert FakeSaveDialog.opened is not None
    FakeSaveDialog.opened.choose(None)
    assert saving_window.document_saving.may_close
    assert not list(tmp_path.glob("*.png"))


@pytest.mark.parametrize("error", [SaveError("x"), FileInUseError("x"), MemoryError()])
def test_what_goes_wrong_is_told(
    saving_window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    window = saving_window
    told: list[tuple[str, ...]] = []
    monkeypatch.setattr(window, "show_message", lambda *message: told.append(message))

    def fail(*_arguments: object) -> bytes:
        raise error

    monkeypatch.setattr("penfold.ui.area_selecting.area_picture", fail)
    assert FakeSaveDialog.opened is not None
    FakeSaveDialog.opened.choose(tmp_path / "area.png")
    wait_until(lambda: bool(told))
    body = "Another program has it open. Close it in that program and save again."
    assert told == [("Could not save the file", body if isinstance(error, FileInUseError) else "")]
    assert not (tmp_path / "area.png").exists()
    # Copied, with a message of its own.
    told.clear()
    empty_clipboard(window)
    assert select(window, *NO_TEXT, keys=Gdk.ModifierType.ALT_MASK)
    pick(window, "copy-area-image")
    wait_until(lambda: bool(told))
    assert told == [("Could not copy the image",)]
    assert window.document_view.get_clipboard().get_content() is None


def test_the_cursor_says_that_an_area_is_selected(
    text_window: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch
) -> None:
    window = text_window
    view = window.document_view
    cursors: list[str | None] = []
    monkeypatch.setattr(view, "set_cursor_from_name", cursors.append)
    point = widget_point(window, 0, 150, 130)  # On a link.
    view.view_pointer.position = point
    choose_area_tool(window)
    assert cursors[-1] == "crosshair"
    window.area_selecting.leave()
    assert cursors[-1] == "pointer"
