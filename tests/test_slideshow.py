"""Present as Slides: the pages alone on black, filling the screen, turned with the keys, a click or the wheel."""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gdk

from tests.gtk_helpers import process_pending_events, wait_until_stable
from tests.sample_pdfs import make_pdf
from tests.test_document_window import open_and_wait, scrolled, window

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]


class Desktop:
    """Stands for the desktop, which would put the window in full screen and take it out."""

    def __init__(self, window: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch) -> None:
        self.full = False
        monkeypatch.setattr(window, "is_fullscreen", self.is_full)
        monkeypatch.setattr(window, "fullscreen", lambda: self._put(True))
        monkeypatch.setattr(window, "unfullscreen", lambda: self._put(False))

    def is_full(self) -> bool:
        return self.full

    def _put(self, full: bool) -> None:
        self.full = full


class Gesture:
    """A drag gesture that started at a point, as the view reads it at its end."""

    def __init__(self, x: float, y: float) -> None:
        self.point = (x, y)

    def get_start_point(self) -> tuple[bool, float, float]:
        return True, *self.point


@pytest.fixture
def book(tmp_path: Path) -> Path:
    return make_pdf(tmp_path / "book.pdf", page_count=6)


@pytest.fixture
def desktop(window: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch) -> Desktop:
    return Desktop(window, monkeypatch)


def press(window: "PenfoldWindow", keyval: int) -> bool:
    handled = window.slideshow._on_key_pressed(None, keyval, 0, Gdk.ModifierType(0))  # type: ignore[arg-type]
    process_pending_events()
    return handled


def shown(window: "PenfoldWindow") -> list[int]:
    return [box.page for box in window.document_view.page_placement.boxes]


def present(window: "PenfoldWindow") -> None:
    window.activate_action("win.slideshow", None)
    view = window.document_view
    wait_until_stable(lambda: (view.get_width(), view.get_height(), view.zoom))


def test_f5_presents_the_slides(application: "PenfoldApplication") -> None:
    assert application.get_accels_for_action("win.slideshow") == ["F5"]


def test_the_slides_show_only_the_pages_from_the_page_being_read(
    window: "PenfoldWindow", book: Path, desktop: Desktop
) -> None:
    open_and_wait(window, book)
    view = window.document_view
    view.go_to(2)
    present(window)
    assert window.slideshow.running
    assert desktop.is_full()
    assert view.presenting
    assert view.has_css_class("presenting")
    assert not window.document_toolbar_view.get_reveal_top_bars()
    assert not window.split_view.get_show_sidebar()
    assert not window.zoom_controls.get_visible()
    assert shown(window) == [2]
    # Whole, filling the height or the width of the screen.
    box = view.page_placement.boxes[0]
    assert round(box.height) == view.get_height() or round(box.width) == view.get_width()


@pytest.mark.usefixtures("desktop")
def test_the_slides_fill_the_screen_again_when_only_its_height_changes(window: "PenfoldWindow", book: Path) -> None:
    open_and_wait(window, book)
    view = window.document_view
    present(window)
    width = view.get_width()
    # The header coming back makes the viewer lower, as wide: the slide fits the new height (it is taller than wide).
    window.document_toolbar_view.set_reveal_top_bars(True)
    present_height = view.get_height()
    wait_until_stable(lambda: (view.get_width(), view.get_height(), view.zoom))
    assert (view.get_width(), view.get_height() < present_height) == (width, True)
    assert round(view.page_placement.boxes[0].height) == view.get_height()


@pytest.mark.usefixtures("desktop")
def test_the_keys_turn_the_slides_and_every_other_one_does_nothing(window: "PenfoldWindow", book: Path) -> None:
    open_and_wait(window, book)
    present(window)
    for keyval, page in [
        (Gdk.KEY_Right, 1),
        (Gdk.KEY_space, 2),
        (Gdk.KEY_Page_Down, 3),
        (Gdk.KEY_Down, 4),
        (Gdk.KEY_Left, 3),
        (Gdk.KEY_BackSpace, 2),
        (Gdk.KEY_Page_Up, 1),
        (Gdk.KEY_Up, 0),
        (Gdk.KEY_End, 5),
        (Gdk.KEY_Home, 0),
    ]:
        assert press(window, keyval)
        assert shown(window) == [page], Gdk.keyval_name(keyval)
    document = window.document
    assert document is not None
    assert press(window, Gdk.KEY_Delete)
    assert press(window, Gdk.KEY_z)
    assert document.page_count == 6
    assert shown(window) == [0]
    assert window.slideshow.running


def test_leaving_comes_back_as_before_on_the_last_slide_shown(
    window: "PenfoldWindow", book: Path, desktop: Desktop
) -> None:
    from penfold.ui.document_view import Fit

    open_and_wait(window, book)
    view = window.document_view
    window.annotating.show_bar()
    window.split_view.set_show_sidebar(False)
    present(window)
    assert not window.annotation_toolbar.get_visible()
    press(window, Gdk.KEY_Right)
    press(window, Gdk.KEY_Right)
    assert press(window, Gdk.KEY_Escape)
    assert not window.slideshow.running
    assert not desktop.is_full()
    assert not view.presenting
    assert not view.has_css_class("presenting")
    assert window.document_toolbar_view.get_reveal_top_bars()
    assert window.zoom_controls.get_visible()
    assert window.annotation_toolbar.get_visible()
    assert not window.split_view.get_show_sidebar()
    assert view.continuous
    assert view.fit is Fit.WIDTH
    assert view.current_page == 2
    assert len(shown(window)) == 6


def test_f5_also_leaves_and_a_window_in_full_screen_stays_so(
    window: "PenfoldWindow", book: Path, desktop: Desktop
) -> None:
    open_and_wait(window, book)
    desktop.full = True
    present(window)
    assert not window.split_view.get_show_sidebar()
    assert press(window, Gdk.KEY_F5)
    assert not window.slideshow.running
    assert desktop.is_full()
    assert window.split_view.get_show_sidebar()


@pytest.mark.usefixtures("desktop")
def test_with_two_pages_the_slides_are_pairs(window: "PenfoldWindow", book: Path) -> None:
    open_and_wait(window, book)
    window.activate_action("win.two-pages", None)
    window.activate_action("win.first-page-alone", None)
    present(window)
    assert shown(window) == [0]
    press(window, Gdk.KEY_Right)
    assert shown(window) == [1, 2]
    press(window, Gdk.KEY_Right)
    assert shown(window) == [3, 4]
    press(window, Gdk.KEY_Escape)
    # Continuous, as the layout was.
    assert len(shown(window)) == 6


@pytest.mark.usefixtures("desktop")
def test_a_click_goes_to_the_next_slide_and_a_drag_does_nothing(window: "PenfoldWindow", book: Path) -> None:
    open_and_wait(window, book)
    view = window.document_view
    present(window)
    centre = (view.get_width() / 2, view.get_height() / 2)
    view.view_pointer._on_pressed(None, 1, *centre)  # type: ignore[arg-type]
    assert view.selection is None
    view.view_pointer._on_drag_end(Gesture(*centre), 1, 0)  # type: ignore[arg-type]
    assert shown(window) == [1]
    view.view_pointer._on_drag_end(Gesture(*centre), 40, 0)  # type: ignore[arg-type]
    assert shown(window) == [1]


@pytest.mark.usefixtures("desktop")
def test_the_wheel_turns_a_whole_step_at_a_time(window: "PenfoldWindow", book: Path) -> None:
    open_and_wait(window, book)
    view = window.document_view
    present(window)
    assert scrolled(window, [1])  # The slides take the wheel: it scrolls nothing under them.
    assert shown(window) == [1]
    assert scrolled(window, [0.4, 0.4])
    assert shown(window) == [1]
    assert scrolled(window, [0.4])
    assert shown(window) == [2]
    assert scrolled(window, [-1])
    assert shown(window) == [1]
    assert view.vadjustment is not None
    step = view.vadjustment.get_page_size() ** (2 / 3)  # A touchpad, in pixels: as far as a step of the wheel scrolls.
    assert scrolled(window, [step / 4] * 3, Gdk.ScrollUnit.SURFACE)
    assert shown(window) == [1]
    assert scrolled(window, [step / 4], Gdk.ScrollUnit.SURFACE)
    assert shown(window) == [2]


@pytest.mark.usefixtures("desktop")
def test_the_pointer_hides_when_it_rests(window: "PenfoldWindow", book: Path) -> None:
    open_and_wait(window, book)
    view = window.document_view
    present(window)
    slideshow = window.slideshow
    slideshow._hide_pointer()
    assert view.get_cursor() is not None
    cursor = view.get_cursor()
    assert cursor is not None
    assert cursor.get_name() == "none"
    slideshow._on_motion(None, 10, 10)  # type: ignore[arg-type]
    cursor = view.get_cursor()
    assert cursor is not None
    assert cursor.get_name() == "default"
    assert slideshow._pointer_timeout
    press(window, Gdk.KEY_Escape)
    assert not slideshow._pointer_timeout
    assert view.get_cursor() is None


def test_without_a_document_there_are_no_slides(window: "PenfoldWindow") -> None:
    action = window.lookup_action("slideshow")
    assert action is not None
    assert not action.get_enabled()
