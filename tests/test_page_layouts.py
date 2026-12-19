"""The layouts of the document menu: Continuous, Two Pages and First Page Alone, ticked apart and in any combination."""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests.gtk_helpers import process_pending_events
from tests.sample_pdfs import make_pdf
from tests.test_document_window import action_enabled, open_and_wait, window

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]


def tick(window: "PenfoldWindow", name: str) -> None:
    window.activate_action(f"win.{name}", None)
    process_pending_events()


def ticked(window: "PenfoldWindow", name: str) -> bool:
    action = window.lookup_action(name)
    assert action is not None
    state = action.get_state()
    return state is not None and state.get_boolean()


def shown(window: "PenfoldWindow") -> list[int]:
    return [box.page for box in window.document_view.page_placement.boxes]


def rows(window: "PenfoldWindow") -> list[list[int]]:
    """The pages shown, by the height they are at: one list per row."""
    by_height: dict[float, list[int]] = {}
    for box in window.document_view.page_placement.boxes:
        by_height.setdefault(box.y, []).append(box.page)
    return [by_height[height] for height in sorted(by_height)]


@pytest.fixture
def book(tmp_path: Path) -> Path:
    return make_pdf(tmp_path / "book.pdf", page_count=7)


def test_a_new_window_is_continuous_and_first_page_alone_needs_two_pages(window: "PenfoldWindow", book: Path) -> None:
    open_and_wait(window, book)
    assert ticked(window, "continuous")
    assert not ticked(window, "two-pages")
    assert not ticked(window, "first-page-alone")
    assert not action_enabled(window, "first-page-alone")
    tick(window, "two-pages")
    assert action_enabled(window, "first-page-alone")
    tick(window, "first-page-alone")
    tick(window, "two-pages")
    # Greyed out, it keeps its tick, and counts again with two pages.
    assert not action_enabled(window, "first-page-alone")
    assert ticked(window, "first-page-alone")
    assert rows(window) == [[page] for page in range(7)]
    tick(window, "two-pages")
    assert rows(window) == [[0], [1, 2], [3, 4], [5, 6]]


def test_one_page_at_a_time_shows_each_page_whole(window: "PenfoldWindow", book: Path) -> None:
    from penfold.ui.document_view import Fit

    open_and_wait(window, book)
    view = window.document_view
    tick(window, "continuous")
    assert view.fit is Fit.PAGE
    assert shown(window) == [0]
    window.activate_action("win.next-page", None)
    assert shown(window) == [1]
    assert view.current_page == 1
    window.activate_action("win.last-page", None)
    assert shown(window) == [6]
    window.activate_action("win.next-page", None)
    assert shown(window) == [6]
    view.go_to(3)
    assert shown(window) == [3]
    window.activate_action("win.previous-page", None)
    assert shown(window) == [2]


def test_two_pages_continuous_shows_the_pairs_one_under_the_other(window: "PenfoldWindow", book: Path) -> None:
    from penfold.ui.document_view import Fit

    open_and_wait(window, book)
    view = window.document_view
    tick(window, "two-pages")
    assert view.fit is Fit.WIDTH
    assert rows(window) == [[0, 1], [2, 3], [4, 5], [6]]
    left, right = view.page_placement.boxes[0], view.page_placement.boxes[1]
    assert right.x > left.x + left.width
    # An odd last page keeps the place of the left page.
    assert view.page_placement.boxes[6].x == left.x
    window.activate_action("win.next-page", None)
    assert view.current_page == 2
    window.activate_action("win.next-page", None)
    assert view.current_page == 4
    window.activate_action("win.previous-page", None)
    assert view.current_page == 2


def test_the_current_page_of_a_pair_scrolled_to_is_its_left_one(window: "PenfoldWindow", book: Path) -> None:
    open_and_wait(window, book)
    view = window.document_view
    tick(window, "two-pages")
    for _ in range(4):
        view.zoom_in()
    third_row = view.page_placement.boxes[2]
    assert view.vadjustment is not None
    view.vadjustment.set_value(third_row.y)
    process_pending_events()
    assert view.current_page == 2


def test_first_page_alone_pairs_the_rest_as_on_paper(window: "PenfoldWindow", book: Path) -> None:
    open_and_wait(window, book)
    view = window.document_view
    tick(window, "continuous")
    tick(window, "two-pages")
    tick(window, "first-page-alone")
    assert shown(window) == [0]
    # Alone, on the right: the left place stays empty.
    first = view.page_placement.boxes[0]
    assert first.x > view.get_width() / 2 - 1
    window.activate_action("win.next-page", None)
    assert shown(window) == [1, 2]
    window.activate_action("win.next-page", None)
    assert shown(window) == [3, 4]
    view.go_to(6)
    assert shown(window) == [5, 6]
    window.activate_action("win.previous-page", None)
    assert shown(window) == [3, 4]
    window.activate_action("win.first-page", None)
    assert shown(window) == [0]


def test_first_page_alone_with_an_even_number_of_pages_leaves_the_last_one_alone(
    window: "PenfoldWindow", tmp_path: Path
) -> None:
    open_and_wait(window, make_pdf(tmp_path / "even.pdf", page_count=4))
    tick(window, "two-pages")
    tick(window, "first-page-alone")
    assert rows(window) == [[0], [1, 2], [3]]
    view = window.document_view
    first, last = view.page_placement.boxes[0], view.page_placement.boxes[3]
    assert first.x > last.x + last.width


def test_changing_the_layout_stays_on_the_page_being_read(window: "PenfoldWindow", book: Path) -> None:
    open_and_wait(window, book)
    view = window.document_view
    view.go_to(4)
    tick(window, "continuous")
    assert shown(window) == [4]
    tick(window, "two-pages")
    assert shown(window) == [4, 5]
    tick(window, "first-page-alone")
    assert shown(window) == [3, 4]
    tick(window, "continuous")
    assert view.current_page in {3, 4}
    assert len(shown(window)) == 7


def test_a_document_with_one_page_shows_it_in_every_layout(window: "PenfoldWindow", tmp_path: Path) -> None:
    open_and_wait(window, make_pdf(tmp_path / "one.pdf", page_count=1))
    for name in ("two-pages", "first-page-alone", "continuous", "first-page-alone", "two-pages"):
        tick(window, name)
        assert shown(window) == [0], name
