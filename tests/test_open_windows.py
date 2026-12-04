"""The windows: a PDF already open in a window is not opened twice, that window comes to the front instead."""

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gdk, Gio, Gtk

from tests.gtk_helpers import process_pending_events
from tests.sample_pdfs import make_pdf
from tests.test_document_window import window
from tests.test_page_editing import make_change
from tests.test_sidebar import open_and_wait

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]


@pytest.fixture
def other(application: "PenfoldApplication") -> Iterator["PenfoldWindow"]:
    from penfold.ui.window import PenfoldWindow

    other_window = PenfoldWindow(application)
    other_window.set_default_size(900, 700)
    other_window.present()
    yield other_window
    other_window.destroy()
    process_pending_events()


@pytest.fixture
def report(tmp_path: Path) -> Path:
    return make_pdf(tmp_path / "report.pdf", page_count=2)


class ChosenFile:
    """What the file chooser of Open… gives back once a PDF is chosen in it."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def open_finish(self, _result: object) -> Gio.File:
        return Gio.File.new_for_path(str(self.path))


def presented_windows(monkeypatch: pytest.MonkeyPatch, *windows: "PenfoldWindow") -> list["PenfoldWindow"]:
    """The windows brought to the front from now on, in order."""
    presented: list[PenfoldWindow] = []
    for each in windows:
        monkeypatch.setattr(each, "present", lambda each=each: presented.append(each))
    return presented


def dropped(path: Path) -> Gdk.FileList:
    return Gdk.FileList.new_from_list([Gio.File.new_for_path(str(path))])


def test_a_recent_document_open_in_another_window_brings_that_window_to_the_front(
    window: "PenfoldWindow", other: "PenfoldWindow", report: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_and_wait(other, report)
    presented = presented_windows(monkeypatch, window, other)
    window.open_recent(report)
    process_pending_events()
    assert presented == [other]
    assert window.document is None


def test_a_pdf_open_in_another_window_dropped_brings_that_window_to_the_front(
    window: "PenfoldWindow", other: "PenfoldWindow", report: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_and_wait(window, make_pdf(tmp_path / "notes.pdf"))
    open_and_wait(other, report)
    presented = presented_windows(monkeypatch, window, other)
    assert window._on_drop(Gtk.DropTarget(), dropped(report), 0, 0)
    process_pending_events()
    assert presented == [other]
    assert window.document is not None
    assert window.document.file_name == "notes.pdf"


def test_a_pdf_open_in_another_window_chosen_in_open_brings_that_window_to_the_front(
    application: "PenfoldApplication",
    window: "PenfoldWindow",
    other: "PenfoldWindow",
    report: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    open_and_wait(other, report)
    presented = presented_windows(monkeypatch, window, other)
    application._on_open_chosen(ChosenFile(report), None, window)  # type: ignore[arg-type]
    process_pending_events()
    assert presented == [other]
    assert window.document is None


def test_open_with_a_pdf_already_open_brings_its_window_to_the_front(
    application: "PenfoldApplication",
    window: "PenfoldWindow",
    other: "PenfoldWindow",
    report: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    open_and_wait(other, report)
    presented = presented_windows(monkeypatch, window, other)
    application.do_open([Gio.File.new_for_path(str(report))], 1, "")
    process_pending_events()
    assert presented == [other]
    assert window.document is None  # The empty window stays empty, and no window is added.
    assert len(application.get_windows()) == 2


def test_open_with_a_pdf_not_open_still_uses_an_empty_window(
    application: "PenfoldApplication", window: "PenfoldWindow", other: "PenfoldWindow", report: Path, tmp_path: Path
) -> None:
    open_and_wait(other, make_pdf(tmp_path / "notes.pdf"))
    application.do_open([Gio.File.new_for_path(str(report))], 1, "")
    process_pending_events()
    assert window.document is not None
    assert window.document.path == report


def test_the_pdf_of_the_window_itself_does_nothing_even_with_changes(
    window: "PenfoldWindow", report: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_and_wait(window, report)
    make_change(window)
    document = window.document
    presented = presented_windows(monkeypatch, window)
    assert window._on_drop(Gtk.DropTarget(), dropped(report), 0, 0)
    window.open_chosen(report)
    process_pending_events()
    assert window.get_visible_dialog() is None  # Nothing is replaced: no question about the unsaved changes.
    assert window.document is document
    assert presented == [window, window]  # Already in front: bringing it there changes nothing.


def test_a_link_to_an_open_pdf_is_the_same_pdf(
    window: "PenfoldWindow", other: "PenfoldWindow", report: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = tmp_path / "link.pdf"
    link.symlink_to(report)
    open_and_wait(other, report)
    presented = presented_windows(monkeypatch, window, other)
    window.open_chosen(link)
    process_pending_events()
    assert presented == [other]
    assert window.document is None
