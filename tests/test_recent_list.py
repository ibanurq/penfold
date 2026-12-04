"""The list of recent documents: the clock of the welcome page, its rows, their X and opening one."""

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gio, Gtk, Pango

from penfold import config
from penfold.ui.recent_documents import RecentDocuments, recent_documents
from penfold.ui.recent_list import NAME_WIDTH_CHARS, RecentList
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import make_pdf
from tests.test_document_window import window

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]


@pytest.fixture
def history(history_file: Path) -> Iterator[RecentDocuments]:
    """The history of the tests, empty at the start and at the end."""
    history_file.unlink(missing_ok=True)
    yield recent_documents(Gio.Settings(schema_id=config.APP_ID))
    history_file.unlink(missing_ok=True)


def remembered(history: RecentDocuments, *documents: Path) -> None:
    """Put the documents in the history, the first one given as the most recent."""
    for document in reversed(documents):
        history.remember(document)


def names(recent_list: RecentList) -> list[str]:
    shown = []
    for index in range(len(recent_list.documents)):
        row = recent_list.get_row_at_index(index)
        assert row is not None
        label = row.get_child().get_first_child()  # type: ignore[union-attr]
        assert isinstance(label, Gtk.Label)
        shown.append(label.get_label())
    return shown


def remove_button(recent_list: RecentList, index: int) -> Gtk.Button:
    row = recent_list.get_row_at_index(index)
    assert row is not None
    button = row.get_child().get_last_child()  # type: ignore[union-attr]
    assert isinstance(button, Gtk.Button)
    return button


def open_clock(window: "PenfoldWindow") -> None:
    window.recent_button.set_active(True)
    wait_until(window.recent_popover.get_visible)


def test_the_clock_shows_the_recent_documents_the_most_recent_first(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    remembered(history, tmp_path / "Home" / "Invoice.pdf", tmp_path / "Manual.pdf", tmp_path / "Work" / "Invoice.pdf")
    wait_until(window.recent_button.get_sensitive)
    open_clock(window)
    assert names(window.recent_list) == ["Invoice.pdf (Home)", "Manual.pdf", "Invoice.pdf (Work)"]


def test_the_list_is_read_again_each_time_it_opens(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    remembered(history, tmp_path / "a.pdf")
    wait_until(window.recent_button.get_sensitive)
    open_clock(window)
    window.recent_popover.popdown()
    history.remember(tmp_path / "b.pdf")  # Another window opened it.
    open_clock(window)
    assert window.recent_list.documents == [tmp_path / "b.pdf", tmp_path / "a.pdf"]


def test_without_recent_documents_the_clock_is_grey(history: RecentDocuments, window: "PenfoldWindow") -> None:
    assert not window.recent_button.get_sensitive()
    history.remember(Path("/a.pdf"))  # From another window: it follows the file of the history.
    wait_until(window.recent_button.get_sensitive)
    history.clear()  # Clear History, in Preferences.
    wait_until(lambda: not window.recent_button.get_sensitive())


def test_the_x_takes_a_document_out_of_the_list_and_the_list_stays_open(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    remembered(history, tmp_path / "Home" / "Invoice.pdf", tmp_path / "Manual.pdf", tmp_path / "Work" / "Invoice.pdf")
    wait_until(window.recent_button.get_sensitive)
    open_clock(window)
    remove_button(window.recent_list, 0).emit("clicked")
    assert history.documents() == [tmp_path / "Manual.pdf", tmp_path / "Work" / "Invoice.pdf"]
    assert names(window.recent_list) == ["Manual.pdf", "Invoice.pdf"]  # The other Invoice no longer needs its folder.
    assert window.recent_popover.get_visible()


def test_the_x_never_touches_the_file(history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path) -> None:
    report = make_pdf(tmp_path / "report.pdf")
    remembered(history, report, tmp_path / "other.pdf")
    wait_until(window.recent_button.get_sensitive)
    open_clock(window)
    remove_button(window.recent_list, 0).emit("clicked")
    assert (history.documents(), report.is_file()) == ([tmp_path / "other.pdf"], True)


def test_taking_out_the_last_one_closes_the_list_and_greys_the_clock(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    remembered(history, tmp_path / "a.pdf")
    wait_until(window.recent_button.get_sensitive)
    open_clock(window)
    remove_button(window.recent_list, 0).emit("clicked")
    wait_until(lambda: not window.recent_popover.get_visible())
    wait_until(lambda: not window.recent_button.get_sensitive())
    assert history.documents() == []


def test_a_click_opens_the_document_in_the_window(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    report = make_pdf(tmp_path / "report.pdf")
    remembered(history, tmp_path / "other.pdf", report)
    wait_until(window.recent_button.get_sensitive)
    open_clock(window)
    row = window.recent_list.get_row_at_index(1)
    assert row is not None
    window.recent_list.emit("row-activated", row)
    wait_until(lambda: window.document is not None)
    assert window.document is not None
    assert window.document.path == report
    assert not window.recent_popover.get_visible()


def test_a_document_that_no_longer_exists_says_so_and_goes_out_of_the_list(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    toasts: list[str] = []
    monkeypatch.setattr(window.toast_overlay, "add_toast", lambda toast: toasts.append(toast.get_title()))
    remembered(history, tmp_path / "gone.pdf", tmp_path / "other.pdf")
    window.open_recent(tmp_path / "gone.pdf")
    process_pending_events()
    assert toasts == ["This document no longer exists or has been moved"]  # Always the same words, without the name.
    assert (history.documents(), window.document) == ([tmp_path / "other.pdf"], None)


def test_a_long_name_is_shortened_in_the_middle_and_shown_whole_on_hovering(tmp_path: Path) -> None:
    recent_list = RecentList(RecentDocuments(lambda: 10, tmp_path / "history.json"))
    long_name = "A" * NAME_WIDTH_CHARS + ".pdf"
    recent_list.show_documents([tmp_path / long_name, tmp_path / "short.pdf"])
    labels = []
    for index in range(2):
        row = recent_list.get_row_at_index(index)
        assert row is not None
        label = row.get_child().get_first_child()  # type: ignore[union-attr]
        assert isinstance(label, Gtk.Label)
        labels.append(label)
    assert all(label.get_ellipsize() == Pango.EllipsizeMode.MIDDLE for label in labels)
    assert (labels[0].get_tooltip_text(), labels[1].get_tooltip_text()) == (long_name, None)


def recent_item(button: Gtk.MenuButton) -> tuple[str | None, bool]:
    """The action of the item under Open… in a main menu, and whether it is a submenu."""
    model = button.get_menu_model()
    assert model is not None
    section = model.get_item_link(0, Gio.MENU_LINK_SECTION)
    assert section is not None
    action = section.get_item_attribute_value(1, Gio.MENU_ATTRIBUTE_ACTION, None)
    submenu = section.get_item_link(1, Gio.MENU_LINK_SUBMENU) is not None
    return (action.get_string() if action is not None else None), submenu


def main_menu_buttons(window: "PenfoldWindow") -> list[Gtk.MenuButton]:
    return [window.welcome_menu_button, window.sidebar.main_menu_button, window.document_header.main_menu_button]


def test_each_main_menu_has_recent_just_under_open_in_grey_without_documents(
    history: RecentDocuments,  # noqa: ARG001 (empty)
    window: "PenfoldWindow",
) -> None:
    action = window.lookup_action("no-recent-documents")
    assert action is not None
    assert not action.get_enabled()
    for button in main_menu_buttons(window):
        assert recent_item(button) == ("win.no-recent-documents", False)  # A plain item in grey, without the arrow.


def test_with_documents_recent_is_a_submenu_with_the_list(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    history.remember(tmp_path / "a.pdf")
    wait_until(lambda: all(recent_item(button) == (None, True) for button in main_menu_buttons(window)))
    history.clear()
    wait_until(lambda: all(recent_item(button)[1] is False for button in main_menu_buttons(window)))
    history.remember(tmp_path / "b.pdf")  # Back again: the list is put in the new submenu.
    wait_until(lambda: all(recent_item(button)[1] for button in main_menu_buttons(window)))
    for submenu in window.recent_submenus:
        assert submenu.recent_list.get_parent() is not None


def test_the_document_of_the_window_is_not_in_its_own_list(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    report = make_pdf(tmp_path / "report.pdf")
    assert window.open_file(report)
    process_pending_events()
    assert history.documents() == [report]
    assert not window.recent_button.get_sensitive()  # Only its own document: grey.
    assert all(recent_item(button)[1] is False for button in main_menu_buttons(window))
    history.remember(tmp_path / "other.pdf")
    wait_until(lambda: recent_item(window.document_header.main_menu_button)[1])
    submenu = window.recent_submenus[2]
    submenu.popover.popup()
    wait_until(submenu.popover.get_visible)
    assert submenu.recent_list.documents == [tmp_path / "other.pdf"]
    submenu.popover.popdown()


def test_a_click_in_the_main_menu_opens_the_document_and_closes_the_menu(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    report = make_pdf(tmp_path / "report.pdf")
    history.remember(report)
    wait_until(lambda: recent_item(window.welcome_menu_button)[1])
    submenu = window.recent_submenus[0]
    submenu.popover.popup()
    wait_until(submenu.popover.get_visible)
    row = submenu.recent_list.get_row_at_index(0)
    assert row is not None
    submenu.recent_list.emit("row-activated", row)
    wait_until(lambda: window.document is not None and not submenu.popover.get_visible())
    assert window.document is not None
    assert window.document.path == report


def test_taking_out_the_last_one_closes_the_main_menu(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    history.remember(tmp_path / "a.pdf")
    wait_until(lambda: recent_item(window.welcome_menu_button)[1])
    submenu = window.recent_submenus[0]
    submenu.popover.popup()
    wait_until(submenu.popover.get_visible)
    remove_button(submenu.recent_list, 0).emit("clicked")
    wait_until(lambda: not submenu.popover.get_visible())
    wait_until(lambda: recent_item(window.welcome_menu_button) == ("win.no-recent-documents", False))


def test_a_closed_window_stops_following_the_history(
    history: RecentDocuments, application: "PenfoldApplication", tmp_path: Path
) -> None:
    from penfold.ui.window import PenfoldWindow

    closed = PenfoldWindow(application)
    closed.present()
    closed.destroy()  # Python still refers to it: GTK does not emit "destroy".
    process_pending_events()
    history.remember(tmp_path / "a.pdf")
    wait_until(closed._history_monitor.is_cancelled)
