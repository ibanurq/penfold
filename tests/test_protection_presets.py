"""Presets in "Protection and Initial View": loading one into the blocks, and saving what they show."""

import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw, Gtk

from penfold.document.initial_view import InitialView, Panel, Zoom
from penfold.document.protection import Allowed, Protection
from penfold.ui.presets import Preset, Presets
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import OWNER_PASSWORD, make_pdf, make_pdf_with_permissions
from tests.test_document_window import window
from tests.test_password_question import answer
from tests.test_properties import descendants
from tests.test_protection_dialog import PAGE_COUNT, open_dialog, protection_summary, summary, type_twice

if TYPE_CHECKING:
    from penfold.ui.dialogs.protection_dialog import PenfoldProtectionDialog
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]

OFFICE = Preset(
    protection=Protection("abre", "oficina", Allowed(copy=False, assemble=False)),
    view=InitialView(panel=Panel.BOOKMARKS, zoom=Zoom.FIT_WIDTH),
    page=4,
)


def question(window: "PenfoldWindow") -> Adw.AlertDialog:
    """The question asked over the dialogue."""
    process_pending_events()
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, Adw.AlertDialog)
    return dialog


def respond(dialog: Adw.AlertDialog, response: str) -> None:
    """Click the button of a response, as the user does: it closes the question before answering."""
    label = dialog.get_response_label(response)
    [button] = [
        widget for widget in descendants(dialog) if isinstance(widget, Gtk.Button) and widget.get_label() == label
    ]
    button.emit("clicked")
    wait_until(lambda: dialog.get_root() is None)
    process_pending_events()


def name_entry(dialog: Adw.AlertDialog) -> tuple[Gtk.Entry, Gtk.Label]:
    """The box for the name and the line about the characters it cannot have."""
    box = dialog.get_extra_child()
    assert box is not None
    entry, forbidden = list(box)
    assert isinstance(entry, Gtk.Entry)
    assert isinstance(forbidden, Gtk.Label)
    return entry, forbidden


def listed(dialog: "PenfoldProtectionDialog") -> list[str]:
    model = dialog.load_row.get_model()
    assert isinstance(model, Gtk.StringList)
    return [model.get_string(position) or "" for position in range(model.get_n_items())]


def loaded(dialog: "PenfoldProtectionDialog") -> str:
    return listed(dialog)[dialog.load_row.get_selected()]


def test_with_none_saved_the_list_says_so_but_its_folder_opens(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch, presets_folder: Path
) -> None:
    from penfold.ui.dialogs import protection_dialog

    opened: list[Path] = []
    monkeypatch.setattr(protection_dialog, "open_folder", lambda folder, _parent: opened.append(folder))
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    assert not dialog.load_row.get_visible()
    row = dialog.no_presets_row
    assert row.get_visible()
    assert (row.get_title(), row.get_subtitle()) == ("Load Preset", "None saved yet")
    [button] = [widget for widget in descendants(row) if isinstance(widget, Gtk.Button)]
    assert button.get_tooltip_text() == "Open the presets folder"
    assert button.is_sensitive()
    button.emit("clicked")
    assert opened == [presets_folder]
    assert dialog.save_row.get_sensitive()


def test_saving_asks_for_the_name_and_warns_of_the_passwords(
    window: "PenfoldWindow", tmp_path: Path, presets_folder: Path
) -> None:
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    opening = dialog.opening_page
    opening.require_row.set_active(True)
    type_twice((opening.password_row, opening.repeat_row), "abre", "abre")
    dialog.save_row.emit("activated")
    asked = question(window)
    assert asked.get_heading() == "Save Preset"
    assert asked.get_body() == "Passwords are saved unencrypted: anyone with the file can read them."
    entry, forbidden = name_entry(asked)
    assert entry.get_placeholder_text() == "Name"
    assert not asked.get_response_enabled("save")
    entry.set_text("Clientes: sí")
    assert forbidden.get_visible()
    characters = "\u00a0".join('/\\:*?"<>|')  # Kept together on one line.
    assert forbidden.get_label() == f"The name cannot contain these characters: {characters}"
    assert not asked.get_response_enabled("save")
    entry.set_text(" Clientes ")
    assert not forbidden.get_visible()
    assert asked.get_response_enabled("save")
    respond(asked, "save")
    assert Presets(presets_folder).load("Clientes").protection == Protection(opening_password="abre")
    assert dialog.load_row.get_visible()
    assert listed(dialog) == ["None", "Clientes"]
    assert loaded(dialog) == "Clientes"  # What the blocks show now.


def test_the_line_in_red_says_why_windows_does_not_allow_a_name(window: "PenfoldWindow", tmp_path: Path) -> None:
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    dialog.save_row.emit("activated")
    asked = question(window)
    entry, why_not = name_entry(asked)
    for typed, line in [
        ("C", None),
        ("CO", None),
        ("CON", "Windows does not allow this name"),
        ("CONT", None),
        ("CONTABILIDAD", None),
        ("nul.oficina", "Windows does not allow this name"),
        ("Oficina.", "The name cannot end in a period"),
        ("Oficina.2", None),
        ("", None),
    ]:
        entry.set_text(typed)
        assert why_not.get_visible() == (line is not None), typed
        if line is not None:
            assert why_not.get_label() == line
        assert asked.get_response_enabled("save") == (typed != "" and line is None), typed
    respond(asked, "cancel")


def test_without_passwords_saving_does_not_warn(window: "PenfoldWindow", tmp_path: Path) -> None:
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    dialog.save_row.emit("activated")
    asked = question(window)
    assert asked.get_body() == ""
    respond(asked, "cancel")
    assert not dialog.load_row.get_visible()


def test_saving_is_greyed_out_as_applying_is(window: "PenfoldWindow", tmp_path: Path) -> None:
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    page = dialog.permissions_page
    type_twice((page.password_row, page.repeat_row), "oficina", "ofi")
    assert not dialog.save_row.get_sensitive()
    page.repeat_row.set_text("oficina")
    assert dialog.save_row.get_sensitive()


def test_a_preset_is_loaded_into_the_blocks_and_applied(
    window: "PenfoldWindow", tmp_path: Path, presets_folder: Path
) -> None:
    Presets(presets_folder).save("Oficina", OFFICE)
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf", PAGE_COUNT))
    assert listed(dialog) == ["None", "Oficina"]
    assert loaded(dialog) == "None"
    dialog.load_row.set_selected(1)
    assert loaded(dialog) == "Oficina"
    assert dialog.opening_page.require_row.get_active()
    assert dialog.opening_page.password_row.get_text() == "abre"
    assert dialog.permissions_page.repeat_row.get_text() == "oficina"
    assert not dialog.permissions_page.switches["copy"].get_active()
    assert protection_summary(dialog)["Not Allowed"] == "Copy or Extract Text and Images\nAssemble Pages"
    assert summary(dialog) == ["Panel: bookmarks", "Initial page: 4", "Zoom: fit width"]
    assert dialog.initial_view_page.page_row.get_value() == 4
    dialog.apply()
    process_pending_events()
    document = window.document
    assert document is not None
    assert document.protection == OFFICE.protection
    assert document.initial_view.panel is Panel.BOOKMARKS
    assert document.initial_view.page == document.pages[3].source_index


def test_a_page_the_document_has_not_opens_at_the_first(
    window: "PenfoldWindow", tmp_path: Path, presets_folder: Path
) -> None:
    Presets(presets_folder).save("Oficina", OFFICE)
    dialog = open_dialog(window, make_pdf(tmp_path / "short.pdf", 3))
    dialog.load_row.set_selected(1)
    assert summary(dialog) == ["Panel: bookmarks", "Zoom: fit width"]
    assert dialog.view.page is None


def test_the_page_is_saved_by_its_number(window: "PenfoldWindow", tmp_path: Path, presets_folder: Path) -> None:
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf", PAGE_COUNT))
    dialog.initial_view_page.page_row.set_value(2)
    dialog.save_preset("Segunda")
    assert Presets(presets_folder).load("Segunda").page == 2
    dialog.initial_view_page.page_row.set_value(1)
    dialog.save_preset("Primera")
    assert Presets(presets_folder).load("Primera").page is None  # None asked, as the PDF.


def test_changing_something_by_hand_shows_none_and_the_same_can_be_loaded_again(
    window: "PenfoldWindow", tmp_path: Path, presets_folder: Path
) -> None:
    Presets(presets_folder).save("Oficina", OFFICE)
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf", PAGE_COUNT))
    dialog.load_row.set_selected(1)
    switch = dialog.permissions_page.switches["copy"]
    switch.set_active(True)
    assert loaded(dialog) == "None"
    dialog.load_row.set_selected(1)
    assert not switch.get_active()
    dialog.initial_view_page.full_screen_row.set_active(True)
    assert loaded(dialog) == "None"
    dialog.load_row.set_selected(0)  # None loads nothing.
    assert dialog.initial_view_page.full_screen_row.get_active()


def test_a_locked_document_asks_for_the_permissions_password_to_load(
    window: "PenfoldWindow", tmp_path: Path, presets_folder: Path
) -> None:
    Presets(presets_folder).save("Abierta", Preset())
    dialog = open_dialog(window, make_pdf_with_permissions(tmp_path / "locked.pdf", "print_lowres"))
    dialog.load_row.set_selected(1)
    asked = question(window)
    assert asked.get_heading() == "Permissions Password"
    asked.emit("response", "cancel")
    wait_until(lambda: window.get_visible_dialog() is dialog)
    assert loaded(dialog) == "None"
    assert protection_summary(dialog)["Permissions Password"] == "Yes"
    dialog.load_row.set_selected(1)
    answer(question(window), OWNER_PASSWORD)
    wait_until(lambda: loaded(dialog) == "Abierta")
    assert protection_summary(dialog) == {
        "Opening Password": "No",
        "Permissions Password": "No",
        "Permissions": "Unrestricted",
    }


def test_a_locked_document_asks_for_the_permissions_password_to_save(window: "PenfoldWindow", tmp_path: Path) -> None:
    dialog = open_dialog(window, make_pdf_with_permissions(tmp_path / "locked.pdf", "print_lowres"))
    assert dialog.save_row.get_sensitive()
    dialog.save_row.emit("activated")
    answer(question(window), OWNER_PASSWORD)
    wait_until(lambda: question(window).get_heading() == "Save Preset")
    assert question(window).get_body() == "Passwords are saved unencrypted: anyone with the file can read them."


def test_a_preset_that_cannot_be_loaded_says_so(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch, presets_folder: Path
) -> None:
    (presets_folder / "Rota.json").write_text(json.dumps({"format": 99}), encoding="utf-8")
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    toasts: list[str] = []
    monkeypatch.setattr(dialog.toasts, "add_toast", lambda toast: toasts.append(toast.get_title()))
    dialog.load_row.set_selected(1)
    assert toasts == ["“Rota” could not be loaded"]
    assert loaded(dialog) == "None"


def test_a_name_already_saved_asks_whether_to_replace_it(
    window: "PenfoldWindow", tmp_path: Path, presets_folder: Path
) -> None:
    presets = Presets(presets_folder)
    presets.save("Clientes", OFFICE)
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    dialog._save_preset_as("clientes")
    asked = question(window)
    assert asked.get_heading() == "Replace “Clientes”?"
    assert asked.get_body() == "A preset with this name already exists."
    assert asked.get_response_label("replace") == "_Replace"
    assert asked.get_response_appearance("replace") == Adw.ResponseAppearance.DESTRUCTIVE
    respond(asked, "cancel")
    assert presets.load("Clientes") == OFFICE
    dialog._save_preset_as("clientes")
    respond(question(window), "replace")
    assert presets.names() == ["clientes"]
    assert presets.load("clientes") == Preset()


def test_the_list_follows_the_folder(window: "PenfoldWindow", tmp_path: Path, presets_folder: Path) -> None:
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    Presets(presets_folder).save("Copiada", Preset())
    wait_until(dialog.load_row.get_visible)
    assert listed(dialog) == ["None", "Copiada"]
    (presets_folder / "Copiada.json").unlink()
    wait_until(dialog.no_presets_row.get_visible)
