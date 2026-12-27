"""Open Them in New Windows: Recent, Open… and dropping a PDF, in a window with a document, open a new window."""

import sys
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw, Gio, Gtk

from penfold import config
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import USER_PASSWORD, make_pdf, make_pdf_with_password
from tests.test_document_window import window
from tests.test_open_windows import Chooser, ChosenFile, Focus, dropped, quick_waits
from tests.test_page_editing import make_change
from tests.test_password_question import answer as answer_password
from tests.test_sidebar import open_and_wait

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.window import PenfoldWindow

__all__ = ["quick_waits", "window"]

KEY = "open-in-new-windows"


@pytest.fixture(autouse=True)
def no_window_left(application: "PenfoldApplication") -> Iterator[None]:
    """A test finds only the windows it opens: those left by the tests of other files are closed too, before it."""
    close_windows(application)
    yield
    close_windows(application)


def close_windows(application: "PenfoldApplication") -> None:
    for each in application.get_windows():
        each.destroy()
    process_pending_events()


@pytest.fixture
def in_new_windows() -> Iterator[Gio.Settings]:
    settings = Gio.Settings(schema_id=config.APP_ID)
    settings.set_boolean(KEY, True)
    yield settings
    settings.reset(KEY)


@pytest.fixture
def notes(window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The window shows notes.pdf, with a change not saved, and has the focus."""
    path = make_pdf(tmp_path / "notes.pdf")
    open_and_wait(window, path)
    make_change(window)
    Focus(monkeypatch, window)
    return path


@pytest.fixture
def report(tmp_path: Path) -> Path:
    return make_pdf(tmp_path / "report.pdf", page_count=2)


def others(application: "PenfoldApplication", window: "PenfoldWindow") -> list["PenfoldWindow"]:
    from penfold.ui.window import PenfoldWindow

    return [each for each in application.get_windows() if isinstance(each, PenfoldWindow) and each is not window]


def opened_in_a_new_window(application: "PenfoldApplication", window: "PenfoldWindow", path: Path) -> None:
    """The PDF is shown in one new window, and the window keeps its document, unasked."""
    wait_until(lambda: len(others(application, window)) == 1)
    (new,) = others(application, window)
    assert new.document is not None
    assert new.document.path == path
    assert window.get_visible_dialog() is None
    assert window.document is not None
    assert window.document.file_name == "notes.pdf"


@pytest.mark.usefixtures("notes", "in_new_windows")
def test_a_recent_document_opens_in_a_new_window(
    application: "PenfoldApplication", window: "PenfoldWindow", report: Path
) -> None:
    window.document_opening.open_recent(report)
    opened_in_a_new_window(application, window, report)


@pytest.mark.usefixtures("notes", "in_new_windows")
def test_a_dropped_pdf_opens_in_a_new_window(
    application: "PenfoldApplication", window: "PenfoldWindow", report: Path
) -> None:
    assert window.document_opening._on_drop(Gtk.DropTarget(), dropped(report), 0, 0)
    opened_in_a_new_window(application, window, report)


@pytest.mark.usefixtures("in_new_windows", "quick_waits")
def test_a_pdf_dropped_on_a_window_closed_before_it_has_the_focus_still_opens(
    application: "PenfoldApplication",
    window: "PenfoldWindow",
    report: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The new window waits for this one to have the focus, or for a while: closed meanwhile, it opens all the same."""
    errors: list[BaseException] = []
    monkeypatch.setattr(sys, "excepthook", lambda _kind, error, _trace: errors.append(error))
    open_and_wait(window, make_pdf(tmp_path / "notes.pdf"))
    Focus(monkeypatch, window).give(None)  # The file manager has the focus, as when a PDF is dropped from it.
    assert window.document_opening._on_drop(Gtk.DropTarget(), dropped(report), 0, 0)
    window.close()  # Without changes, it closes at once.
    process_pending_events()
    assert not window.get_visible()
    wait_until(lambda: len(others(application, window)) == 1 or bool(errors))
    assert errors == []
    (new,) = others(application, window)
    assert new.document is not None
    assert new.document.path == report


@pytest.mark.usefixtures("notes", "in_new_windows")
def test_open_asks_nothing_and_opens_in_a_new_window(
    application: "PenfoldApplication", window: "PenfoldWindow", report: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[str] = []
    monkeypatch.setattr("penfold.application.pdf_file_dialog", lambda _title: Chooser(shown))
    monkeypatch.setattr(application, "get_active_window", lambda: window)
    application.activate_action("open", None)
    process_pending_events()
    assert shown == ["chooser"]  # Nothing is replaced: no question first.
    application._on_open_chosen(ChosenFile(report), None, window)  # type: ignore[arg-type]
    opened_in_a_new_window(application, window, report)


@pytest.mark.usefixtures("in_new_windows")
def test_the_welcome_page_opens_in_its_own_window(
    application: "PenfoldApplication", window: "PenfoldWindow", report: Path
) -> None:
    window.document_opening.open_recent(report)
    process_pending_events()
    assert window.document is not None
    assert window.document.path == report
    assert others(application, window) == []


@pytest.mark.usefixtures("notes")
def test_with_the_option_off_the_document_is_replaced_as_before(
    application: "PenfoldApplication", window: "PenfoldWindow", report: Path
) -> None:
    from tests.test_page_editing import answer, unsaved_question

    window.document_opening.open_recent(report)
    answer(unsaved_question(window), "discard")
    assert window.document is not None
    assert window.document.path == report
    assert others(application, window) == []


@pytest.mark.usefixtures("notes", "in_new_windows")
def test_a_pdf_that_cannot_be_opened_says_so_here_and_leaves_no_window(
    application: "PenfoldApplication", window: "PenfoldWindow", tmp_path: Path
) -> None:
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"Not a PDF")
    window.document_opening.open_recent(broken)
    process_pending_events()
    message = window.get_visible_dialog()
    assert isinstance(message, Adw.AlertDialog)
    assert message.get_heading() == "This file is not a PDF"
    assert others(application, window) == []


@pytest.mark.usefixtures("notes", "in_new_windows")
def test_a_password_is_asked_here_and_the_pdf_opens_in_a_new_window_once_typed(
    application: "PenfoldApplication", window: "PenfoldWindow", tmp_path: Path
) -> None:
    secret = make_pdf_with_password(tmp_path / "secret.pdf", "print_lowres")
    window.document_opening.open_recent(secret)
    process_pending_events()
    question = window.get_visible_dialog()
    assert isinstance(question, Adw.AlertDialog)
    assert others(application, window) == []  # None yet: Cancel would leave no empty window.
    answer_password(question, USER_PASSWORD)
    wait_until(lambda: len(others(application, window)) == 1)
    (new,) = others(application, window)
    assert new.document is not None
    assert new.document.path == secret


@pytest.mark.usefixtures("notes", "in_new_windows")
def test_cancelling_the_password_leaves_no_window(
    application: "PenfoldApplication", window: "PenfoldWindow", tmp_path: Path
) -> None:
    window.document_opening.open_recent(make_pdf_with_password(tmp_path / "secret.pdf", "print_lowres"))
    process_pending_events()
    question = window.get_visible_dialog()
    assert isinstance(question, Adw.AlertDialog)
    question.emit("response", "cancel")
    question.close()
    process_pending_events()
    assert others(application, window) == []
