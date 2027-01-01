"""The "Protection and Initial View" dialogue: it shows the initial view, and applies what is chosen as one edit."""

from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf
import pytest
from gi.repository import Adw, Gio, Gtk

from penfold.document.document import OpenDocument
from penfold.document.initial_view import InitialView, Layout, Panel, Zoom
from penfold.document.protection import Allowed, Protection
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import OWNER_PASSWORD, make_pdf, make_pdf_with_password, make_pdf_with_permissions
from tests.test_document_window import action_enabled, open_and_wait, window
from tests.test_password_question import answer, asked
from tests.test_properties import descendants

if TYPE_CHECKING:
    from penfold.ui.dialogs.protection_dialog import PenfoldProtectionDialog
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]

PAGE_COUNT = 5


@pytest.fixture
def viewed_pdf(tmp_path: Path) -> Path:
    """Five pages, opening with the thumbnails on the third page, at the zoom that fits its width."""
    path = make_pdf(tmp_path / "viewed.pdf", PAGE_COUNT)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.Root.PageMode = pikepdf.Name.UseThumbs
        pdf.Root.OpenAction = pikepdf.Array([pdf.pages[2].obj, pikepdf.Name.FitH, None])
        pdf.save(path)
    return path


def open_dialog(window: "PenfoldWindow", path: Path) -> "PenfoldProtectionDialog":
    from penfold.ui.dialogs.protection_dialog import PenfoldProtectionDialog

    assert open_and_wait(window, path)
    window.activate_action("win.protection", None)
    process_pending_events()
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldProtectionDialog)
    return dialog


def summary(dialog: "PenfoldProtectionDialog") -> list[str]:
    return (dialog.summary.view_row.get_subtitle() or "").split("\n")


def test_it_is_near_the_end_of_the_document_menu(window: "PenfoldWindow") -> None:
    """With Sign Digitally, between what works on the pages and Properties."""
    [button] = [
        widget
        for widget in descendants(window.document_header)
        if isinstance(widget, Gtk.MenuButton) and widget.get_icon_name() == "view-more-symbolic"
    ]
    menu = button.get_menu_model()
    assert menu is not None
    groups = []
    for place in range(menu.get_n_items()):
        group = menu.get_item_link(place, Gio.MENU_LINK_SECTION)
        assert group is not None
        actions = [group.get_item_attribute_value(index, "action") for index in range(group.get_n_items())]
        groups.append([action.get_string() for action in actions if action is not None])
    assert groups[-3:] == [
        ["win.recognize-text", "win.reduce-size"],
        ["win.protection", "win.sign"],
        ["win.properties"],
    ]
    assert not action_enabled(window, "protection")  # Without a document.


def test_it_shows_the_initial_view_of_the_document(window: "PenfoldWindow", viewed_pdf: Path) -> None:
    from penfold.ui.dialogs.protection_dialog import GENERAL

    dialog = open_dialog(window, viewed_pdf)
    assert dialog.blocks.get_visible_child_name() == GENERAL
    assert summary(dialog) == ["Panel: thumbnails", "Initial page: 3", "Zoom: fit width"]
    page = dialog.initial_view_page
    assert page.panel_row.get_selected() == 3  # Thumbnails.
    assert page.page_row.get_value() == 3
    assert page.zoom_row.get_selected() == 2  # Fit Width.
    assert not page.percentage_row.get_sensitive()
    assert not page.cover_row.get_sensitive()


def test_without_an_initial_view_the_reader_chooses(window: "PenfoldWindow", tmp_path: Path) -> None:
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    assert summary(dialog) == ["The Reader’s Choice"]
    dialog.initial_view_page.page_row.set_value(2)
    assert summary(dialog) == ["Initial page: 2"]
    dialog.initial_view_page.page_row.set_value(1)  # The first page, as when none is asked.
    assert summary(dialog) == ["The Reader’s Choice"]
    assert dialog.initial_view_page.panel_row.get_selected() == 0  # Not Set.
    dialog.initial_view_page.panel_row.set_selected(1)
    assert summary(dialog) == ["Panel: none"]


def test_the_summary_follows_what_is_chosen(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.ui.dialogs.protection_dialog import INITIAL_VIEW

    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf", PAGE_COUNT))
    dialog.show_block(INITIAL_VIEW)
    assert dialog.blocks.get_visible_child_name() == INITIAL_VIEW
    assert dialog.content_page.get_title() == "Initial View"
    page = dialog.initial_view_page
    page.zoom_row.set_selected(3)  # Percentage.
    assert page.percentage_row.get_sensitive()
    page.percentage_row.set_value(150)
    page.layout_row.set_selected(4)  # Two pages, continuous.
    assert page.cover_row.get_sensitive()
    page.cover_row.set_active(True)
    page.page_row.set_value(4)
    page.full_screen_row.set_active(True)
    page.hide_controls_row.set_active(True)
    page.title_row.set_active(True)
    assert summary(dialog) == [
        "Full screen",
        "Initial page: 4",
        "Zoom: 150%",
        "Layout: two pages, continuous",
        "First page alone",
        "Reader controls hidden",
        "Document title instead of file name",
    ]


def test_apply_makes_one_edit_that_can_be_undone(window: "PenfoldWindow", viewed_pdf: Path) -> None:
    dialog = open_dialog(window, viewed_pdf)
    document = window.document
    assert isinstance(document, OpenDocument)
    before = document.initial_view
    page = dialog.initial_view_page
    page.panel_row.set_selected(2)  # Bookmarks.
    page.layout_row.set_selected(2)  # Continuous.
    dialog.apply()
    process_pending_events()
    assert window.get_visible_dialog() is None
    assert document.initial_view == InitialView(
        panel=Panel.BOOKMARKS, page=2, zoom=Zoom.FIT_WIDTH, layout=Layout.CONTINUOUS
    )
    assert document.is_modified
    window.activate_action("win.undo", None)
    assert document.initial_view == before
    assert not document.is_modified


def test_apply_without_a_change_changes_nothing(window: "PenfoldWindow", viewed_pdf: Path) -> None:
    dialog = open_dialog(window, viewed_pdf)
    dialog.initial_view_page.panel_row.set_selected(2)
    dialog.initial_view_page.panel_row.set_selected(3)  # Back to the thumbnails.
    dialog.initial_view_page.page_row.set_value(1)
    dialog.initial_view_page.page_row.set_value(3)  # Back to the page asked.
    dialog.apply()
    process_pending_events()
    assert window.get_visible_dialog() is None
    assert window.document is not None
    assert not window.document.is_modified


def test_cancel_leaves_the_document_as_it_was(window: "PenfoldWindow", viewed_pdf: Path) -> None:
    dialog = open_dialog(window, viewed_pdf)
    dialog.initial_view_page.panel_row.set_selected(2)
    dialog.close()
    process_pending_events()
    assert window.get_visible_dialog() is None
    assert window.document is not None
    assert window.document.initial_view.panel is Panel.THUMBNAILS
    assert not window.document.is_modified


def test_a_pdf_that_does_not_allow_modifying_it_greys_the_initial_view_out(
    window: "PenfoldWindow", tmp_path: Path
) -> None:
    dialog = open_dialog(window, make_pdf_with_permissions(tmp_path / "locked.pdf", "print_lowres"))
    assert not dialog.initial_view_page.get_sensitive()


def type_twice(rows: tuple[Adw.PasswordEntryRow, Adw.PasswordEntryRow], password: str, repeated: str) -> None:
    first, second = rows
    first.set_text(password)
    second.set_text(repeated)


def protection_summary(dialog: "PenfoldProtectionDialog") -> dict[str, str]:
    """The rows of General shown above the initial view, by name."""
    return {
        row.get_title(): row.get_subtitle() or ""
        for row in dialog.summary.rows
        if row.get_visible() and row is not dialog.summary.view_row
    }


def test_a_pdf_without_protection_shows_none(window: "PenfoldWindow", tmp_path: Path) -> None:
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    assert protection_summary(dialog) == {
        "Opening Password": "No",
        "Permissions Password": "No",
        "Permissions": "Unrestricted",
    }
    assert dialog.opening_page.get_sensitive()
    assert not dialog.opening_page.require_row.get_active()
    assert not dialog.opening_page.password_row.get_sensitive()
    page = dialog.permissions_page
    assert page.without_password.get_visible()
    assert not page.allowed_group.get_sensitive()  # Without a permissions password they protect nothing.
    from penfold.ui.dialogs.protection_dialog import PERMISSIONS

    dialog.show_block(PERMISSIONS)
    assert not dialog.banner.get_revealed()


def test_protecting_the_document_is_one_edit(window: "PenfoldWindow", tmp_path: Path) -> None:
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    opening = dialog.opening_page
    opening.require_row.set_active(True)
    assert not dialog.apply_button.get_sensitive()  # Asked, but none typed.
    type_twice((opening.password_row, opening.repeat_row), "abre", "abr")
    assert opening.mismatch.get_visible()
    assert not dialog.apply_button.get_sensitive()
    opening.repeat_row.set_text("abre")
    assert not opening.mismatch.get_visible()
    assert dialog.apply_button.get_sensitive()
    page = dialog.permissions_page
    type_twice((page.password_row, page.repeat_row), "abre", "abre")
    assert page.same_as_opening.get_visible()
    assert dialog.apply_button.get_sensitive()  # A warning: the user decides.
    type_twice((page.password_row, page.repeat_row), "oficina", "oficina")
    assert not page.same_as_opening.get_visible()
    assert not page.without_password.get_visible()
    assert page.allowed_group.get_sensitive()
    for name in ("modify", "copy", "annotate", "assemble"):
        page.switches[name].set_active(False)
    assert protection_summary(dialog) == {
        "Opening Password": "Yes",
        "Permissions Password": "Yes",
        "Allowed": "Print\nPrint in High Quality\nFill In Forms",
        "Not Allowed": "Modify Content\nCopy or Extract Text and Images\nAnnotate\nAssemble Pages",
    }
    dialog.apply()
    process_pending_events()
    document = window.document
    assert document is not None
    assert document.protection == Protection(
        "abre", "oficina", Allowed(modify=False, copy=False, annotate=False, assemble=False)
    )
    assert document.is_modified
    window.activate_action("win.undo", None)
    assert document.protection == Protection()


def test_switches_that_do_not_count_are_greyed_out(window: "PenfoldWindow", tmp_path: Path) -> None:
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    page = dialog.permissions_page
    type_twice((page.password_row, page.repeat_row), "oficina", "oficina")
    switches = page.switches
    assert not switches["fill_forms"].get_sensitive()  # Included in annotating.
    switches["annotate"].set_active(False)
    assert switches["fill_forms"].get_sensitive()
    switches["fill_forms"].set_active(False)
    switches["annotate"].set_active(True)
    assert switches["fill_forms"].get_active()
    switches["print"].set_active(False)
    assert not switches["print_high_quality"].get_sensitive()
    assert "Print in High Quality" not in protection_summary(dialog)["Allowed"]


def test_without_the_permissions_password_the_protection_is_locked(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.ui.dialogs.protection_dialog import GENERAL, OPENING_PASSWORD, PERMISSIONS

    dialog = open_dialog(window, make_pdf_with_permissions(tmp_path / "locked.pdf", "print_lowres"))
    assert not dialog.banner.get_revealed()  # Not on General.
    assert protection_summary(dialog) == {
        "Opening Password": "No",
        "Permissions Password": "Yes",
        "Allowed": "Print",
        "Not Allowed": "Print in High Quality\nModify Content\nCopy or Extract Text and Images\n"
        "Annotate\nFill In Forms\nAssemble Pages",
    }
    for block in (OPENING_PASSWORD, PERMISSIONS):
        dialog.show_block(block)
        assert dialog.banner.get_revealed()
    assert not dialog.opening_page.get_sensitive()
    assert not dialog.permissions_page.get_sensitive()
    assert dialog.permissions_page.password_row.get_text() == ""  # Not known.
    assert not dialog.permissions_page.without_password.get_visible()  # It has one, though.
    assert dialog.apply_button.get_sensitive()  # The initial view can be applied, if allowed.
    assert not dialog._unlock("wrong")
    assert dialog._unlock(OWNER_PASSWORD)
    assert not dialog.banner.get_revealed()
    assert dialog.permissions_page.get_sensitive()
    assert dialog.permissions_page.password_row.get_text() == OWNER_PASSWORD
    assert dialog.initial_view_page.get_sensitive()  # As if it had been opened with the password.
    dialog.show_block(GENERAL)
    assert window.document is not None
    assert not window.document.is_modified


def test_an_opening_password_not_known_must_be_typed_to_change_the_protection(
    window: "PenfoldWindow", tmp_path: Path
) -> None:
    answer(asked(window, make_pdf_with_password(tmp_path / "secret.pdf", "print_lowres")), OWNER_PASSWORD)
    wait_until(lambda: window.get_visible_dialog() is None)
    window.activate_action("win.protection", None)
    process_pending_events()
    from penfold.ui.dialogs.protection_dialog import PenfoldProtectionDialog

    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldProtectionDialog)
    opening = dialog.opening_page
    assert opening.require_row.get_active()
    assert opening.password_row.get_text() == ""
    assert dialog.apply_button.get_sensitive()  # Kept as it is.
    dialog.permissions_page.switches["copy"].set_active(True)
    assert not dialog.apply_button.get_sensitive()
    type_twice((opening.password_row, opening.repeat_row), "nueva", "nueva")
    assert dialog.apply_button.get_sensitive()


def test_the_question_to_unlock_asks_for_the_permissions_password() -> None:
    from penfold.ui.dialogs.password_question import permissions_password_question

    question = permissions_password_question(lambda _password: False)
    assert question.get_heading() == "Permissions Password"
    assert question.get_body() == "Enter the document’s permissions password to change its protection."
    assert question.get_response_label("open") == "_Unlock"


def test_the_opening_password_says_what_it_is_called_and_does(window: "PenfoldWindow", tmp_path: Path) -> None:
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    [group] = [widget for widget in descendants(dialog.opening_page) if isinstance(widget, Adw.PreferencesGroup)]
    assert group.get_description() == (
        "Officially called “user password”. It is the one asked for to open the document, although the permissions "
        "password, if there is one, also opens it. This password does not allow changing the access permissions if "
        "there is a permissions password."
    )


def test_the_permissions_say_what_they_are_called_and_allow(window: "PenfoldWindow", tmp_path: Path) -> None:
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    page = dialog.permissions_page
    password_group, allowed_group = (widget for widget in descendants(page) if isinstance(widget, Adw.PreferencesGroup))
    assert (password_group.get_description() or "").startswith("Officially called “owner password”.")
    assert (allowed_group.get_description() or "").endswith(
        "They are the permissions of the standard, some with a simpler name."
    )
    subtitles = {name: switch.get_subtitle() for name, switch in page.switches.items()}
    assert (subtitles["print"], subtitles["print_high_quality"]) == ("", "")
    assert subtitles["assemble"] == "Insert, rotate and delete pages, as well as create and change bookmarks."
    assert page.switches["annotate"].get_title() == "Annotate"
    page.switches["annotate"].set_active(False)
    assert subtitles["fill_forms"] == page.switches["fill_forms"].get_subtitle()  # The same, allowed or not.


def test_the_blocks_are_listed_in_their_order(window: "PenfoldWindow", tmp_path: Path) -> None:
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    titles = []
    index = 0
    while (row := dialog.block_list.get_row_at_index(index)) is not None:
        titles.append(next(widget.get_label() for widget in descendants(row) if isinstance(widget, Gtk.Label)))
        index += 1
    assert titles == ["General", "Access Permissions", "Initial View", "Opening Password"]
