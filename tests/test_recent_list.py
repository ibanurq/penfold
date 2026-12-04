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
