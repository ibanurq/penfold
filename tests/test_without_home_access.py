"""Without access to the home folder (in the Flatpak), everything of the history is greyed out and changes nothing."""

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw, Gio

from penfold import config
from penfold.ui.document_view import Fit, ReadingPosition
from penfold.ui.recent_documents import RecentDocuments, recent_documents
from tests.gtk_helpers import process_pending_events
from tests.sample_pdfs import make_pdf
from tests.test_document_window import open_and_wait
from tests.test_preferences import settings

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.preferences_dialog import PenfoldPreferencesDialog
    from penfold.ui.window import PenfoldWindow

__all__ = ["settings"]

POSITION = ReadingPosition(page=4, depth=0.25, fit=Fit.MANUAL, zoom=1.6)


@pytest.fixture
def kept(history_file: Path, tmp_path: Path) -> Iterator[RecentDocuments]:
    """A history kept while there was access, with two documents that still exist; empty again afterwards.

    It is made with access, as it was when written: the one Penfold sees is made by each window or dialogue.
    """
    history_file.unlink(missing_ok=True)
    history = RecentDocuments(lambda: 10, history_file)
    history.remember(make_pdf(tmp_path / "second.pdf", 8))
    history.remember(make_pdf(tmp_path / "first.pdf", 8), POSITION)
    yield history
    history_file.unlink(missing_ok=True)


@pytest.fixture
def window(
    kept: RecentDocuments,  # noqa: ARG001
    without_home_access: None,  # noqa: ARG001
    application: "PenfoldApplication",
) -> Iterator["PenfoldWindow"]:
    """A window made without access to the home folder, with a history kept before."""
    from penfold.ui.window import PenfoldWindow

    new_window = PenfoldWindow(application)
    new_window.set_default_size(900, 700)
    new_window.present()
    process_pending_events()
    yield new_window
    dialog = new_window.get_visible_dialog()
    if dialog is not None:
        dialog.force_close()
    new_window.destroy()
    process_pending_events()


def test_the_clock_and_recent_are_grey(window: "PenfoldWindow") -> None:
    action = window.lookup_action("recent-documents")
    assert action is not None
    assert (window.recent_button.get_sensitive(), action.get_enabled()) == (False, False)


def test_the_last_document_does_not_open(window: "PenfoldWindow", settings: Gio.Settings) -> None:
    settings.set_boolean("open-last-document", True)
    assert not window.document_opening.open_last_document()
    process_pending_events()
    assert (window.document, window.stack.get_visible_child_name()) == (None, "welcome")
    settings.set_boolean("open-last-document", False)  # Off, as in all tests (conftest).


def test_a_document_opens_at_the_start_and_is_not_remembered(
    window: "PenfoldWindow", kept: RecentDocuments, history_file: Path, tmp_path: Path
) -> None:
    written = history_file.read_text(encoding="utf-8")
    assert open_and_wait(window, tmp_path / "first.pdf")  # Kept with a position.
    process_pending_events()
    assert window.document_view.current_page == 0
    assert open_and_wait(window, make_pdf(tmp_path / "third.pdf"))  # Replacing the first one, which is not kept.
    window.close()
    process_pending_events()
    assert history_file.read_text(encoding="utf-8") == written
    assert kept.position(tmp_path / "first.pdf") == POSITION


@pytest.fixture
def dialog(
    kept: RecentDocuments,  # noqa: ARG001
    without_home_access: None,  # noqa: ARG001
    application: "PenfoldApplication",
) -> Iterator["PenfoldPreferencesDialog"]:
    """Preferences opened without access to the home folder, with a history kept before."""
    from penfold.ui.preferences_dialog import PenfoldPreferencesDialog

    application.activate()
    application.activate_action("preferences", None)
    process_pending_events()
    window = application.get_active_window()
    assert isinstance(window, Adw.ApplicationWindow)
    preferences = window.get_visible_dialog()
    assert isinstance(preferences, PenfoldPreferencesDialog)
    yield preferences
    preferences.force_close()


def test_preferences_say_why_the_history_is_greyed_out(dialog: "PenfoldPreferencesDialog") -> None:
    assert dialog.history_group.get_description() == "Penfold has no access to your home folder"


def test_the_number_and_the_options_under_it_are_greyed_out_and_off(
    dialog: "PenfoldPreferencesDialog", settings: Gio.Settings
) -> None:
    settings.set_boolean("open-last-document", True)
    rows = (dialog.position_row, dialog.last_document_row)
    assert (dialog.documents_row.get_sensitive(), dialog.documents_row.get_value()) == (False, 0)
    assert [(row.get_sensitive(), row.get_active()) for row in rows] == [(False, False), (False, False)]
    # The settings keep their values, for when the access comes back.
    assert settings.get_int("remembered-documents") == 10
    assert (settings.get_boolean("remember-position"), settings.get_boolean("open-last-document")) == (True, True)
    settings.set_int("remembered-documents", 15)  # Changed elsewhere: the row stays greyed out at 0.
    assert (dialog.documents_row.get_sensitive(), dialog.documents_row.get_value()) == (False, 0)
    assert [(row.get_sensitive(), row.get_active()) for row in rows] == [(False, False), (False, False)]
    settings.set_boolean("open-last-document", False)  # Off, as in all tests (conftest).


def test_clear_history_can_still_clear_what_was_kept(dialog: "PenfoldPreferencesDialog", history_file: Path) -> None:
    assert dialog.clear_history_row.get_sensitive()
    dialog.clear_history_row.emit("activated")
    process_pending_events()
    root = dialog.get_root()
    assert isinstance(root, Adw.ApplicationWindow)
    question = root.get_visible_dialog()
    assert isinstance(question, Adw.AlertDialog)
    question.emit("response", "clear")
    question.force_close()
    assert not history_file.exists()
    assert not dialog.clear_history_row.get_sensitive()


def test_with_access_the_history_says_nothing(application: "PenfoldApplication") -> None:  # noqa: ARG001
    from penfold.ui.preferences_dialog import PenfoldPreferencesDialog

    preferences = PenfoldPreferencesDialog()
    assert preferences.history_group.get_description() == ""
    assert preferences.documents_row.get_sensitive()
    assert recent_documents(Gio.Settings(schema_id=config.APP_ID)).reopens
