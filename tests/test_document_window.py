"""A window with a PDF: header, page box, zoom, layouts and protected PDFs."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pikepdf
import pytest
from gi.repository import Gdk

from tests.gtk_helpers import process_pending_events, wait_until, wait_until_stable
from tests.sample_pdfs import make_pdf

if TYPE_CHECKING:
    from gi.repository import Gio, Gtk

    from penfold.application import PenfoldApplication
    from penfold.ui.window import PenfoldWindow


@contextmanager
def shown_window(application: "PenfoldApplication", width: int, height: int) -> Iterator["PenfoldWindow"]:
    """A new window of this size, shown; destroyed afterwards, with any dialogue left on it.

    The size is given before it is shown: once shown, on Windows GTK no longer follows a new default size.
    """
    from penfold.ui.window import PenfoldWindow

    new_window = PenfoldWindow(application)
    new_window.set_default_size(width, height)
    new_window.present()
    try:
        yield new_window
    finally:
        dialog = new_window.get_visible_dialog()
        if dialog is not None:
            dialog.force_close()
        new_window.destroy()
        process_pending_events()


@pytest.fixture
def window(application: "PenfoldApplication") -> Iterator["PenfoldWindow"]:
    with shown_window(application, 900, 700) as new_window:
        yield new_window


@pytest.fixture
def book(tmp_path: Path) -> Path:
    return make_pdf(
        tmp_path / "book.pdf",
        page_count=12,
        title="A Book",
        label_ranges=[(0, pikepdf.Dictionary(S=pikepdf.Name.r)), (2, pikepdf.Dictionary(S=pikepdf.Name.D))],
    )


def open_and_wait(window: "PenfoldWindow", path: Path) -> bool:
    opened = window.document_opening.open_file(path)
    if opened:
        # Wait until the view has its pages and its width no longer changes.
        view = window.document_view
        wait_until(lambda: view.get_width() > 0 and bool(view.page_placement.boxes))
        wait_until_stable(lambda: (window.get_width(), view.get_width(), view.zoom))
    return opened


def action_enabled(window: "PenfoldWindow", name: str) -> bool:
    action = window.lookup_action(name)
    assert action is not None
    return bool(action.get_enabled())


def test_without_a_document_the_document_actions_are_off(window: "PenfoldWindow") -> None:
    assert window.is_empty
    assert window.stack.get_visible_child_name() == "welcome"
    for name in ("zoom-in", "fit-width", "next-page", "continuous", "first-page-alone", "focus-page-entry"):
        assert not action_enabled(window, name), name


def test_opening_shows_the_document_and_its_header(window: "PenfoldWindow", book: Path) -> None:
    assert open_and_wait(window, book)
    assert not window.is_empty
    assert window.stack.get_visible_child_name() == "document"
    assert window.get_title() == "book.pdf — Penfold"
    title = window.document_header.title_widget
    assert (title.get_title(), title.get_subtitle()) == ("A Book", "book.pdf")
    entry = window.document_header.page_entry
    assert (entry.entry.get_text(), entry.position_label.get_label()) == ("i", "(1 of 12)")
    assert not window.document_header.protected_icon.get_visible()
    assert action_enabled(window, "next-page")


def test_without_title_or_labels_the_header_shows_the_file_name(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    title = window.document_header.title_widget
    assert (title.get_title(), title.get_subtitle()) == ("plain.pdf", "")
    assert window.document_header.page_entry.position_label.get_label() == "of 3"


def test_opens_fitted_to_the_width(window: "PenfoldWindow", book: Path) -> None:
    from penfold.ui.document_view import Fit
    from penfold.ui.page_placement import SIDE_MARGIN

    open_and_wait(window, book)
    view = window.document_view
    assert view.fit is Fit.WIDTH
    assert view.zoom == pytest.approx((view.get_width() - 2 * SIDE_MARGIN) / 595)
    assert not window.zoom_controls.fit_width_button.get_visible()
    assert window.zoom_controls.fit_page_button.get_visible()


def test_zoom_steps_and_limits(window: "PenfoldWindow", book: Path) -> None:
    from penfold.ui.document_view import MAX_ZOOM, Fit

    open_and_wait(window, book)
    view = window.document_view
    start = view.zoom
    window.activate_action("win.zoom-in", None)
    assert view.zoom == pytest.approx(start + 0.2)
    assert view.fit is Fit.MANUAL
    assert window.zoom_controls.fit_width_button.get_visible()
    for _ in range(30):
        view.zoom_in()
    assert view.zoom == MAX_ZOOM
    assert not action_enabled(window, "zoom-in")
    window.activate_action("win.fit-width", None)
    assert view.zoom == pytest.approx(start)


def test_page_keys_and_the_page_box_move_through_the_document(window: "PenfoldWindow", book: Path) -> None:
    open_and_wait(window, book)
    view, entry = window.document_view, window.document_header.page_entry
    window.activate_action("win.next-page", None)
    assert view.current_page == 1
    assert entry.entry.get_text() == "ii"
    window.activate_action("win.last-page", None)
    assert view.current_page == 11
    assert entry.position_label.get_label() == "(12 of 12)"
    entry.entry.set_text("3")
    entry.entry.emit("activate")
    assert view.current_page == 4  # the label "3" first, before the page number
    window.activate_action("win.first-page", None)
    assert view.current_page == 0


def test_page_box_puts_back_the_current_page_after_a_wrong_text(window: "PenfoldWindow", book: Path) -> None:
    open_and_wait(window, book)
    entry = window.document_header.page_entry
    entry.entry.set_text("99")
    entry.entry.emit("activate")
    assert entry.entry.get_text() == "i"
    assert window.document_view.current_page == 0


def test_two_pages_one_pair_at_a_time_shows_pairs_fitted_whole(window: "PenfoldWindow", book: Path) -> None:
    from penfold.ui.document_view import Fit

    open_and_wait(window, book)
    view = window.document_view
    window.activate_action("win.continuous", None)
    window.activate_action("win.two-pages", None)
    process_pending_events()
    assert view.two_pages
    assert not view.continuous
    assert view.fit is Fit.PAGE
    assert [box.page for box in view.page_placement.boxes] == [0, 1]
    window.activate_action("win.next-page", None)
    assert [box.page for box in view.page_placement.boxes] == [2, 3]
    window.activate_action("win.continuous", None)
    window.activate_action("win.two-pages", None)
    assert not window.document_view.two_pages
    assert window.document_view.continuous
    assert len(view.page_placement.boxes) == 12


def test_a_pdf_that_denies_something_opens_without_a_notice(window: "PenfoldWindow", tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "locked.pdf", passwords=("owner", ""))
    assert open_and_wait(window, path)
    assert window.get_visible_dialog() is None  # The red lock says it.


def test_a_failed_open_keeps_the_document_shown(window: "PenfoldWindow", book: Path, tmp_path: Path) -> None:
    open_and_wait(window, book)
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a PDF")
    assert not window.document_opening.open_file(broken)
    assert window.document is not None
    assert window.document.file_name == "book.pdf"


def test_a_pdf_that_cannot_be_read_for_a_reason_not_foreseen_says_so(
    window: "PenfoldWindow", book: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gi.repository import Adw

    from tests.test_sources import failing_with

    monkeypatch.setattr("penfold.document.document.read_annotations", failing_with(RuntimeError("unexpected")))
    assert not window.document_opening.open_file(book)
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, Adw.AlertDialog)
    assert dialog.get_heading() == "Could not open “book.pdf”"
    dialog.force_close()
    assert window.document is None


def test_a_pdf_whose_pages_cannot_be_prepared_for_drawing_says_so(
    window: "PenfoldWindow", book: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As when Poppler counts fewer pages than pikepdf: a page tree whose /Count is smaller than its pages."""
    from gi.repository import Adw

    from tests.test_sources import failing_with

    error = AttributeError("'NoneType' object has no attribute 'get_size'")
    monkeypatch.setattr("penfold.rendering.renderer.Renderer._page_sizes", failing_with(error))
    assert not window.document_opening.open_file(book)
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, Adw.AlertDialog)
    assert dialog.get_heading() == "Could not open “book.pdf”"
    dialog.force_close()
    assert window.document is None


def test_a_window_starts_at_the_remembered_size(
    application: "PenfoldApplication", remembered_size: "Gio.Settings"
) -> None:
    from penfold.ui.window import PenfoldWindow

    remembered_size.set_int("window-width", 1000)
    remembered_size.set_int("window-height", 750)
    new_window = PenfoldWindow(application)
    assert new_window.get_default_size() == (1000, 750)  # Before it is shown: on Windows, GTK follows no new size then.
    new_window.destroy()


def test_a_window_remembered_maximized_starts_maximized(
    application: "PenfoldApplication", remembered_size: "Gio.Settings", monkeypatch: pytest.MonkeyPatch
) -> None:
    from penfold.ui.window import PenfoldWindow

    maximized: list[PenfoldWindow] = []

    def maximize(self: PenfoldWindow) -> None:
        maximized.append(self)

    monkeypatch.setattr(PenfoldWindow, "maximize", maximize)
    remembered_size.set_int("window-width", 1000)
    remembered_size.set_int("window-height", 750)
    remembered_size.set_boolean("window-maximized", True)
    new_window = PenfoldWindow(application)
    assert maximized == [new_window]
    assert new_window.get_default_size() == (1000, 750)  # Its size when unmaximized.
    new_window.destroy()


def test_opening_a_pdf_keeps_the_size_of_the_window(
    window: "PenfoldWindow", book: Path, remembered_size: "Gio.Settings"
) -> None:
    remembered_size.set_int("window-width", 1000)
    remembered_size.set_int("window-height", 750)
    open_and_wait(window, book)
    assert window.get_default_size() == (900, 700)


def test_closing_a_window_without_a_document_remembers_its_size(
    window: "PenfoldWindow", remembered_size: "Gio.Settings"
) -> None:
    remembered_size.set_boolean("window-maximized", True)
    window.close()
    process_pending_events()
    assert remembered_size.get_int("window-width") == 900
    assert remembered_size.get_int("window-height") == 700
    assert not remembered_size.get_boolean("window-maximized")


def test_internal_link_puts_its_height_on_the_top_third(window: "PenfoldWindow", book: Path) -> None:
    from penfold.rendering.page_content import InternalTarget, Link

    open_and_wait(window, book)
    view = window.document_view
    view.view_pointer.follow_link(Link((0, 0, 10, 10), InternalTarget(6, 400)))
    assert view.current_page == 6
    box = next(box for box in view.page_placement.boxes if box.page == 6)
    vadjustment = view.vadjustment
    assert vadjustment is not None
    assert box.y + 400 * view.zoom - vadjustment.get_value() == pytest.approx(view.get_height() / 3)


def test_link_without_height_goes_to_the_start_of_the_page(window: "PenfoldWindow", book: Path) -> None:
    from penfold.rendering.page_content import InternalTarget, Link
    from penfold.ui.document_view import TOP_MARGIN

    open_and_wait(window, book)
    view = window.document_view
    view.view_pointer.follow_link(Link((0, 0, 10, 10), InternalTarget(3)))
    box = next(box for box in view.page_placement.boxes if box.page == 3)
    assert view.vadjustment is not None
    assert view.vadjustment.get_value() == pytest.approx(box.y - TOP_MARGIN)


def test_pages_are_drawn_pixel_for_pixel(window: "PenfoldWindow", tmp_path: Path) -> None:
    """Sharp text: what the screen shows is the renderer's tile unchanged, even between two pixels of scroll."""
    from gi.repository import Gdk, Gsk, Gtk

    from penfold.rendering.renderer import round_scale
    from tests.test_page_content import make_text_pdf

    open_and_wait(window, make_text_pdf(tmp_path / "text.pdf"))
    view = window.document_view
    assert view.vadjustment is not None
    assert view.hadjustment is not None
    # A zoom with more decimals than the tiles' scale keeps, and a scroll position between two pixels.
    view.zoom_around(1.2345678, None)
    view.vadjustment.set_value(43.4)
    renderer = view.renderer
    assert renderer is not None
    scale = round_scale(view.zoom * view.view_drawing._device_scale())
    view.queue_draw()
    wait_until(lambda: any(key.source == 0 and key.scale == scale for key in renderer._cache))
    view.queue_draw()

    def draw_view() -> "Gsk.RenderNode | None":
        snapshot = Gtk.Snapshot()
        Gtk.WidgetPaintable.new(view).snapshot(snapshot, view.get_width(), view.get_height())
        return snapshot.to_node()

    wait_until(lambda: draw_view() is not None)
    node = draw_view()
    gsk_renderer = window.get_renderer()
    assert node is not None
    assert gsk_renderer is not None
    screen = gsk_renderer.render_texture(node, None)
    tile = next(texture for key, texture in renderer._cache.items() if key.source == 0 and key.scale == scale)
    screen_bytes, screen_stride = Gdk.TextureDownloader.new(screen).download_bytes()
    tile_bytes, tile_stride = Gdk.TextureDownloader.new(tile).download_bytes()
    screen_data, tile_data = screen_bytes.get_data(), tile_bytes.get_data()
    assert screen_data is not None
    assert tile_data is not None
    box = view.page_placement.boxes[0]
    left, top = round(box.x - view.hadjustment.get_value()), round(box.y - view.vadjustment.get_value())
    for tile_y in range(60, 140, 3):  # the two lines of text, about 100 and 120 points from the top
        for tile_x in range(60, 300, 3):
            screen_offset = (top + tile_y) * screen_stride + (left + tile_x) * 4
            tile_offset = tile_y * tile_stride + tile_x * 4
            assert screen_data[screen_offset : screen_offset + 3] == tile_data[tile_offset : tile_offset + 3]


def test_control_wheel_zooms_around_the_pointer(window: "PenfoldWindow", book: Path) -> None:
    from penfold.ui.document_view import Fit

    open_and_wait(window, book)
    view = window.document_view
    pointer = (300.0, 200.0)
    before = view.view_pointer.page_point(*pointer)
    start = view.zoom
    view.zoom_around(start * 1.1, pointer)
    assert view.zoom == pytest.approx(start * 1.1)
    assert view.fit is Fit.MANUAL
    after = view.view_pointer.page_point(*pointer)
    assert before is not None
    assert after is not None
    assert after.page == before.page
    assert after.x == pytest.approx(before.x, abs=0.5)
    assert after.y == pytest.approx(before.y, abs=0.5)


def test_a_menu_opened_on_a_zoomed_page_leaves_it_where_it_was(window: "PenfoldWindow", book: Path) -> None:
    """A menu opened on the view has GTK place the view again, as wide: it is not centred again."""
    from gi.repository import Gio

    from penfold.ui.context_menu import show_context_menu

    open_and_wait(window, book)
    view = window.document_view
    for _ in range(4):
        view.zoom_in()
    process_pending_events()
    assert view.hadjustment is not None
    assert view.hadjustment.get_upper() > view.get_width()  # Wider than the viewer: centred, at first.
    view.hadjustment.set_value(0)  # Scrolled to its left edge.
    model = Gio.Menu()
    model.append("Copy", "win.copy")
    menu = show_context_menu(model, view, (100.0, 100.0))
    process_pending_events()
    assert view.hadjustment.get_value() == 0
    menu.popdown()
    process_pending_events()


def test_page_down_in_a_zoomed_pair_moves_inside_it_first(window: "PenfoldWindow", book: Path) -> None:
    open_and_wait(window, book)
    view = window.document_view
    window.activate_action("win.continuous", None)
    window.activate_action("win.two-pages", None)
    for _ in range(3):
        view.zoom_in()
    assert view.vadjustment is not None
    view.vadjustment.set_value(0)
    window.activate_action("win.next-page", None)
    assert [box.page for box in view.page_placement.boxes] == [0, 1]
    assert view.vadjustment.get_value() > 0
    view.vadjustment.set_value(view.vadjustment.get_upper())
    window.activate_action("win.next-page", None)
    assert [box.page for box in view.page_placement.boxes] == [2, 3]


def zoomed_one_at_a_time(window: "PenfoldWindow", book: Path) -> "Gtk.Adjustment":
    """One page at a time, zoomed so that a page is taller than the viewer; its scrollbar."""
    open_and_wait(window, book)
    view = window.document_view
    window.activate_action("win.continuous", None)
    for _ in range(3):
        view.zoom_in()
    assert view.vadjustment is not None
    assert view.vadjustment.get_upper() > view.vadjustment.get_page_size()
    return view.vadjustment


def test_from_the_end_of_a_page_the_next_one_is_seen_from_its_top(window: "PenfoldWindow", book: Path) -> None:
    adjustment = zoomed_one_at_a_time(window, book)
    view = window.document_view
    adjustment.set_value(adjustment.get_upper())
    window.activate_action("win.next-page", None)
    assert view.current_page == 1
    assert adjustment.get_value() == adjustment.get_lower()
    adjustment.set_value(adjustment.get_upper())
    assert view.view_pointer._change_at_edge(adjustment, 1.0)  # the wheel down at the end
    assert view.current_page == 2
    assert adjustment.get_value() == adjustment.get_lower()


def test_from_the_top_of_a_page_the_previous_one_is_seen_from_its_end(window: "PenfoldWindow", book: Path) -> None:
    adjustment = zoomed_one_at_a_time(window, book)
    view = window.document_view
    view.go_to(2)
    assert adjustment.get_value() == adjustment.get_lower()
    window.activate_action("win.previous-page", None)
    assert view.current_page == 1
    assert adjustment.get_value() == adjustment.get_upper() - adjustment.get_page_size()
    adjustment.set_value(adjustment.get_lower())
    assert view.view_pointer._change_at_edge(adjustment, -1.0)  # the wheel up at the top
    assert view.current_page == 0
    assert adjustment.get_value() == adjustment.get_upper() - adjustment.get_page_size()
    adjustment.set_value(adjustment.get_lower())
    window.activate_action("win.previous-page", None)  # before the first page, nothing moves
    assert (view.current_page, adjustment.get_value()) == (0, adjustment.get_lower())


def scrolled(window: "PenfoldWindow", steps: list[float], unit: Gdk.ScrollUnit = Gdk.ScrollUnit.WHEEL) -> bool:
    """The wheel turned over the view, step by step; or a touchpad moved, told in pixels (Gdk.ScrollUnit.SURFACE).

    Return whether the view took every step, so that none went on to scroll it.
    """
    wheel = SimpleNamespace(get_unit=lambda: unit, get_current_event_state=lambda: Gdk.ModifierType(0))
    taken: list[bool] = []
    for step in steps:
        taken.append(window.document_view.view_pointer._on_scroll(wheel, 0, step))  # type: ignore[arg-type]
        process_pending_events()
    return all(taken)


def one_page_at_a_time(window: "PenfoldWindow", book: Path) -> None:
    """The book shown one page at a time, the whole page seen."""
    open_and_wait(window, book)
    window.activate_action("win.continuous", None)
    process_pending_events()
    assert not window.document_view.continuous


def test_one_page_at_a_time_small_steps_of_the_wheel_turn_a_page_once_they_make_a_whole_one(
    window: "PenfoldWindow", book: Path
) -> None:
    """A touchpad sends many small steps: each turned a whole page, and one short swipe went through the book."""
    one_page_at_a_time(window, book)
    view = window.document_view
    scrolled(window, [0.25] * 3)
    assert view.current_page == 0
    scrolled(window, [0.25])
    assert view.current_page == 1
    scrolled(window, [-0.25] * 4)
    assert view.current_page == 0


def test_one_page_at_a_time_a_touchpad_turns_a_page_as_far_as_a_step_of_the_wheel_scrolls(
    window: "PenfoldWindow", book: Path
) -> None:
    """In pixels, it turns a page for as many as GTK's scrolled windows scroll for a step of the wheel."""
    one_page_at_a_time(window, book)
    view = window.document_view
    assert view.vadjustment is not None
    step = view.vadjustment.get_page_size() ** (2 / 3)
    scrolled(window, [step / 4] * 3, Gdk.ScrollUnit.SURFACE)
    assert view.current_page == 0
    scrolled(window, [step / 4], Gdk.ScrollUnit.SURFACE)
    assert view.current_page == 1


def test_one_page_at_a_time_scrolling_inside_a_page_forgets_the_steps_turned_at_its_end(
    window: "PenfoldWindow", book: Path
) -> None:
    adjustment = zoomed_one_at_a_time(window, book)
    view = window.document_view
    adjustment.set_value(adjustment.get_upper())
    scrolled(window, [0.5])  # At the end: half a step.
    adjustment.set_value(adjustment.get_lower())
    scrolled(window, [0.5])  # At the top, the wheel down scrolls inside the page.
    adjustment.set_value(adjustment.get_upper())
    scrolled(window, [0.5])
    assert view.current_page == 0
    scrolled(window, [0.5])
    assert view.current_page == 1


def test_one_page_at_a_time_a_height_asked_is_shown_on_another_page(window: "PenfoldWindow", book: Path) -> None:
    """A bookmark, a link or a search result on another page shows its height, not where the old page was."""
    adjustment = zoomed_one_at_a_time(window, book)
    view = window.document_view
    adjustment.set_value(adjustment.get_upper())
    view.go_to(3, 500.0)
    box = view.page_placement.box(3)
    assert box is not None
    assert adjustment.get_value() == pytest.approx(box.y + 500.0 * view.zoom - view.get_height() / 3)
    page, height = view.reading_point()
    assert page == 3
    assert height == pytest.approx(500.0)


def test_entering_the_page_box_selects_the_page(window: "PenfoldWindow", book: Path) -> None:
    open_and_wait(window, book)
    entry = window.document_header.page_entry.entry
    entry.grab_focus_without_selecting()
    process_pending_events()
    assert entry.get_selection_bounds() == (0, len(entry.get_text()))  # typing replaces the page shown


def test_edited_pages_are_shown_in_their_new_order_and_turn(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.document.commands.pages import DeletePages, MovePages, RotatePages

    assert open_and_wait(window, make_pdf(tmp_path / "three.pdf", page_count=3))
    document, renderer = window.document, window.renderer
    assert document is not None
    assert renderer is not None
    document.execute(RotatePages(document, [2], 90))
    document.execute(MovePages(document, [2], 0))
    document.execute(DeletePages(document, [1]))
    assert renderer.page_sizes == [(842, 595), (595, 842)]
    assert [box.page for box in window.document_view.page_placement.boxes] == [0, 1]
    assert window.pages_view.pages.get_n_items() == 2
    assert renderer.tile_key(0, 1.0).source == 2
    document.undo()
    assert window.pages_view.pages.get_n_items() == 3
    assert window.document_view.page_count == 3


def test_undo_and_redo_are_on_only_when_there_is_something_to_do(window: "PenfoldWindow", book: Path) -> None:
    from penfold.document.commands.pages import RotatePages

    assert not action_enabled(window, "undo")
    assert open_and_wait(window, book)
    document = window.document
    assert document is not None
    assert (action_enabled(window, "undo"), action_enabled(window, "redo")) == (False, False)
    document.execute(RotatePages(document, [0], 90))
    assert (action_enabled(window, "undo"), action_enabled(window, "redo")) == (True, False)
    window.document_view.grab_focus()
    window.activate_action("win.undo", None)
    assert document.pages[0].rotation == 0
    assert (action_enabled(window, "undo"), action_enabled(window, "redo")) == (False, True)
    window.activate_action("win.redo", None)
    assert document.pages[0].rotation == 90


def test_undo_while_typing_undoes_the_text(window: "PenfoldWindow", book: Path) -> None:
    from penfold.document.commands.pages import RotatePages

    assert open_and_wait(window, book)
    document = window.document
    assert document is not None
    document.execute(RotatePages(document, [0], 90))
    window.activate_action("win.find", None)
    window.sidebar_control.search_view.entry.set_text("abc")
    process_pending_events()
    window.activate_action("win.undo", None)
    assert document.pages[0].rotation == 90


def test_an_annotation_made_is_painted_on_its_page_and_undo_takes_it_away(window: "PenfoldWindow", book: Path) -> None:
    from gi.repository import Gdk, Gsk, Gtk

    from penfold.document.annotations import Kind, Style, new_annotation
    from penfold.document.commands.annotations import AddAnnotations
    from penfold.rendering.renderer import round_scale

    open_and_wait(window, book)
    view = window.document_view
    document = window.document
    assert document is not None
    assert view.hadjustment is not None
    assert view.vadjustment is not None

    def draw_view() -> "Gsk.RenderNode | None":
        snapshot = Gtk.Snapshot()
        Gtk.WidgetPaintable.new(view).snapshot(snapshot, view.get_width(), view.get_height())
        return snapshot.to_node()

    def pixel_at(x_points: float, y_points: float) -> bytes:
        """The colour on the screen at a point of the first page."""
        wait_until(lambda: draw_view() is not None)
        node = draw_view()
        gsk_renderer = window.get_renderer()
        assert node is not None
        assert gsk_renderer is not None
        downloader = Gdk.TextureDownloader.new(gsk_renderer.render_texture(node, None))
        downloader.set_format(Gdk.MemoryFormat.R8G8B8)
        data, stride = downloader.download_bytes()
        pixels = data.get_data()
        assert pixels is not None
        box = view.page_placement.boxes[0]
        x = round(box.x - view.hadjustment.get_value() + x_points * view.zoom)
        y = round(box.y - view.vadjustment.get_value() + y_points * view.zoom)
        return bytes(pixels[y * stride + x * 3 : y * stride + x * 3 + 3])

    # A highlight tints the page drawn under it: wait until the page is drawn at this zoom.
    renderer = view.renderer
    assert renderer is not None
    scale = round_scale(view.zoom * view.view_drawing._device_scale())
    view.queue_draw()
    wait_until(lambda: any(key.source == 0 and key.scale == scale for key in renderer._cache))
    blue = (0.6, 0.757, 0.945)
    highlight = new_annotation(Kind.HIGHLIGHT, 0, (40, 40, 200, 80), blue, "Alex", quads=((40, 40, 200, 80),))
    before = pixel_at(120, 60)
    document.execute(AddAnnotations(document, [highlight]))
    painted = pixel_at(120, 60)
    assert painted != before
    assert tuple(painted) == pytest.approx((178, 209, 245), abs=2)  # Blue, multiplied over the white page at 75 %.
    document.undo()
    assert pixel_at(120, 60) == before
    # A highlighter of another program, changed in Penfold, tints the page too: in its rectangle, or in its strokes.
    area = new_annotation(Kind.RECTANGLE, 0, (40, 100, 200, 140), blue, "Alex", style=Style(line_width=0.0))
    stroke = ((40.0, 160.0), (200.0, 160.0))
    marker = new_annotation(
        Kind.FREEHAND, 0, (34, 154, 206, 166), blue, "Alex", strokes=(stroke,), style=Style(line_width=12.0)
    )
    document.execute(AddAnnotations(document, [replace(area, highlighter=True), replace(marker, highlighter=True)]))
    assert tuple(pixel_at(120, 120)) == pytest.approx((153, 193, 241), abs=2)  # Blue, multiplied over white.
    assert tuple(pixel_at(120, 163)) == pytest.approx((153, 193, 241), abs=2)  # Inside its line, 12 points wide.
    assert pixel_at(120, 170) == before  # Past it.
