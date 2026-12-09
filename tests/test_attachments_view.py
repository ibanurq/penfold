"""The Attachments view of the side panel: its rows, its empty state and what it asks for."""

from pathlib import Path
from typing import TYPE_CHECKING

from gi.repository import Gio

from penfold.document.attachments import Attachment
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import make_pdf, make_pdf_with_attachments
from tests.test_sidebar import open_and_wait, window

if TYPE_CHECKING:
    from penfold.ui.sidebar.attachments_view import AttachmentRow
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]

FILES = {"report.pdf": b"%PDF-1.7", "a sheet.xlsx": b"PK", "Photo.png": b"\x89PNG"}


def open_attached(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.ui.sidebar import sidebar

    open_and_wait(window, make_pdf_with_attachments(tmp_path / "attached.pdf", FILES))
    window.sidebar.attachments_button.set_active(True)
    assert window.sidebar.visible_view == sidebar.ATTACHMENTS
    wait_until(lambda: len(shown_rows(window)) == len(FILES))


def shown_rows(window: "PenfoldWindow") -> list["AttachmentRow"]:
    rows = [row for row in window.attachments_view.bound_rows() if row.get_mapped() and row.attachment is not None]
    return sorted(rows, key=lambda row: row.compute_bounds(window)[1].get_y())


def test_the_clip_shows_the_files_attached_in_the_order_of_their_names(window: "PenfoldWindow", tmp_path: Path) -> None:
    open_attached(window, tmp_path)
    view = window.attachments_view
    assert view.stack.get_visible_child_name() == "list"
    rows = shown_rows(window)
    assert [row.name.get_label() for row in rows] == ["a sheet.xlsx", "Photo.png", "report.pdf"]
    icon = rows[2].icon.get_gicon()
    assert isinstance(icon, Gio.ThemedIcon)
    assert "application-pdf-symbolic" in icon.get_names()  # the icon of the file's type
    assert rows[0].download.get_tooltip_text() == "Download…"


def test_a_pdf_without_files_says_so(window: "PenfoldWindow", tmp_path: Path) -> None:
    open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    window.sidebar.attachments_button.set_active(True)
    view = window.attachments_view
    assert view.stack.get_visible_child_name() == "empty"
    assert view.empty.get_label() == "No attachments"


def test_a_double_click_or_enter_asks_to_open_and_the_button_to_download(
    window: "PenfoldWindow", tmp_path: Path
) -> None:
    open_attached(window, tmp_path)
    view = window.attachments_view
    asked: list[tuple[str, str]] = []
    view.connect("open-requested", lambda _view, attachment: asked.append(("open", attachment.name)))
    view.connect("download-requested", lambda _view, attachment: asked.append(("download", attachment.name)))
    view.list.emit("activate", 1)
    shown_rows(window)[2].download.emit("clicked")
    assert asked == [("open", "Photo.png"), ("download", "report.pdf")]


def test_the_list_follows_the_edits_and_keeps_its_selection(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.document.commands.attachments import DeleteAttachments, RenameAttachment

    open_attached(window, tmp_path)
    view = window.attachments_view
    document = window.document
    assert document is not None
    photo = document.attachments[1]
    view.select({photo.key})
    document.execute(RenameAttachment(document, photo, "z photo.png"))
    process_pending_events()
    assert [item.name for item in view.shown_attachments()] == ["a sheet.xlsx", "report.pdf", "z photo.png"]
    assert [item.key for item in view.selected_attachments()] == [photo.key]
    document.execute(DeleteAttachments(document, document.attachments))
    assert view.stack.get_visible_child_name() == "empty"
    document.undo()
    assert view.stack.get_visible_child_name() == "list"


def test_a_right_click_selects_the_row_alone_and_asks_for_its_menu(window: "PenfoldWindow", tmp_path: Path) -> None:
    open_attached(window, tmp_path)
    view = window.attachments_view
    asked: list[Attachment] = []
    view.connect("menu-requested", lambda _view, attachment, _x, _y: asked.append(attachment))
    view.select({item.key for item in view.shown_attachments()[:2]})
    third = shown_rows(window)[2]
    view._ask_for_menu(third, 5, 5)
    assert [item.name for item in asked] == ["report.pdf"]
    assert [item.name for item in view.selected_attachments()] == ["report.pdf"]
    view._ask_for_menu(shown_rows(window)[2], 5, 5)
    assert view.open_menu()
    assert len(asked) == 3  # the Menu key asks for the menu of the first selected
    assert view.unselect_all()
    assert not view.open_menu()
