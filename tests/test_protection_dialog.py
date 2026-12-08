"""The "Protection and Initial View" dialogue: it shows the initial view, and applies what is chosen as one edit."""

from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf
import pytest
from gi.repository import Gio, Gtk

from penfold.document.document import OpenDocument
from penfold.document.initial_view import InitialView, Layout, Panel, Zoom
from tests.gtk_helpers import process_pending_events
from tests.sample_pdfs import make_pdf, make_pdf_with_permissions
from tests.test_document_window import action_enabled, open_and_wait, window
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
    return (dialog.summary_row.get_subtitle() or "").split("\n")


def test_it_is_in_the_document_menu_before_properties(window: "PenfoldWindow") -> None:
    [button] = [
        widget
        for widget in descendants(window.document_header)
        if isinstance(widget, Gtk.MenuButton) and widget.get_icon_name() == "view-more-symbolic"
    ]
    menu = button.get_menu_model()
    assert menu is not None
    last = menu.get_item_link(menu.get_n_items() - 1, Gio.MENU_LINK_SECTION)
    assert last is not None
    actions = [last.get_item_attribute_value(index, "action") for index in range(last.get_n_items())]
    assert [action.get_string() for action in actions if action is not None] == ["win.protection", "win.properties"]
    assert not action_enabled(window, "protection")  # Without a document.


def test_it_shows_the_initial_view_of_the_document(window: "PenfoldWindow", viewed_pdf: Path) -> None:
    from penfold.ui.dialogs.protection_dialog import GENERAL

    dialog = open_dialog(window, viewed_pdf)
    assert dialog.blocks.get_visible_child_name() == GENERAL
    assert summary(dialog) == ["Panel: thumbnails", "Page: 3", "Zoom: fit width"]
    page = dialog.initial_view_page
    assert page.panel_row.get_selected() == 2  # Thumbnails.
    assert page.page_row.get_value() == 3
    assert page.zoom_row.get_selected() == 2  # Fit Width.
    assert not page.percentage_row.get_sensitive()
    assert not page.cover_row.get_sensitive()


def test_without_an_initial_view_the_reader_chooses(window: "PenfoldWindow", tmp_path: Path) -> None:
    dialog = open_dialog(window, make_pdf(tmp_path / "plain.pdf"))
    assert summary(dialog) == ["The Reader’s Choice"]
    dialog.initial_view_page.page_row.set_value(2)
    assert summary(dialog) == ["Page: 2"]
    dialog.initial_view_page.page_row.set_value(1)  # The first page, as when none is asked.
    assert summary(dialog) == ["The Reader’s Choice"]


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
        "Page: 4",
        "Zoom: 150%",
        "Layout: two pages, continuous",
        "Separate cover",
        "Reader controls hidden",
        "Document title instead of file name",
    ]


def test_apply_makes_one_edit_that_can_be_undone(window: "PenfoldWindow", viewed_pdf: Path) -> None:
    dialog = open_dialog(window, viewed_pdf)
    document = window.document
    assert isinstance(document, OpenDocument)
    before = document.initial_view
    page = dialog.initial_view_page
    page.panel_row.set_selected(1)  # Bookmarks.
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
    dialog.initial_view_page.panel_row.set_selected(1)
    dialog.initial_view_page.panel_row.set_selected(2)  # Back to the thumbnails.
    dialog.initial_view_page.page_row.set_value(1)
    dialog.initial_view_page.page_row.set_value(3)  # Back to the page asked.
    dialog.apply()
    process_pending_events()
    assert window.get_visible_dialog() is None
    assert window.document is not None
    assert not window.document.is_modified


def test_cancel_leaves_the_document_as_it_was(window: "PenfoldWindow", viewed_pdf: Path) -> None:
    dialog = open_dialog(window, viewed_pdf)
    dialog.initial_view_page.panel_row.set_selected(1)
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
