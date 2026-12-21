"""The recent documents: the drop-down from the clock and from Recent in the main menus, its rows, their X."""

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gio, GLib, Gtk, Pango

from penfold import config
from penfold.ui.recent_documents import RecentDocuments, recent_documents
from penfold.ui.recent_list import LIST_WIDTH, RecentList, shown_folder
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


def row_labels(recent_list: RecentList, index: int) -> tuple[Gtk.Label, Gtk.Label]:
    """The name and the folder of a row."""
    row = recent_list.get_row_at_index(index)
    assert row is not None
    texts = row.get_child().get_first_child()  # type: ignore[union-attr]
    assert texts is not None
    name, folder = texts.get_first_child(), texts.get_last_child()
    assert isinstance(name, Gtk.Label)
    assert isinstance(folder, Gtk.Label)
    return name, folder


def rows(recent_list: RecentList) -> list[tuple[str, str]]:
    shown = []
    for index in range(len(recent_list.documents)):
        name, folder = row_labels(recent_list, index)
        shown.append((name.get_label(), folder.get_label()))
    return shown


def remove_button(recent_list: RecentList, index: int) -> Gtk.Button:
    row = recent_list.get_row_at_index(index)
    assert row is not None
    button = row.get_child().get_last_child()  # type: ignore[union-attr]
    assert isinstance(button, Gtk.Button)
    return button


def open_clock(window: "PenfoldWindow") -> RecentList:
    window.recent_button.set_active(True)
    wait_until(window.document_opening.recent_popover.get_visible)
    return window.document_opening.recent_popover.recent_list


def choose_recent_in(window: "PenfoldWindow", button: Gtk.MenuButton) -> RecentList:
    """Open a main menu and choose Recent in it."""
    button.set_active(True)
    menu = button.get_popover()
    assert menu is not None
    wait_until(menu.get_visible)
    window.activate_action("win.recent-documents", None)
    menu.popdown()
    wait_until(window.document_opening.menu_recent_popover.get_visible)
    return window.document_opening.menu_recent_popover.recent_list


def test_each_row_has_the_name_and_under_it_the_folder(tmp_path: Path) -> None:
    r"""With the system's separator: "~/Documents/Home" on Linux, "~\Documents\Home" on Windows."""
    home = Path(GLib.get_home_dir())
    assert shown_folder(home / "Documents" / "Home" / "Invoice.pdf") == str(Path("~", "Documents", "Home"))
    assert shown_folder(home / "Invoice.pdf") == "~"
    usb = Path(home.anchor, "media", "usb")  # Outside the home folder ("/media/usb" on Linux).
    assert shown_folder(usb / "Invoice.pdf") == str(usb)
    recent_list = RecentList(RecentDocuments(lambda: 10, tmp_path / "history.json"))
    recent_list.show_documents([home / "Home" / "Invoice.pdf", home / "Work" / "Invoice.pdf"])
    # Told apart by the folder.
    assert rows(recent_list) == [("Invoice.pdf", str(Path("~", "Home"))), ("Invoice.pdf", str(Path("~", "Work")))]


def test_the_clock_shows_the_recent_documents_the_most_recent_first(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    remembered(history, tmp_path / "Home" / "Invoice.pdf", tmp_path / "Manual.pdf")
    wait_until(window.recent_button.get_sensitive)
    recent_list = open_clock(window)
    assert [name for name, _folder in rows(recent_list)] == ["Invoice.pdf", "Manual.pdf"]
    wait_until(lambda: recent_list.get_width() == LIST_WIDTH)  # Its own width, whatever the names.


def test_the_list_is_read_again_each_time_it_opens(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    remembered(history, tmp_path / "a.pdf")
    wait_until(window.recent_button.get_sensitive)
    open_clock(window)
    window.document_opening.recent_popover.popdown()
    history.remember(tmp_path / "b.pdf")  # Another window opened it.
    assert open_clock(window).documents == [tmp_path / "b.pdf", tmp_path / "a.pdf"]


def test_without_recent_documents_the_clock_and_recent_are_grey(
    history: RecentDocuments, window: "PenfoldWindow"
) -> None:
    action = window.lookup_action("recent-documents")
    assert action is not None
    assert not window.recent_button.get_sensitive()
    assert not action.get_enabled()
    history.remember(Path("/a.pdf"))  # From another window: it follows the file of the history.
    wait_until(lambda: window.recent_button.get_sensitive() and action.get_enabled())
    history.clear()  # Clear History, in Preferences.
    wait_until(lambda: not window.recent_button.get_sensitive() and not action.get_enabled())


def test_a_long_name_is_shortened_in_the_middle(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    remembered(history, tmp_path / ("A long name " * 8 + ".pdf"), tmp_path / "short.pdf")
    wait_until(window.recent_button.get_sensitive)
    recent_list = open_clock(window)
    wait_until(lambda: recent_list.get_width() == LIST_WIDTH)  # Its own width: a long name does not widen it.
    (long_name, _folder), (short_name, _other) = row_labels(recent_list, 0), row_labels(recent_list, 1)
    assert long_name.get_ellipsize() == Pango.EllipsizeMode.MIDDLE
    # Shortened, so the whole name shows on hovering it; the short one is whole, and has no tooltip.
    assert (long_name.get_layout().is_ellipsized(), short_name.get_layout().is_ellipsized()) == (True, False)


def test_the_x_takes_a_document_out_of_the_list_and_the_list_stays_open(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    remembered(history, tmp_path / "a.pdf", tmp_path / "b.pdf", tmp_path / "c.pdf")
    wait_until(window.recent_button.get_sensitive)
    recent_list = open_clock(window)
    remove_button(recent_list, 0).emit("clicked")
    assert history.documents() == [tmp_path / "b.pdf", tmp_path / "c.pdf"]
    assert recent_list.documents == [tmp_path / "b.pdf", tmp_path / "c.pdf"]
    assert window.document_opening.recent_popover.get_visible()


def test_the_x_never_touches_the_file(history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path) -> None:
    report = make_pdf(tmp_path / "report.pdf")
    remembered(history, report, tmp_path / "other.pdf")
    wait_until(window.recent_button.get_sensitive)
    remove_button(open_clock(window), 0).emit("clicked")
    assert (history.documents(), report.is_file()) == ([tmp_path / "other.pdf"], True)


def test_taking_out_the_last_one_closes_the_list_and_greys_the_clock(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    remembered(history, tmp_path / "a.pdf")
    wait_until(window.recent_button.get_sensitive)
    remove_button(open_clock(window), 0).emit("clicked")
    wait_until(lambda: not window.document_opening.recent_popover.get_visible())
    wait_until(lambda: not window.recent_button.get_sensitive())
    assert history.documents() == []


def test_a_click_opens_the_document_in_the_window(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    report = make_pdf(tmp_path / "report.pdf")
    remembered(history, tmp_path / "other.pdf", report)
    wait_until(window.recent_button.get_sensitive)
    recent_list = open_clock(window)
    row = recent_list.get_row_at_index(1)
    assert row is not None
    recent_list.emit("row-activated", row)
    wait_until(lambda: window.document is not None)
    assert window.document is not None
    assert window.document.path == report
    assert not window.document_opening.recent_popover.get_visible()


def test_a_document_that_no_longer_exists_says_so_and_goes_out_of_the_list(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    toasts: list[str] = []
    monkeypatch.setattr(window.toast_overlay, "add_toast", lambda toast: toasts.append(toast.get_title()))
    remembered(history, tmp_path / "gone.pdf", tmp_path / "other.pdf")
    window.document_opening.open_recent(tmp_path / "gone.pdf")
    process_pending_events()
    assert toasts == ["This document no longer exists or has been moved"]  # Always the same words, without the name.
    assert (history.documents(), window.document) == ([tmp_path / "other.pdf"], None)


@pytest.mark.usefixtures("application")  # The menu is read from the interface files, which the application loads.
def test_each_main_menu_has_recent_just_under_open() -> None:
    from penfold.ui.menus import main_menu

    menu = main_menu()
    section = menu.get_item_link(0, Gio.MENU_LINK_SECTION)
    assert section is not None
    actions = [section.get_item_attribute_value(item, Gio.MENU_ATTRIBUTE_ACTION, None) for item in range(2)]
    assert [action.get_string() for action in actions if action is not None] == ["app.open", "win.recent-documents"]
    assert section.get_item_link(1, Gio.MENU_LINK_SUBMENU) is None  # A plain item: the menu keeps its width.


def test_recent_opens_the_list_under_the_main_menu_it_was_chosen_in(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    remembered(history, tmp_path / "a.pdf")
    wait_until(window.recent_button.get_sensitive)
    recent_list = choose_recent_in(window, window.welcome_menu_button)
    assert window.document_opening.menu_recent_popover.get_parent() is window.welcome_menu_button
    assert recent_list.documents == [tmp_path / "a.pdf"]
    window.document_opening.menu_recent_popover.popdown()
    wait_until(lambda: window.document_opening.menu_recent_popover.get_parent() is None)  # Taken away once closed.


def test_the_document_of_the_window_is_not_in_its_own_list(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    report = make_pdf(tmp_path / "report.pdf")
    assert window.document_opening.open_file(report)
    process_pending_events()
    action = window.lookup_action("recent-documents")
    assert action is not None
    assert history.documents() == [report]
    assert (window.recent_button.get_sensitive(), action.get_enabled()) == (False, False)  # Only its own: grey.
    history.remember(tmp_path / "other.pdf")
    wait_until(action.get_enabled)
    recent_list = choose_recent_in(window, window.document_header.main_menu_button)
    assert recent_list.documents == [tmp_path / "other.pdf"]
    window.document_opening.menu_recent_popover.popdown()


def test_a_click_in_the_list_of_recent_opens_the_document_and_closes_it(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    report = make_pdf(tmp_path / "report.pdf")
    history.remember(report)
    wait_until(window.recent_button.get_sensitive)
    recent_list = choose_recent_in(window, window.welcome_menu_button)
    row = recent_list.get_row_at_index(0)
    assert row is not None
    recent_list.emit("row-activated", row)
    wait_until(lambda: window.document is not None and not window.document_opening.menu_recent_popover.get_visible())
    assert window.document is not None
    assert window.document.path == report


def test_a_closed_window_stops_following_the_history(
    history: RecentDocuments, application: "PenfoldApplication", tmp_path: Path
) -> None:
    from penfold.ui.window import PenfoldWindow

    closed = PenfoldWindow(application)
    closed.present()
    closed.destroy()  # Python still refers to it: GTK does not emit "destroy".
    process_pending_events()
    history.remember(tmp_path / "a.pdf")
    wait_until(closed.document_opening._history_monitor.is_cancelled)


def test_a_click_gives_the_document_before_the_list_closes(
    history: RecentDocuments, window: "PenfoldWindow", tmp_path: Path
) -> None:
    """GNOME brings a window to the front only for one that has the focus: the open list, not the list once closed."""
    report = make_pdf(tmp_path / "report.pdf")
    remembered(history, tmp_path / "other.pdf", report)
    wait_until(window.recent_button.get_sensitive)
    recent_list = open_clock(window)
    shown_when_chosen: list[bool] = []
    window.document_opening.recent_popover.connect(
        "document-chosen", lambda popover, _path: shown_when_chosen.append(popover.get_visible())
    )
    row = recent_list.get_row_at_index(0)
    assert row is not None
    recent_list.emit("row-activated", row)
    wait_until(lambda: not window.document_opening.recent_popover.get_visible())
    assert shown_when_chosen == [True]
