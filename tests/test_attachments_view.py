"""The Attachments view of the side panel: its rows, its empty state and what it asks for."""

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gio, GLib

from penfold.document.attachments import Attachment
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import make_pdf, make_pdf_with_attachments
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


class FakeLauncher:
    """Records the files opened instead of opening them."""

    def __init__(self, opened: list[Path], path: Path) -> None:
        self.path = path
        opened.append(path)

    def launch(self, *_arguments: object) -> None:
        pass


@pytest.fixture(autouse=True)
def opened(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """The files opened; no test opens a file with an application or shows the system's file chooser."""
    files: list[Path] = []
    monkeypatch.setattr("penfold.ui.attachment_editing.file_launcher", lambda path: FakeLauncher(files, path))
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
