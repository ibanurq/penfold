"""The Attachments view of the side panel: its rows, its empty state and what it asks for."""

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gio, GLib

from penfold.document.attachments import Attachment
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import make_pdf, make_pdf_with_attachments, make_pdf_with_page_attachment
from tests.test_page_menu import close
from tests.test_sidebar import open_and_wait, window

if TYPE_CHECKING:
    from penfold.ui.sidebar.attachments_view import AttachmentRow
    from penfold.ui.window import PenfoldWindow

__all__ = ["opened", "window"]

FILES = {"report.pdf": b"%PDF-1.7", "a sheet.xlsx": b"PK", "Photo.png": b"\x89PNG"}


class FakeFileDialog:
    """A file chooser that answers as the test says: with files, or cancelled."""

    opened: "FakeFileDialog | None" = None

    def __init__(self, title: str, initial_name: str | None = None) -> None:
        self.title = title
        self.initial_name = initial_name
        self.callback: Callable[..., None] | None = None
        self.arguments: tuple[object, ...] = ()
        self.answer: list[Gio.File] | None = None
        FakeFileDialog.opened = self

    def open_multiple(self, _window: object, _cancellable: object, callback: Callable[..., None]) -> None:
        self.callback = callback

    def save(self, _window: object, _cancellable: object, callback: Callable[..., None], *arguments: object) -> None:
        self.callback, self.arguments = callback, arguments

    def open_multiple_finish(self, _result: object) -> "FakeFiles":
        if self.answer is None:
            raise GLib.Error("Dismissed by user")
        return FakeFiles(self.answer)

    def save_finish(self, _result: object) -> Gio.File:
        if not self.answer:
            raise GLib.Error("Dismissed by user")
        return self.answer[0]

    def choose(self, *paths: Path | None) -> None:
        """Answer with these files (None alone: cancelled)."""
        self.answer = None if paths == (None,) else [Gio.File.new_for_path(str(path)) for path in paths]
        assert self.callback is not None
        self.callback(self, None, *self.arguments)
        process_pending_events()


class FakeFiles:
    """The list of files a file chooser gives."""

    def __init__(self, files: list[Gio.File]) -> None:
        self._files = files

    def get_n_items(self) -> int:
        return len(self._files)

    def get_item(self, position: int) -> Gio.File:
        return self._files[position]


@pytest.fixture(autouse=True)
def opened(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """The files opened; no test opens a file with an application or shows the system's file chooser."""
    files: list[Path] = []
    monkeypatch.setattr(
        "penfold.ui.attachment_editing.open_with_system", lambda path, _window, _failed: files.append(path)
    )
    monkeypatch.setattr("penfold.ui.attachment_editing.file_dialog", FakeFileDialog)
    return files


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
    window: "PenfoldWindow", tmp_path: Path, opened: list[Path]
) -> None:
    open_attached(window, tmp_path)
    view = window.attachments_view
    asked: list[tuple[str, str]] = []
    view.connect("open-requested", lambda _view, attachment: asked.append(("open", attachment.name)))
    view.connect("download-requested", lambda _view, attachment: asked.append(("download", attachment.name)))
    view.list.emit("activate", 1)
    shown_rows(window)[2].download.emit("clicked")
    assert asked == [("open", "Photo.png"), ("download", "report.pdf")]
    assert [path.name for path in opened] == ["Photo.png"]
    assert FakeFileDialog.opened is not None
    assert FakeFileDialog.opened.initial_name == "report.pdf"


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
    menu = window.attachment_editing.menu
    assert menu is not None
    close(menu)


# Files attached to pages.


def open_with_page_files(window: "PenfoldWindow", tmp_path: Path) -> None:
    """Two pages: a file on the first, one made on the second, and one of the document as a whole."""
    from penfold.document.annotations import Kind, new_annotation
    from penfold.document.commands.annotations import AddAnnotations
    from penfold.document.commands.attachments import AddAttachments

    open_and_wait(window, make_pdf_with_page_attachment(tmp_path / "attached.pdf", page_count=2))
    document = window.document
    assert document is not None
    notes = tmp_path / "notes.txt"
    notes.write_bytes(b"notes")
    made = new_annotation(
        Kind.FILE_ATTACHMENT, 1, (300, 300, 320, 320), (1, 1, 0), "Iban", file=document.take_file(notes)
    )
    document.execute(AddAnnotations(document, [made]))
    whole = tmp_path / "whole.csv"
    whole.write_bytes(b"a,b")
    document.execute(AddAttachments(document, [document.take_file(whole)]))
    window.sidebar.attachments_button.set_active(True)
    wait_until(lambda: laid_out(window, 3))


def test_the_files_of_the_pages_follow_those_of_the_document_with_their_page(
    window: "PenfoldWindow", tmp_path: Path
) -> None:
    from penfold.document.commands.pages import DeletePages

    open_with_page_files(window, tmp_path)
    rows = shown_rows(window)
    assert [(row.name.get_label(), row.page.get_visible(), row.page.get_label()) for row in rows] == [
        ("whole.csv", False, ""),
        ("figures.xlsx", True, "Page 1"),
        ("notes.txt", True, "Page 2"),
    ]
    assert rows[1].page.has_css_class("dim-label")
    document = window.document
    assert document is not None
    document.execute(DeletePages(document, [0]))
    wait_until(lambda: laid_out(window, 2))
    assert [(row.name.get_label(), row.page.get_label()) for row in shown_rows(window)] == [
        ("whole.csv", ""),
        ("notes.txt", "Page 1"),
    ]
    document.undo()
    wait_until(lambda: laid_out(window, 3))
    assert [row.name.get_label() for row in shown_rows(window)] == ["whole.csv", "figures.xlsx", "notes.txt"]


def laid_out(window: "PenfoldWindow", count: int) -> bool:
    """Whether the list shows this many rows, each in its own place (laid out after a change)."""
    rows = shown_rows(window)
    return len(rows) == count and len({row.compute_bounds(window)[1].get_y() for row in rows}) == count


def test_a_click_on_the_file_of_a_page_goes_to_it_and_its_menu_is_the_annotations(
    window: "PenfoldWindow", tmp_path: Path, opened: list[Path]
) -> None:
    from gi.repository import Gtk

    open_with_page_files(window, tmp_path)
    view = window.attachments_view
    went: list[str] = []
    view.connect("annotation-activated", lambda _view, annotation: went.append(annotation.file.name))
    whole, first, second = shown_rows(window)
    view._on_row_clicked(Gtk.GestureClick(), 1, 0, 0, whole)
    view._on_row_clicked(Gtk.GestureClick(), 1, 0, 0, second)
    assert went == ["notes.txt"]
    assert window.document_view.current_page == 1
    view.list.emit("activate", 1)
    assert [path.name for path in opened] == ["figures.xlsx"]
    assert opened[0].read_bytes() == b"cells"
    asked: list[str] = []
    view.connect("menu-requested", lambda _view, attachment, _x, _y: asked.append(attachment.name))
    view._ask_for_menu(first, 5, 5)
    assert asked == []  # not the menu of a file of the document: that of the annotation
    menu = window.annotation_editing.menu
    assert menu is not None
    close(menu)


def test_the_annotations_view_reads_the_name_of_the_file_and_its_text(tmp_path: Path) -> None:
    from penfold.document.document import OpenDocument
    from penfold.ui.sidebar.annotations_view import _own_text

    document = OpenDocument.open(make_pdf_with_page_attachment(tmp_path / "attached.pdf"))
    (found,) = document.annotations
    assert _own_text(found) == "figures.xlsx\nSee the figures"
    assert found.file is not None
    from dataclasses import replace

    assert _own_text(replace(found, text="")) == "figures.xlsx"
    document.close()


def test_a_file_attachment_stays_upright_on_a_turned_page(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.document.commands.pages import RotatePages

    open_and_wait(window, make_pdf_with_page_attachment(tmp_path / "attached.pdf"))
    document = window.document
    assert document is not None
    document.execute(RotatePages(document, [0], 90))
    process_pending_events()
    renderer = window.document_view.renderer
    assert renderer is not None
    (found,) = document.annotations
    bounds = window.document_view.annotation_bounds(renderer.layout[0], found)
    assert bounds is not None
    left, top, right, bottom = bounds
    assert (right - left, bottom - top) == (20, 20)
    # Upright, it keeps where its top left corner is on the unturned page, as a comment does.
    corner_x, corner_y, _x, _y = renderer.layout[0].from_source(found.rectangle[:2] * 2)
    assert (left, top) == (corner_x, corner_y)
