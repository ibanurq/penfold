"""The actions on the files attached to the document: open, download, add, rename, delete, the menu and the keys."""

from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf
import pytest
from gi.repository import Adw, Gio, Gtk

from penfold.document.attachments import Attachment
from penfold.ui.attachment_editing import open_with_system as real_open_with_system
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import allowing, make_pdf_with_attachments
from tests.test_attachments_view import FakeFileDialog, opened, shown_rows
from tests.test_open_windows import toasts_of
from tests.test_page_editing import enabled
from tests.test_page_menu import close
from tests.test_sidebar import open_and_wait, window

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

__all__ = ["opened", "window"]

FILES = {"report.pdf": b"%PDF-1.7", "setup.exe": b"MZ\x90\x00", "notes.txt": b"Some notes"}


def open_attached(window: "PenfoldWindow", path: Path, count: int = len(FILES)) -> None:
    open_and_wait(window, path)
    window.sidebar.attachments_button.set_active(True)
    wait_until(lambda: len(shown_rows(window)) == count)


@pytest.fixture
def attached(window: "PenfoldWindow", tmp_path: Path, opened: list[Path]) -> "PenfoldWindow":  # noqa: ARG001
    open_attached(window, make_pdf_with_attachments(tmp_path / "attached.pdf", FILES))
    return window


def by_name(window: "PenfoldWindow", name: str) -> Attachment:
    assert window.document is not None
    return next(item for item in window.document.attachments if item.name == name)


def names(window: "PenfoldWindow") -> list[str]:
    return [item.name for item in window.attachments_view.shown_attachments()]


def a_file(tmp_path: Path, name: str, data: bytes = b"content") -> Path:
    path = tmp_path / "files" / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(data)
    return path


# Opening and downloading.


def test_opening_writes_a_copy_and_opens_it(attached: "PenfoldWindow", opened: list[Path]) -> None:
    attached.attachments_view.emit("open-requested", by_name(attached, "notes.txt"))
    [copy] = opened
    assert copy.name == "notes.txt"
    assert copy.read_bytes() == b"Some notes"
    attached.attachments_view.emit("open-requested", by_name(attached, "notes.txt"))
    assert opened[1] != copy  # each copy in a folder of its own


def test_programs_are_not_opened(
    attached: "PenfoldWindow", opened: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    toasts = toasts_of(monkeypatch, attached)
    attached.attachments_view.emit("open-requested", by_name(attached, "setup.exe"))
    assert opened == []
    assert [toast.get_title() for toast in toasts] == ["Programs and scripts can only be downloaded"]


def test_a_file_renamed_as_a_script_is_not_opened(
    attached: "PenfoldWindow", opened: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    from penfold.document.commands.attachments import RenameAttachment

    toasts = toasts_of(monkeypatch, attached)
    document = attached.document
    assert document is not None
    attached.attachments_view.emit("open-requested", by_name(attached, "notes.txt"))
    document.execute(RenameAttachment(document, by_name(attached, "notes.txt"), "notes.sh"))
    attached.attachments_view.emit("open-requested", by_name(attached, "notes.sh"))
    assert [path.name for path in opened] == ["notes.txt"]
    assert [toast.get_title() for toast in toasts] == ["Programs and scripts can only be downloaded"]


def test_a_name_that_would_name_a_folder_is_not_a_folder(attached: "PenfoldWindow", opened: list[Path]) -> None:
    from penfold.document.commands.attachments import RenameAttachment

    document = attached.document
    assert document is not None
    document.execute(RenameAttachment(document, by_name(attached, "notes.txt"), "a/b.txt"))
    attached.attachments_view.emit("open-requested", by_name(attached, "a/b.txt"))
    assert opened[0].name == "a_b.txt"


def test_downloading_proposes_the_name_and_saves_where_chosen(attached: "PenfoldWindow", tmp_path: Path) -> None:
    attached.attachments_view.emit("download-requested", by_name(attached, "report.pdf"))
    dialog = FakeFileDialog.opened
    assert dialog is not None
    assert (dialog.title, dialog.initial_name) == ("Download Attachment", "report.pdf")
    dialog.choose(tmp_path / "saved.pdf")
    assert (tmp_path / "saved.pdf").read_bytes() == b"%PDF-1.7"


def test_a_download_that_fails_says_so(
    attached: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    toasts = toasts_of(monkeypatch, attached)
    attached.attachment_editing.download_to(by_name(attached, "report.pdf"), tmp_path / "missing folder" / "x.pdf")
    assert [toast.get_title() for toast in toasts] == ["Could not download “report.pdf”"]


# Adding.


def test_files_are_added_as_one_edit_and_selected(
    attached: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    toasts = toasts_of(monkeypatch, attached)
    attached.activate_action("win.add-attachments", None)
    dialog = FakeFileDialog.opened
    assert dialog is not None
    assert dialog.title == "Add Attachments"
    dialog.choose(a_file(tmp_path, "notes.txt"), tmp_path / "missing.txt", a_file(tmp_path, "zz.csv"))
    assert names(attached) == ["notes (2).txt", "notes.txt", "report.pdf", "setup.exe", "zz.csv"]
    assert [item.name for item in attached.attachments_view.selected_attachments()] == ["notes (2).txt", "zz.csv"]
    assert [toast.get_title() for toast in toasts] == ["Could not read “missing.txt”"]
    attached.activate_action("win.undo", None)
    assert names(attached) == ["notes.txt", "report.pdf", "setup.exe"]


def test_files_that_cannot_be_read_are_counted(
    attached: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    toasts = toasts_of(monkeypatch, attached)
    attached.attachment_editing.add_files([Gio.File.new_for_path(str(tmp_path / name)) for name in ("a", "b")])
    assert [toast.get_title() for toast in toasts] == ["2 files could not be read"]
    assert names(attached) == ["notes.txt", "report.pdf", "setup.exe"]


def test_cancelling_the_chooser_adds_nothing(attached: "PenfoldWindow") -> None:
    attached.activate_action("win.add-attachments", None)
    assert FakeFileDialog.opened is not None
    FakeFileDialog.opened.choose(None)
    assert names(attached) == ["notes.txt", "report.pdf", "setup.exe"]


# Renaming.


def rename_question(window: "PenfoldWindow") -> tuple[Adw.AlertDialog, Gtk.Entry, Gtk.Label]:
    wait_until(lambda: isinstance(window.get_visible_dialog(), Adw.AlertDialog))
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, Adw.AlertDialog)
    box = dialog.get_extra_child()
    assert isinstance(box, Gtk.Box)
    entry, reason = box.get_first_child(), box.get_last_child()
    assert isinstance(entry, Gtk.Entry)
    assert isinstance(reason, Gtk.Label)
    return dialog, entry, reason


def test_f2_renames_the_attachment_selected(attached: "PenfoldWindow") -> None:
    view = attached.attachments_view
    view.select({by_name(attached, "notes.txt").key})
    assert attached._on_rename_key(attached, None)
    dialog, entry, reason = rename_question(attached)
    assert dialog.get_heading() == "Rename"
    assert entry.get_text() == "notes.txt"
    assert entry.get_selection_bounds() == (0, 5)  # the name without its extension
    entry.grab_focus()  # which selects all, as when the window gets active after the dialogue is shown
    process_pending_events()
    assert entry.get_selection_bounds() == (0, 5)
    entry.select_region(0, -1)  # all selected at any other moment, as the dialogue may do once it has appeared
    assert entry.get_selection_bounds() == (0, 5)
    entry._touch()  # type: ignore[attr-defined]  # once clicked or typed in, the box does as any other
    entry.grab_focus()
    process_pending_events()
    assert entry.get_selection_bounds() == (0, 9)
    entry.set_text("report.pdf")
    assert not dialog.get_response_enabled("confirm")
    assert reason.get_visible()
    assert reason.get_label() == "An attachment with this name already exists"
    entry.set_text("list.txt")
    assert dialog.get_response_enabled("confirm")
    assert not reason.get_visible()
    dialog.emit("response", "confirm")
    dialog.force_close()
    assert names(attached) == ["list.txt", "report.pdf", "setup.exe"]
    assert [item.name for item in view.selected_attachments()] == ["list.txt"]


def test_f2_needs_one_attachment_selected(attached: "PenfoldWindow") -> None:
    view = attached.attachments_view
    assert not attached._on_rename_key(attached, None)
    view.select({item.key for item in view.shown_attachments()})
    assert not attached._on_rename_key(attached, None)


# Deleting.


def test_delete_deletes_the_attachments_selected_with_a_toast_to_undo(
    attached: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch
) -> None:
    toasts = toasts_of(monkeypatch, attached)
    view = attached.attachments_view
    view.select({by_name(attached, "notes.txt").key, by_name(attached, "setup.exe").key})
    assert attached._on_delete_key(attached, None)
    assert names(attached) == ["report.pdf"]
    [toast] = toasts
    assert toast.get_title() == "2 attachments deleted"
    assert toast.get_button_label() == "_Undo"
    toast.emit("button-clicked")
    assert names(attached) == ["notes.txt", "report.pdf", "setup.exe"]


def test_delete_with_nothing_selected_does_nothing(attached: "PenfoldWindow") -> None:
    assert not attached._on_delete_key(attached, None)
    assert names(attached) == ["notes.txt", "report.pdf", "setup.exe"]


# The menu.


def test_the_menu_acts_on_its_attachment(attached: "PenfoldWindow", opened: list[Path]) -> None:
    editing = attached.attachment_editing
    editing.open_menu(by_name(attached, "report.pdf"), 10, 10)
    process_pending_events()
    for name in ("open", "download", "rename", "delete"):
        assert enabled(attached, f"{name}-attachment")
    attached.activate_action("win.open-attachment", None)
    assert [path.name for path in opened] == ["report.pdf"]
    editing.open_menu(by_name(attached, "report.pdf"), 10, 10)
    attached.activate_action("win.delete-attachment", None)
    assert names(attached) == ["notes.txt", "setup.exe"]
    assert editing.menu is not None
    close(editing.menu)
    wait_until(lambda: editing.menu is None and editing.attachment is None)


def test_the_menu_of_a_program_greys_out_open(attached: "PenfoldWindow") -> None:
    editing = attached.attachment_editing
    editing.open_menu(by_name(attached, "setup.exe"), 10, 10)
    process_pending_events()
    assert not enabled(attached, "open-attachment")
    assert enabled(attached, "download-attachment")
    assert editing.menu is not None
    assert reasons(editing.menu) == []  # greyed out without saying why
    close(editing.menu)


def reasons(menu: Gtk.PopoverMenu) -> list[str]:
    """The texts shown in a menu that are not the labels of its items (a line saying why one is greyed out)."""
    items = {"Open", "Download…", "Rename…", "Delete"}
    found = []
    stack: list[Gtk.Widget | None] = [menu.get_first_child()]
    while stack:
        current = stack.pop()
        if current is None:
            continue
        if isinstance(current, Gtk.Label) and current.get_mapped():
            text = current.get_text()
            if text and text not in items:
                found.append(text)
        stack.extend([current.get_first_child(), current.get_next_sibling()])
    return found


def test_a_file_outside_the_pdf_is_neither_opened_nor_downloaded(
    window: "PenfoldWindow", tmp_path: Path, opened: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    open_attached(window, make_pdf_with_attachments(tmp_path / "a.pdf", FILES, outside=("far.doc",)), len(FILES) + 1)
    neither_opened_nor_downloaded(window, "far.doc", "The file is not inside the PDF", opened, monkeypatch)


def test_a_file_encrypted_apart_is_neither_opened_nor_downloaded(
    window: "PenfoldWindow", tmp_path: Path, opened: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("penfold.document.attachments.files_locked", lambda _pdf: True)
    open_attached(window, make_pdf_with_attachments(tmp_path / "a.pdf", FILES))
    neither_opened_nor_downloaded(window, "notes.txt", "Protected with a password", opened, monkeypatch)


def neither_opened_nor_downloaded(
    window: "PenfoldWindow", name: str, reason: str, opened: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The row's button and the menu are greyed out, without saying why; trying to open or download says why."""
    [row] = [row for row in shown_rows(window) if row.attachment is not None and row.attachment.name == name]
    assert not row.download.get_sensitive()
    assert row.download.get_tooltip_text() == "Download…"
    toasts = toasts_of(monkeypatch, window)
    FakeFileDialog.opened = None
    window.attachments_view.emit("open-requested", by_name(window, name))
    window.attachment_editing.download(by_name(window, name))
    assert opened == []
    assert FakeFileDialog.opened is None
    assert [toast.get_title() for toast in toasts] == [reason, reason]
    editing = window.attachment_editing
    editing.open_menu(by_name(window, name), 10, 10)
    process_pending_events()
    assert not enabled(window, "open-attachment")
    assert not enabled(window, "download-attachment")
    assert enabled(window, "rename-attachment")
    assert editing.menu is not None
    assert reasons(editing.menu) == []
    close(editing.menu)


# Permissions.


def restricted(path: Path) -> Path:
    """The PDF, with permissions that allow everything but modifying its content."""
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        allowed = allowing("accessibility", "extract", "modify_annotation", "modify_assembly", "modify_form")
        pdf.save(path, encryption=pikepdf.Encryption(owner="owner", user="", allow=allowed))
    return path


def test_without_permission_to_modify_attachments_are_only_opened_and_downloaded(
    window: "PenfoldWindow", tmp_path: Path, opened: list[Path]
) -> None:
    open_attached(window, restricted(make_pdf_with_attachments(tmp_path / "attached.pdf", FILES)))
    editing = window.attachment_editing
    assert not enabled(window, "add-attachments")
    window.attachments_view.select({by_name(window, "notes.txt").key})
    assert not window._on_rename_key(window, None)
    assert not window._on_delete_key(window, None)
    editing.open_menu(by_name(window, "notes.txt"), 10, 10)
    assert enabled(window, "open-attachment")
    assert enabled(window, "download-attachment")
    assert not enabled(window, "rename-attachment")
    assert not enabled(window, "delete-attachment")
    window.activate_action("win.open-attachment", None)
    assert [path.name for path in opened] == ["notes.txt"]
    assert editing.menu is not None
    close(editing.menu)
    window._settings.set_boolean("respect-permissions", False)
    process_pending_events()
    assert enabled(window, "add-attachments")
    window._settings.reset("respect-permissions")


# Opening with the system's application.


def test_outside_the_flatpak_a_file_is_opened_directly(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from penfold.ui import attachment_editing

    asked: list[str] = []
    monkeypatch.setattr(attachment_editing, "FLATPAK_INFO", tmp_path / "missing")
    monkeypatch.setattr(
        Gio.AppInfo, "launch_default_for_uri_async", lambda uri, _context, _cancellable, _callback: asked.append(uri)
    )
    real_open_with_system(tmp_path / "photo.png", window, lambda: None)
    assert asked == [(tmp_path / "photo.png").as_uri()]


def test_inside_the_flatpak_a_file_is_opened_through_the_portal(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from penfold.ui import attachment_editing

    flatpak_info = tmp_path / ".flatpak-info"
    flatpak_info.write_text("[Application]\n")
    launched: list[str] = []

    class Launcher:
        def __init__(self, file: Gio.File) -> None:
            self.file = file

        def launch(self, *_arguments: object) -> None:
            launched.append(str(self.file.get_path()))

    monkeypatch.setattr(attachment_editing, "FLATPAK_INFO", flatpak_info)
    monkeypatch.setattr(Gtk.FileLauncher, "new", Launcher)
    real_open_with_system(tmp_path / "photo.png", window, lambda: None)
    assert launched == [str(tmp_path / "photo.png")]


def test_inside_the_flatpak_the_copies_are_in_its_cache_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its temporary folder is out of the system's sight: the portal could not open them there."""
    from penfold.ui import attachment_editing

    flatpak_info = tmp_path / ".flatpak-info"
    flatpak_info.write_text("[Application]\n")
    cache = tmp_path / "cache"
    left = cache / f"{attachment_editing.OPENED_PREFIX}old"
    left.mkdir(parents=True)
    monkeypatch.setattr(attachment_editing, "FLATPAK_INFO", flatpak_info)
    monkeypatch.setattr(attachment_editing.GLib, "get_user_cache_dir", lambda: str(cache))
    monkeypatch.setattr(attachment_editing, "_opened_folder", None)
    folder = attachment_editing._folder_for_opening()
    assert folder.parent.parent == cache
    assert not left.exists()  # left by a Penfold that did not stop properly


def test_outside_the_flatpak_the_copies_are_in_the_temporary_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tempfile

    from penfold.ui import attachment_editing

    monkeypatch.setattr(attachment_editing, "FLATPAK_INFO", tmp_path / "missing")
    monkeypatch.setattr(attachment_editing, "_opened_folder", None)
    folder = attachment_editing._folder_for_opening()
    assert folder.parent.parent == Path(tempfile.gettempdir())
