"""The menu of a file attached to a page, its double click, moving it, and its rows' keys in the side panel."""

from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf
import pytest
from gi.repository import Adw, Gdk, GLib, Gtk

from penfold.document.annotations import Annotation, Kind
from penfold.document.saving import save
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import allowing, make_pdf_with_page_attachment
from tests.test_annotation_handles import press_key, start_editing
from tests.test_attachments_view import FakeFileDialog, open_with_page_files, opened
from tests.test_open_windows import toasts_of
from tests.test_page_editing import enabled
from tests.test_page_menu import close
from tests.test_shape_drawing import drag, widget_point
from tests.test_sidebar import open_and_wait, window

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

__all__ = ["opened", "window"]
GREEN = "#8ff0a4"
# The icon of the sample, on its first page: from (100, 122) to (120, 142) unturned, from the top left corner.
ICON = (110.0, 132.0)
MENU_ACTIONS = (
    "annotation-menu-color",
    "open-annotation-file",
    "download-annotation-file",
    "rename-annotation-file",
    "reshape-annotation",
    "lock-annotation",
    "delete-annotation",
)


@pytest.fixture
def attached(window: "PenfoldWindow", tmp_path: Path, opened: list[Path]) -> "PenfoldWindow":  # noqa: ARG001
    """A PDF with a file attached to its first page by another program (figures.xlsx)."""
    open_and_wait(window, make_pdf_with_page_attachment(tmp_path / "attached.pdf"))
    return window


def the_icon(window: "PenfoldWindow") -> Annotation:
    assert window.document is not None
    return next(item for item in window.document.annotations if item.kind is Kind.FILE_ATTACHMENT)


def open_menu(window: "PenfoldWindow") -> None:
    window.document_view.view_pointer._ask_for_menu(*widget_point(window, 0, *ICON))
    process_pending_events()
    assert window.annotation_editing.annotation is the_icon(window)


def rename_question(window: "PenfoldWindow") -> tuple[Adw.AlertDialog, Gtk.Entry]:
    """The Rename question and its name: without a name it refuses, it has no line saying why."""
    wait_until(lambda: isinstance(window.get_visible_dialog(), Adw.AlertDialog))
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, Adw.AlertDialog)
    entry = dialog.get_extra_child()
    assert isinstance(entry, Gtk.Entry)
    return dialog, entry


def menu_enabled(window: "PenfoldWindow") -> dict[str, bool]:
    return {name: enabled(window, name) for name in MENU_ACTIONS}


def close_menu(window: "PenfoldWindow") -> None:
    menu = window.annotation_editing.menu
    if menu is not None:
        close(menu)


def test_the_menu_has_its_colours_open_download_rename_move_lock_and_delete() -> None:
    from penfold.ui.annotation_editing import _menu_model

    model = _menu_model(colored=True, file=True, rename=True, with_text=False, with_format=False, reshape="_Move")
    section = model.get_item_link(0, "section")
    assert section is not None
    labels = [section.get_item_attribute_value(item, "label", None) for item in range(section.get_n_items())]
    assert [label.get_string() for label in labels if label is not None] == [
        "_Open",
        "_Download…",
        "_Rename…",
        "_Move",
        "_Lock",
        "_Delete",
    ]


def test_its_menu_opens_and_downloads_its_file(attached: "PenfoldWindow", opened: list[Path], tmp_path: Path) -> None:
    window = attached
    open_menu(window)
    assert all(menu_enabled(window).values())
    window.activate_action("win.open-annotation-file", None)
    assert [path.name for path in opened] == ["figures.xlsx"]
    assert opened[0].read_bytes() == b"cells"
    close_menu(window)
    open_menu(window)
    window.activate_action("win.download-annotation-file", None)
    dialog = FakeFileDialog.opened
    assert dialog is not None
    assert (dialog.title, dialog.initial_name) == ("Download Attachment", "figures.xlsx")
    dialog.choose(tmp_path / "saved.xlsx")
    assert (tmp_path / "saved.xlsx").read_bytes() == b"cells"
    close_menu(window)


def test_a_double_click_on_its_icon_opens_its_file(attached: "PenfoldWindow", opened: list[Path]) -> None:
    view = attached.document_view
    view.view_pointer._on_pressed(None, 2, *widget_point(attached, 0, *ICON))  # type: ignore[arg-type]
    process_pending_events()
    assert [path.name for path in opened] == ["figures.xlsx"]


def test_resting_the_pointer_on_its_icon_shows_the_name_of_its_file(attached: "PenfoldWindow") -> None:
    view = attached.document_view
    assert view.get_has_tooltip()
    x, y = widget_point(attached, 0, *ICON)
    found = view.view_pointer.file_name_at(x, y)
    assert found is not None
    name, place = found
    assert name == "figures.xlsx"
    assert place.x <= x <= place.x + place.width
    assert place.y <= y <= place.y + place.height
    assert view.view_pointer.file_name_at(*widget_point(attached, 0, 300.0, 300.0)) is None


def test_a_colour_gives_it_penfolds_drawing_and_keeps_its_file(attached: "PenfoldWindow") -> None:
    window = attached
    open_menu(window)
    window.activate_action("win.annotation-menu-color", GLib.Variant.new_string(GREEN))
    process_pending_events()
    changed = the_icon(window)
    assert changed.managed
    assert changed.color == pytest.approx((0x8F / 255, 0xF0 / 255, 0xA4 / 255))
    assert changed.file is not None
    assert changed.file.name == "figures.xlsx"
    assert changed.text == "See the figures"
    window.activate_action("win.undo", None)
    assert not the_icon(window).managed


def test_rename_changes_the_name_of_its_file_keeping_its_drawing(attached: "PenfoldWindow", tmp_path: Path) -> None:
    window = attached
    open_menu(window)
    window.activate_action("win.rename-annotation-file", None)
    dialog, entry = rename_question(window)
    assert (dialog.get_heading(), entry.get_text()) == ("Rename", "figures.xlsx")
    assert entry.get_selection_bounds() == (0, 7)  # the name without its extension
    entry.set_text("cifras.xlsx")
    assert dialog.get_response_enabled("confirm")
    dialog.emit("response", "confirm")
    dialog.force_close()
    renamed = the_icon(window)
    assert renamed.file is not None
    assert renamed.file.name == "cifras.xlsx"
    assert not renamed.managed  # Only renamed: it keeps the drawing its program made.
    shown = window.document_view.view_pointer.file_name_at(*widget_point(window, 0, *ICON))
    assert shown is not None
    assert shown[0] == "cifras.xlsx"  # Resting the pointer on it shows its new name.
    assert window.document is not None
    assert window.document.attachment_data(renamed.file) == b"cells"
    saved = tmp_path / "saved.pdf"
    save(window.document.save_plan(saved))
    with pikepdf.open(saved) as pdf:
        written = pdf.pages[0].Annots[0]  # And its pop-up window.
        assert written.Subtype == pikepdf.Name.FileAttachment
        assert (str(written.FS.UF), str(written.FS.F)) == ("cifras.xlsx", "cifras.xlsx")
        assert written.AP.N.read_bytes() == b"0 1 0 rg 0 0 20 20 re f"
    window.activate_action("win.undo", None)
    file = the_icon(window).file
    assert file is not None
    assert file.name == "figures.xlsx"


def test_it_moves_keeping_its_size(attached: "PenfoldWindow") -> None:
    window = attached
    editor = start_editing(window, ICON)
    assert editor.handle_at(*widget_point(window, 0, 100, 122)) is None  # No handles: only moved.
    drag(window, 0, ICON, (210, 232))
    press_key(window, Gdk.KEY_Return)
    moved = the_icon(window)
    assert moved.rectangle == pytest.approx((200, 222, 220, 242))
    assert not moved.managed  # Moved, it keeps the drawing its program made.


def test_locked_it_is_only_opened_downloaded_and_unlocked(attached: "PenfoldWindow") -> None:
    window = attached
    open_menu(window)
    window.activate_action("win.lock-annotation", None)
    process_pending_events()
    assert the_icon(window).locked
    open_menu(window)
    assert menu_enabled(window) == {
        "annotation-menu-color": False,
        "open-annotation-file": True,
        "download-annotation-file": True,
        "rename-annotation-file": False,
        "reshape-annotation": False,
        "lock-annotation": True,
        "delete-annotation": False,
    }
    close_menu(window)


def test_without_permission_to_annotate_it_is_only_opened_and_downloaded(
    window: "PenfoldWindow", tmp_path: Path, opened: list[Path]
) -> None:
    path = make_pdf_with_page_attachment(tmp_path / "attached.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        allowed = allowing("accessibility", "extract", "modify_assembly", "modify_form", "modify_other")
        pdf.save(path, encryption=pikepdf.Encryption(owner="owner", user="", allow=allowed))
    open_and_wait(window, path)
    open_menu(window)
    assert menu_enabled(window) == {
        "annotation-menu-color": False,
        "open-annotation-file": True,
        "download-annotation-file": True,
        "rename-annotation-file": False,
        "reshape-annotation": False,
        "lock-annotation": False,
        "delete-annotation": False,
    }
    window.activate_action("win.open-annotation-file", None)
    assert [item.name for item in opened] == ["figures.xlsx"]
    close_menu(window)
    window.attachments_view.select({shown_key(window, "figures.xlsx")})
    assert not window.sidebar_control._on_rename_key(window, None)
    assert not window.sidebar_control._on_delete_key(window, None)


def shown_key(window: "PenfoldWindow", name: str) -> str:
    """The key of the attachment of the side panel with this name."""
    window.sidebar.attachments_button.set_active(True)
    process_pending_events()
    return next(item.key for item in window.attachments_view.shown_attachments() if item.name == name)


# Its row in the side panel.


def test_f2_renames_a_file_of_a_page_selected_in_attachments_or_annotations(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_with_page_files(window, tmp_path)
    window.attachments_view.select({shown_key(window, "notes.txt")})
    assert window.sidebar_control._on_rename_key(window, None)
    dialog, entry = rename_question(window)
    entry.set_text("figures.xlsx")  # The name of another file of a page may be its name too.
    assert dialog.get_response_enabled("confirm")
    dialog.emit("response", "confirm")
    dialog.force_close()
    process_pending_events()
    names = [item.name for item in window.attachments_view.shown_attachments()]
    assert names == ["whole.csv", "figures.xlsx", "figures.xlsx"]
    window.sidebar.annotations_button.set_active(True)
    process_pending_events()
    assert window.document is not None
    first = next(item for item in window.document.annotations if item.page == 0)
    monkeypatch.setattr(window.annotations_view, "selected_annotations", lambda: [first])
    assert window.sidebar_control._on_rename_key(window, None)
    dialog, entry = rename_question(window)
    entry.set_text("sheet.xlsx")
    dialog.emit("response", "confirm")
    dialog.force_close()
    assert first.file is not None
    renamed = next(item for item in window.document.annotations if item.page == 0)
    assert renamed.file is not None
    assert renamed.file.name == "sheet.xlsx"


def test_delete_deletes_those_of_the_document_and_of_pages_as_one_edit(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    toasts = toasts_of(monkeypatch, window)
    open_with_page_files(window, tmp_path)
    view = window.attachments_view
    view.select({shown_key(window, "whole.csv"), shown_key(window, "notes.txt")})
    assert window.sidebar_control._on_delete_key(window, None)
    process_pending_events()
    assert [item.name for item in view.shown_attachments()] == ["figures.xlsx"]
    [toast] = toasts
    assert toast.get_title() == "2 attachments deleted"
    toast.emit("button-clicked")
    process_pending_events()
    assert [item.name for item in view.shown_attachments()] == ["whole.csv", "figures.xlsx", "notes.txt"]


def test_a_locked_file_of_a_page_is_not_deleted(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    toasts = toasts_of(monkeypatch, window)
    open_with_page_files(window, tmp_path)
    open_menu(window)
    window.activate_action("win.lock-annotation", None)
    process_pending_events()
    view = window.attachments_view
    view.select({shown_key(window, "figures.xlsx")})
    assert not window.sidebar_control._on_rename_key(window, None)
    assert window.sidebar_control._on_delete_key(window, None)
    assert [toast.get_title() for toast in toasts] == ["Locked annotation: not deleted"]
    view.select({shown_key(window, "figures.xlsx"), shown_key(window, "notes.txt")})
    assert window.sidebar_control._on_delete_key(window, None)
    wait_until(lambda: len(toasts) == 2)
    assert toasts[1].get_title() == "Attachment deleted; 1 locked one was not"
    assert [item.name for item in view.shown_attachments()] == ["whole.csv", "figures.xlsx"]


def test_a_narrow_icon_of_another_program_coloured_is_penfolds_square_where_it_was(
    window: "PenfoldWindow",
    tmp_path: Path,
    opened: list[Path],  # noqa: ARG001
) -> None:
    path = make_pdf_with_page_attachment(tmp_path / "attached.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.pages[0].Annots[0].Rect = pikepdf.Array([323, 669, 330, 686])  # 7 by 17 pt, as some programs make it
        pdf.save(path)
    open_and_wait(window, path)
    narrow = (326.5, 842 - 677.5)  # its centre, from the top left corner
    view = window.document_view
    view.view_pointer._ask_for_menu(*widget_point(window, 0, *narrow))
    process_pending_events()
    window.activate_action("win.annotation-menu-color", GLib.Variant.new_string(GREEN))
    process_pending_events()
    coloured = the_icon(window)
    assert coloured.rectangle == pytest.approx((316.5, 154.5, 336.5, 174.5))  # 20 pt, round the same centre
    for x, y in ((318, 156), narrow, (335, 173)):  # anywhere on the square drawn
        assert view.view_pointer.annotation_at(*widget_point(window, 0, x, y)) is coloured
    view.view_pointer._ask_for_menu(*widget_point(window, 0, 335, 173))
    process_pending_events()
    assert window.annotation_editing.annotation is coloured
    close_menu(window)
    saved = tmp_path / "saved.pdf"
    assert window.document is not None
    save(window.document.save_plan(saved))
    with pikepdf.open(saved) as pdf:
        rect = pdf.pages[0].Annots[0].Rect
        assert [float(rect[index]) for index in range(4)] == pytest.approx([316.5, 667.5, 336.5, 687.5])
