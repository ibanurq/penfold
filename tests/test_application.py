"""Smoke tests of the interface: the window opens and the actions are there."""

import logging
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw, Gio, GLib, Gtk

from penfold import config
from tests.gtk_helpers import process_pending_events

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication

PROJECT_DIRECTORY = Path(__file__).parent.parent


def test_activating_opens_a_welcome_window_at_the_remembered_size(
    application: "PenfoldApplication", remembered_size: Gio.Settings
) -> None:
    remembered_size.set_int("window-width", 1000)
    remembered_size.set_int("window-height", 750)
    application.activate()
    process_pending_events()
    from penfold.ui.window import PenfoldWindow

    window = application.get_active_window()
    assert isinstance(window, PenfoldWindow)
    assert window.get_title() == "Penfold"
    assert window.stack.get_visible_child_name() == "welcome"
    assert window.get_default_size() == (1000, 750)


def test_activating_again_reuses_the_window(application: "PenfoldApplication") -> None:
    application.activate()
    application.activate()
    process_pending_events()
    assert len(application.get_windows()) == 1


@pytest.mark.parametrize("started_again", [True, False])
def test_only_a_penfold_started_again_hands_over_the_focus(
    application: "PenfoldApplication", monkeypatch: pytest.MonkeyPatch, *, started_again: bool
) -> None:
    handed_over: list[bool] = []
    monkeypatch.setattr("penfold.application.hand_over_focus", lambda: handed_over.append(True))
    monkeypatch.setattr(application, "_focus_allowed", None)
    monkeypatch.setattr(application, "get_is_remote", lambda: started_again)
    # Without options of its own, it goes on: it opens the files it was started with, if any.
    assert application.do_handle_local_options(GLib.VariantDict()) == -1
    assert handed_over == ([True] if started_again else [])


@pytest.mark.parametrize("answer", [True, False, None])
def test_the_log_keeps_what_the_system_answered_to_a_penfold_started_again(
    application: "PenfoldApplication",
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    *,
    answer: bool | None,
) -> None:
    """One sends the answer and the other logs it; nothing on Linux, which gives none (None)."""
    monkeypatch.setattr(application, "_focus_allowed", answer)
    builder = GLib.VariantBuilder(GLib.VariantType("a{sv}"))
    application.do_add_platform_data(builder)
    with caplog.at_level(logging.INFO, "penfold.application"):
        application.do_before_emit(builder.end())
    said = [record.getMessage() for record in caplog.records if record.name == "penfold.application"]
    assert said == (
        [] if answer is None else [f"Penfold was started again; the system let it hand over the focus: {answer}"]
    )


def test_menu_actions_are_enabled(application: "PenfoldApplication") -> None:
    for action in ("about", "donate", "shortcuts", "open", "new-window", "quit"):
        assert application.get_action_enabled(action), action


def test_shortcuts_window_shortcut(application: "PenfoldApplication") -> None:
    assert application.get_accels_for_action("app.shortcuts") == ["<Control>question"]


def test_about_dialog_opens(application: "PenfoldApplication") -> None:
    application.activate()
    application.activate_action("about", None)
    process_pending_events()
    window = application.get_active_window()
    assert isinstance(window, Adw.ApplicationWindow)
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, Adw.AboutDialog)
    assert (dialog.get_version(), dialog.get_license_type()) == (config.VERSION, Gtk.License.GPL_3_0_ONLY)
    assert dialog.get_comments() == ""  # with them, the website hides behind a Details row
    assert dialog.get_website().startswith("https://")
    dialog.force_close()


def test_about_lists_the_libraries_with_their_licenses() -> None:
    from penfold.ui.about import library_licenses

    names = [name for name, _license, _text in library_licenses()]
    # Those the Flatpak brings along, besides those of the GNOME runtime, and the models of Tesseract it includes.
    brought = {"Poppler", "poppler-data", "qpdf", "pikepdf", "pybind11", "lxml", "Pillow", "Deprecated", "wrapt"}
    assert brought | {"Tesseract", "Leptonica", "Tesseract’s models"} <= set(names)
    for _name, license_type, text in library_licenses():
        assert (license_type is Gtk.License.CUSTOM) == (text is not None)  # A text only for those GTK cannot name.


def test_third_party_notices_write_in_bold_what_about_lists() -> None:
    """THIRD-PARTY-NOTICES.md writes in bold exactly the names About lists, so that neither leaves one out."""
    from penfold.ui.about import library_licenses

    listed = {part for name, _license, _text in library_licenses() for part in name.split(" · ")}
    notices = (PROJECT_DIRECTORY / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
    assert set(re.findall(r"\*\*(.+?)\*\*", notices)) == listed
