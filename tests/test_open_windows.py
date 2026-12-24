"""The windows: a PDF already open in a window is not opened twice, that window comes to the front instead."""

import os
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw, Gdk, Gio, Gtk

from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import make_pdf
from tests.test_document_window import window
from tests.test_page_editing import make_change
from tests.test_sidebar import open_and_wait

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]

ALREADY_OPEN = "This document is already open in another window"


@pytest.fixture(autouse=True)
def quick_waits(application: "PenfoldApplication", monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ARG001
    """The waits for the focus are shortened: the tests say themselves when a window has it."""
    from penfold.ui import document_opening

    monkeypatch.setattr(document_opening, "FOCUS_WAIT_MS", 50)
    monkeypatch.setattr(document_opening, "FORWARD_CHECK_MS", 50)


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


class Focus:
    """Which window has the focus, as the desktop says: the first one, and the one brought to the front, unless refused.

    Without a window manager the virtual display says nothing reliable about it.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *windows: "PenfoldWindow", refused: bool = False) -> None:
        self.presented: list[PenfoldWindow] = []
        self.active: PenfoldWindow | None = windows[0]
        self.refused = refused
        for each in windows:
            monkeypatch.setattr(each, "present", lambda each=each: self._present(each))
            monkeypatch.setattr(each, "is_active", lambda each=each: each is self.active)

    def give(self, window: "PenfoldWindow | None") -> None:
        self.active = window
        if window is not None:
            window.notify("is-active")

    def _present(self, window: "PenfoldWindow") -> None:
        self.presented.append(window)
        if not self.refused:
            self.active = window


def toasts_of(monkeypatch: pytest.MonkeyPatch, window: "PenfoldWindow") -> list[Adw.Toast]:
    toasts: list[Adw.Toast] = []
    monkeypatch.setattr(window.toast_overlay, "add_toast", toasts.append)
    return toasts


def dropped(path: Path) -> Gdk.FileList:
    return Gdk.FileList.new_from_list([Gio.File.new_for_path(str(path))])


def test_a_recent_document_open_in_another_window_brings_that_window_to_the_front(
    window: "PenfoldWindow", other: "PenfoldWindow", report: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_and_wait(other, report)
    focus = Focus(monkeypatch, window, other)
    window.document_opening.open_recent(report)
    wait_until(lambda: focus.presented == [other])
    assert window.document is None


def test_a_pdf_open_in_another_window_dropped_brings_that_window_to_the_front(
    window: "PenfoldWindow", other: "PenfoldWindow", report: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_and_wait(window, make_pdf(tmp_path / "notes.pdf"))
    open_and_wait(other, report)
    focus = Focus(monkeypatch, window, other)
    assert window.document_opening._on_drop(Gtk.DropTarget(), dropped(report), 0, 0)
    wait_until(lambda: focus.presented == [other])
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
    focus = Focus(monkeypatch, window, other)
    application._on_open_chosen(ChosenFile(report), None, window)  # type: ignore[arg-type]
    wait_until(lambda: focus.presented == [other])
    assert window.document is None


def test_after_open_the_window_is_brought_once_this_one_has_the_focus_back(
    application: "PenfoldApplication",
    window: "PenfoldWindow",
    other: "PenfoldWindow",
    report: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GNOME brings a window forward only when asked from the one with the focus: back from the file chooser."""
    from penfold.ui import document_opening

    monkeypatch.setattr(document_opening, "FOCUS_WAIT_MS", 10_000)
    open_and_wait(other, report)
    focus = Focus(monkeypatch, window, other)
    focus.give(None)  # The file chooser has it.
    application._on_open_chosen(ChosenFile(report), None, window)  # type: ignore[arg-type]
    process_pending_events()
    assert focus.presented == []
    focus.give(window)
    wait_until(lambda: focus.presented == [other])


def test_without_the_focus_back_the_window_is_asked_for_after_a_while(
    window: "PenfoldWindow", other: "PenfoldWindow", report: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_and_wait(other, report)
    focus = Focus(monkeypatch, window, other)
    focus.give(None)  # A PDF dropped from the file manager, which keeps the focus.
    assert window.document_opening._on_drop(Gtk.DropTarget(), dropped(report), 0, 0)
    wait_until(lambda: focus.presented == [other])


def test_when_the_desktop_refuses_a_toast_offers_to_show_the_window(
    window: "PenfoldWindow", other: "PenfoldWindow", report: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_and_wait(other, report)
    focus = Focus(monkeypatch, window, other, refused=True)
    toasts = toasts_of(monkeypatch, window)
    window.document_opening.open_recent(report)
    wait_until(lambda: bool(toasts))
    (toast,) = toasts
    assert (toast.get_title(), toast.get_button_label()) == (ALREADY_OPEN, "_Show")
    toast.emit("button-clicked")
    assert focus.presented == [other, other]  # The click is the user's own: the desktop lets it come forward.


def test_no_toast_when_the_window_comes_to_the_front(
    window: "PenfoldWindow", other: "PenfoldWindow", report: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from penfold.ui import document_opening

    open_and_wait(other, report)
    focus = Focus(monkeypatch, window, other)
    toasts = toasts_of(monkeypatch, window)
    window.document_opening.open_recent(report)
    wait_until(lambda: focus.presented == [other])
    done = []
    document_opening.GLib.timeout_add(document_opening.FORWARD_CHECK_MS * 3, lambda: done.append(True))
    wait_until(lambda: bool(done))
    assert toasts == []


def test_open_with_a_pdf_already_open_brings_its_window_to_the_front(
    application: "PenfoldApplication",
    window: "PenfoldWindow",
    other: "PenfoldWindow",
    report: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    open_and_wait(other, report)
    focus = Focus(monkeypatch, window, other)
    windows = len(application.get_windows())
    application.do_open([Gio.File.new_for_path(str(report))], 1, "")
    process_pending_events()
    assert focus.presented == [other]
    assert window.document is None  # The empty window stays empty, and no window is added.
    assert len(application.get_windows()) == windows


@pytest.fixture
def behind(window: "PenfoldWindow", other: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Focus:
    """The window is empty, and behind the other one, which shows notes.pdf."""
    open_and_wait(other, make_pdf(tmp_path / "notes.pdf"))
    return Focus(monkeypatch, other, window)


def test_open_with_a_pdf_not_open_uses_an_empty_window_brought_to_the_front(
    application: "PenfoldApplication", window: "PenfoldWindow", behind: Focus, report: Path
) -> None:
    application.do_open([Gio.File.new_for_path(str(report))], 1, "")
    process_pending_events()
    assert window.document is not None
    assert window.document.path == report
    assert behind.presented == [window]


@pytest.fixture
def brought(monkeypatch: pytest.MonkeyPatch) -> list[Gtk.Window]:
    """The windows brought to the front as each system needs it: on Windows, GTK alone may leave them behind."""
    windows: list[Gtk.Window] = []
    monkeypatch.setattr("penfold.application.bring_to_front", windows.append)
    return windows


def test_what_the_desktop_opens_is_brought_to_the_front_as_the_system_needs(
    application: "PenfoldApplication", window: "PenfoldWindow", brought: list[Gtk.Window], report: Path
) -> None:
    opened = Gio.File.new_for_path(str(report))
    application.do_open([opened], 1, "")  # In the empty window.
    assert brought == [window]
    application.do_open([opened], 1, "")  # Open already.
    assert brought == [window, window]
    new = application.new_window()  # As for another one, without an empty window.
    assert brought == [window, window, new]
    new.destroy()


def test_penfold_started_again_without_files_is_brought_to_the_front_as_the_system_needs(
    application: "PenfoldApplication", window: "PenfoldWindow", brought: list[Gtk.Window]
) -> None:
    application.do_activate()
    assert brought == [application.get_active_window()]
    assert window in application.get_windows()


def test_open_with_several_pdfs_merges_them_in_an_empty_window_brought_to_the_front(
    application: "PenfoldApplication", window: "PenfoldWindow", behind: Focus, report: Path, tmp_path: Path
) -> None:
    files = [Gio.File.new_for_path(str(path)) for path in (report, tmp_path / "notes.pdf")]
    application.do_open(files, len(files), "")
    process_pending_events()
    assert window.get_visible_dialog() is not None
    assert behind.presented == [window]


def test_the_pdf_of_the_window_itself_does_nothing_even_with_changes(
    window: "PenfoldWindow", report: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_and_wait(window, report)
    make_change(window)
    document = window.document
    focus = Focus(monkeypatch, window)
    toasts = toasts_of(monkeypatch, window)
    assert window.document_opening._on_drop(Gtk.DropTarget(), dropped(report), 0, 0)
    window.document_opening.open_chosen(report)
    process_pending_events()
    assert window.get_visible_dialog() is None  # Nothing is replaced: no question about the unsaved changes.
    assert window.document is document
    assert (focus.presented, toasts) == ([], [])


def test_a_link_to_an_open_pdf_is_the_same_pdf(
    window: "PenfoldWindow", other: "PenfoldWindow", report: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = tmp_path / "link.pdf"
    link.symlink_to(report)
    open_and_wait(other, report)
    focus = Focus(monkeypatch, window, other)
    window.document_opening.open_chosen(link)
    wait_until(lambda: focus.presented == [other])
    assert window.document is None


def test_pdfs_the_system_does_not_number_are_told_apart_by_their_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As on Windows in some network folders, where every file has 0 for its number: two PDFs there are not the same."""
    from penfold.ui.window import same_file

    first, second = make_pdf(tmp_path / "first.pdf"), make_pdf(tmp_path / "second.pdf")
    stat = Path.stat

    def unnumbered(path: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        found = stat(path, follow_symlinks=follow_symlinks)
        return os.stat_result((found.st_mode, 0, *found[2:7], int(found.st_atime), int(found.st_mtime), 0))

    monkeypatch.setattr(Path, "stat", unnumbered)
    assert first.stat().st_ino == 0
    assert not same_file(first, second)
    assert same_file(first, Path(str(first)))


class Chooser:
    """The file chooser of Open…: it only notes that it was shown."""

    def __init__(self, shown: list[str]) -> None:
        self.shown = shown

    def open(self, *_arguments: object) -> None:
        self.shown.append("chooser")


def test_open_asks_about_unsaved_changes_before_the_file_chooser(
    application: "PenfoldApplication", window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before looking for a PDF, maybe far away, not after (the user's decision): Cancel leaves the chooser unopened."""
    from tests.test_page_editing import answer, unsaved_question

    shown: list[str] = []
    monkeypatch.setattr("penfold.application.pdf_file_dialog", lambda _title: Chooser(shown))
    monkeypatch.setattr(application, "get_active_window", lambda: window)
    open_and_wait(window, make_pdf(tmp_path / "notes.pdf"))
    make_change(window)
    application.activate_action("open", None)
    process_pending_events()
    assert shown == []
    answer(unsaved_question(window), "cancel")
    assert shown == []
    application.activate_action("open", None)
    process_pending_events()
    answer(unsaved_question(window), "discard")
    assert shown == ["chooser"]


def test_open_asks_nothing_more_for_a_pdf_open_in_another_window(
    application: "PenfoldApplication",
    window: "PenfoldWindow",
    other: "PenfoldWindow",
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = make_pdf(tmp_path / "report.pdf")
    open_and_wait(window, make_pdf(tmp_path / "notes.pdf"))
    make_change(window)
    open_and_wait(other, report)
    focus = Focus(monkeypatch, window, other)
    application._on_open_chosen(ChosenFile(report), None, window)  # type: ignore[arg-type]
    wait_until(lambda: focus.presented == [other])
    assert window.get_visible_dialog() is None  # Nothing is replaced here.
    assert window.document is not None
    assert window.document.file_name == "notes.pdf"
