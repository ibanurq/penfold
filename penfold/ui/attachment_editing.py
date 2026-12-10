"""The files attached to the document, from the window: opening, downloading, adding, renaming and deleting them.

Opening writes a copy of the file to a private folder and opens it with the system's application, without asking:
programs and scripts are never opened, only downloaded. Adding, renaming and deleting are edits that can be undone;
while the PDF's permissions are respected, they need "Modify the content", as the standard's "other operations" do.
Opening and downloading are always allowed: no permission of the standard is about attached files.

A file attached to a page (a file attachment annotation) is renamed and deleted as an annotation: it needs "Annotate",
and not while it is locked; its name may be another's (the standard asks unique names only of the document's own).
Its menu is that of its annotation (ui/annotation_editing.py), which opens, downloads and renames it here.
"""

import atexit
import itertools
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import replace
from gettext import gettext as _
from gettext import ngettext
from pathlib import Path

from gi.repository import Gio, GLib, Gtk

from penfold.document.annotations import Annotation, Kind
from penfold.document.attachments import FILE_START_BYTES, Attachment, AttachmentError, is_program
from penfold.document.commands.annotations import ChangeAnnotation, DeleteAnnotations
from penfold.document.commands.attachments import AddAttachments, DeleteAttachments, RenameAttachment, name_taken
from penfold.document.conversations import may_change, may_delete, with_replies
from penfold.document.document import OpenDocument
from penfold.document.history import Command, Together
from penfold.home_access import FLATPAK_INFO
from penfold.ui.annotation_editing import locked_notice
from penfold.ui.context_menu import SEPARATOR, custom_item, separator, show_context_menu
from penfold.ui.dialogs.text_question import text_question
from penfold.ui.file_dialogs import file_dialog
from penfold.ui.sidebar.attachments_view import AttachmentsView, why_not_downloaded

# What a file's name cannot have on the computer: it names folders.
FOLDER_SEPARATORS = str.maketrans({"/": "_", "\\": "_", "\0": "_"})

# The start of the name of the folder of the copies opened.
OPENED_PREFIX = "penfold-opened-"
_opened_folder: Path | None = None
_opened_numbers = itertools.count(1)


def file_name(attachment: Attachment) -> str:
    """The name to give an attachment's file on the computer: its own, without anything that would name a folder."""
    return attachment.name.translate(FOLDER_SEPARATORS)


def open_with_system(path: Path, window: Gtk.Window, on_failed: Callable[[], None]) -> None:
    """Open a file with the system's application for its type, without asking which; on_failed, if it cannot.

    In the Flatpak, through the portal (Gtk.FileLauncher), the only way out of it. Anywhere else, directly: GTK would
    use the portal too, which cannot tell which application asks when Penfold runs from the source, so it cannot
    remember the application chosen and asks every time.
    """
    file = Gio.File.new_for_path(str(path))
    if FLATPAK_INFO.exists():

        def on_launched(launcher: Gtk.FileLauncher, result: Gio.AsyncResult) -> None:
            try:
                launcher.launch_finish(result)
            except GLib.Error as error:
                if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    on_failed()

        Gtk.FileLauncher.new(file).launch(window, None, on_launched)
        return

    def on_opened(_source: object, result: Gio.AsyncResult) -> None:
        try:
            Gio.AppInfo.launch_default_for_uri_finish(result)
        except GLib.Error:
            on_failed()

    context = window.get_display().get_app_launch_context()
    Gio.AppInfo.launch_default_for_uri_async(file.get_uri(), context, None, on_opened)


def _folder_for_opening() -> Path:
    """A new folder, only the user's, for the copy of one file opened; they are all removed when Penfold stops.

    Not before: the application that opened a copy may still be reading it when the document is closed.
    """
    global _opened_folder  # noqa: PLW0603 (one folder for the whole application, made when first needed)
    if _opened_folder is None:
        _opened_folder = Path(tempfile.mkdtemp(prefix=OPENED_PREFIX, dir=_place_for_copies()))
        atexit.register(shutil.rmtree, _opened_folder, ignore_errors=True)
    folder = _opened_folder / str(next(_opened_numbers))
    folder.mkdir()
    return folder


def _place_for_copies() -> Path | None:
    """Where to make the folder of the copies opened; None, the system's temporary folder.

    In the Flatpak, its cache folder: its temporary folder is its own, out of the system's sight, so the portal cannot
    open a copy there. The copies left by a Penfold that did not stop properly are removed: only one Penfold runs at a
    time.
    """
    if not FLATPAK_INFO.exists():
        return None
    place = Path(GLib.get_user_cache_dir())
    place.mkdir(parents=True, exist_ok=True)
    for left in place.glob(f"{OPENED_PREFIX}*"):
        shutil.rmtree(left, ignore_errors=True)
    return place


class AttachmentEditing:
    """The window's actions on the files attached to its document, and the menu of an attachment."""

    def __init__(
        self,
        window: Gtk.ApplicationWindow,
        view: AttachmentsView,
        document: Callable[[], OpenDocument | None],
        show_toast: Callable[[str, Command | None], None],
    ) -> None:
        """Add the actions to the window; document gives the document shown, if any."""
        self._window = window
        self._view = view
        self._document = document
        self._show_toast = show_toast
        # The attachment of the menu shown, which its actions act on.
        self.attachment: Attachment | None = None
        self.menu: Gtk.PopoverMenu | None = None
        # How the file of each attachment of a document begins, by its key: its content never changes.
        self._starts: dict[str, bytes] = {}
        self._starts_of: OpenDocument | None = None
        self._actions: dict[str, Gio.SimpleAction] = {}
        for name, handler in {
            "add-attachments": self.ask_for_files,
            "open-attachment": lambda: self._on_menu_target(self.open),
            "download-attachment": lambda: self._on_menu_target(self.download),
            "rename-attachment": lambda: self._on_menu_target(self.rename),
            "delete-attachment": lambda: self._on_menu_target(lambda attachment: self.delete([attachment])),
        }.items():
            action = Gio.SimpleAction(name=name, enabled=False)
            action.connect("activate", lambda _action, _parameter, handler=handler: handler())
            window.add_action(action)
            self._actions[name] = action
        view.connect("open-requested", lambda _view, attachment: self.open(attachment))
        view.connect("download-requested", lambda _view, attachment: self.download(attachment))
        view.connect("menu-requested", lambda _view, attachment, x, y: self.open_menu(attachment, x, y))

    @property
    def may_edit(self) -> bool:
        """Whether attachments may be added, renamed and deleted: the PDF allows modifying its content."""
        document = self._document()
        return document is not None and document.permissions.modify

    def update_actions(self) -> None:
        """Turn "+ Add" on or off, as the document allows (after it is shown, or its permissions changed)."""
        self._actions["add-attachments"].set_enabled(self.may_edit)

    # Opening and downloading.

    def why_not_opened(self, attachment: Attachment) -> str | None:
        """Why an attachment is not opened, if it is not: its file is not in the PDF, or it is a program or a script."""
        reason = why_not_downloaded(attachment)
        if reason is None and self._is_program(attachment):
            reason = _("Programs and scripts can only be downloaded")
        return reason

    def _is_program(self, attachment: Attachment) -> bool:
        """Whether it is a program, by its name (which may change) and how its file begins (read once)."""
        document = self._document()
        if document is not self._starts_of:
            self._starts, self._starts_of = {}, document
        if attachment.key not in self._starts:
            try:
                start = document.attachment_data(attachment)[:FILE_START_BYTES] if document is not None else b""
            except AttachmentError:
                start = b""  # Opening it will say it cannot be read.
            self._starts[attachment.key] = start
        return is_program(attachment.name, self._starts[attachment.key])

    def open(self, attachment: Attachment) -> None:
        """Open a copy of an attachment's file with the system's application; a program, never."""
        document = self._document()
        if document is None:
            return
        reason = self.why_not_opened(attachment)
        if reason is not None:
            self._show_toast(reason, None)
            return
        try:
            copy = _folder_for_opening() / file_name(attachment)
            document.write_attachment(attachment, copy)
        except (AttachmentError, OSError):
            self._could_not_open(attachment)
            return
        open_with_system(copy, self._window, lambda: self._could_not_open(attachment))

    def _could_not_open(self, attachment: Attachment) -> None:
        self._show_toast(_("Could not open “{name}”").format(name=attachment.name), None)

    def download(self, attachment: Attachment) -> None:
        """Ask where to save an attachment's file, proposing its name, and save it there."""
        reason = why_not_downloaded(attachment)
        if reason is not None:
            self._show_toast(reason, None)
            return
        dialog = file_dialog(_("Download Attachment"), file_name(attachment))
        dialog.save(self._window, None, self._on_download_chosen, attachment)

    def _on_download_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult, attachment: Attachment) -> None:
        try:
            chosen = dialog.save_finish(result)
        except GLib.Error:
            return  # Cancelled.
        path = chosen.get_path() if chosen is not None else None
        if path is not None:
            self.download_to(attachment, Path(path))

    def download_to(self, attachment: Attachment, path: Path) -> None:
        """Save an attachment's file to a file of the computer, chosen by the user."""
        document = self._document()
        if document is None:
            return
        try:
            document.write_attachment(attachment, path)
        except AttachmentError:
            self._show_toast(_("Could not download “{name}”").format(name=attachment.name), None)

    # Editing.

    def ask_for_files(self) -> None:
        """Ask for files to attach to the document; several can be chosen, and they are added as one edit."""
        if self.may_edit:
            file_dialog(_("Add Attachments")).open_multiple(self._window, None, self._on_files_chosen)

    def _on_files_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            files = dialog.open_multiple_finish(result)
        except GLib.Error:
            return  # Cancelled.
        self.add_files(_files_of(files))

    def add_files(self, files: list[Gio.File]) -> None:
        """Attach files to the document as one edit, and select them; those that cannot be read are left out."""
        document = self._document()
        if document is None or not self.may_edit:
            return
        taken: list[Attachment] = []
        failed: list[str] = []
        for chosen in files:
            path = chosen.get_path()
            try:
                if path is None:
                    raise AttachmentError(chosen.get_uri())
                taken.append(document.take_file(Path(path)))
            except AttachmentError:
                failed.append(chosen.get_basename() or chosen.get_uri())
        if taken:
            command = AddAttachments(document, taken)
            document.execute(command)
            self._view.select({attachment.key for attachment in command.attachments})
        if len(failed) == 1:
            self._show_toast(_("Could not read “{name}”").format(name=failed[0]), None)
        elif failed:
            count = len(failed)
            text = ngettext("{count} file could not be read", "{count} files could not be read", count)
            self._show_toast(text.format(count=count), None)

    def rename_selected(self) -> bool:
        """Rename the attachment selected (F2), if one alone is and it may be; return whether it was asked."""
        selected = self._view.selected_attachments()
        on_pages = self._view.selected_annotations()
        if len(selected) != 1:
            return False
        if on_pages:
            return self.rename_on_page(on_pages[0])
        if not self.may_edit:
            return False
        self.rename(selected[0])
        return True

    def may_change_on_page(self, annotation: Annotation) -> bool:
        """Whether a file attached to a page may be renamed: the PDF allows annotating, and it is not locked."""
        document = self._document()
        return (
            document is not None
            and document.permissions.annotate
            and annotation.kind is Kind.FILE_ATTACHMENT
            and annotation.file is not None
            and may_change(document.annotations, annotation)
        )

    def rename_on_page(self, annotation: Annotation) -> bool:
        """Ask for a new name for a file attached to a page, and rename it (one edit); return whether it was asked.

        Any name will do but none; one of a PDF keeps the drawing its program made.
        """
        document, file = self._document(), annotation.file
        if document is None or file is None or not self.may_change_on_page(annotation):
            return False

        def rename(name: str) -> None:
            still_there = any(item is annotation for item in document.annotations)
            if name != file.name and still_there and self.may_change_on_page(annotation):
                changed = replace(annotation, file=replace(file, name=name))
                document.execute(ChangeAnnotation(document, annotation, changed))

        dot = file.name.rfind(".")
        question = text_question(_("Rename"), file.name, _("_Save"), rename, selected_end=dot if dot > 0 else None)
        question.present(self._window)
        return True

    def rename(self, attachment: Attachment) -> None:
        """Ask for a new name for an attachment, which no other attachment may have, and rename it."""
        document = self._document()
        if document is None or not self.may_edit:
            return

        def refusal(name: str) -> str | None:
            return _("An attachment with this name already exists") if name_taken(document, attachment, name) else None

        def rename(name: str) -> None:
            if name != attachment.name and attachment in document.attachments:
                document.execute(RenameAttachment(document, attachment, name))

        dot = attachment.name.rfind(".")
        question = text_question(
            _("Rename"), attachment.name, _("_Save"), rename, refusal=refusal, selected_end=dot if dot > 0 else None
        )
        question.present(self._window)

    def delete_selected(self) -> bool:
        """Delete the attachments selected (Delete), as one edit; return whether any may be.

        The document's, with the permission to modify it; those of pages, with the permission to annotate, unless
        locked: those stay, and the notice says how many.
        """
        document = self._document()
        if document is None:
            return False
        of_document = self._of_document(self._view.selected_attachments()) if self.may_edit else []
        on_pages = self._view.selected_annotations() if document.permissions.annotate else []
        kept = [annotation for annotation in on_pages if not may_delete(document.annotations, annotation)]
        on_pages = [annotation for annotation in on_pages if not any(annotation is locked for locked in kept)]
        if not of_document and not on_pages:
            if kept:
                self._show_toast(locked_notice(len(kept)), None)
            return bool(kept)
        commands: list[Command] = []
        if of_document:
            commands.append(DeleteAttachments(document, of_document))
        if on_pages:
            commands.append(DeleteAnnotations(document, with_replies(document.annotations, on_pages)))
        command = commands[0] if len(commands) == 1 else Together(commands)
        document.execute(command)
        self._show_toast(deleted_notice(len(of_document) + len(on_pages), len(kept)), command)
        return True

    def _of_document(self, attachments: list[Attachment]) -> list[Attachment]:
        """Those attached to the document as a whole, not to a page."""
        document = self._document()
        return [attachment for attachment in attachments if document is not None and attachment in document.attachments]

    def delete(self, attachments: list[Attachment]) -> None:
        """Delete attachments as one edit, with a notice to undo it."""
        document = self._document()
        if document is None or not self.may_edit:
            return
        command = DeleteAttachments(document, attachments)
        document.execute(command)
        self._show_toast(deleted_notice(len(attachments)), command)

    # The menu.

    def open_menu(self, attachment: Attachment, x: float, y: float) -> None:
        """Show the menu of an attachment at a point of the view: Open, Download…, Rename… and Delete.

        Open is greyed out for a program; Open and Download, for a file that cannot be read; renaming and deleting,
        without the permission to. The menu does not say why (the user, 2026-12-09).
        """
        if self.menu is not None:
            self.menu.popdown()
        self.attachment = attachment
        self._actions["open-attachment"].set_enabled(self.why_not_opened(attachment) is None)
        self._actions["download-attachment"].set_enabled(why_not_downloaded(attachment) is None)
        for name in ("rename-attachment", "delete-attachment"):
            self._actions[name].set_enabled(self.may_edit)
        custom: dict[str, Gtk.Widget] = {SEPARATOR: separator()}
        menu = show_context_menu(_menu_model(), self._view, (x, y), custom, focus_back=self._view.list)
        menu.connect("closed", lambda closed: GLib.idle_add(self._forget_menu, closed))
        self.menu = menu

    def _forget_menu(self, menu: Gtk.PopoverMenu) -> bool:
        """Once the menu is closed and its action has run, it no longer acts on its attachment."""
        if self.menu is menu:
            self.menu = None
            self.attachment = None
        return GLib.SOURCE_REMOVE

    def _on_menu_target(self, act: Callable[[Attachment], None]) -> None:
        if self.attachment is not None:
            act(self.attachment)


def deleted_notice(count: int, kept: int = 0) -> str:
    """The notice of a deletion: how many attachments were deleted, and how many locked ones were not."""
    deleted = ngettext("Attachment deleted", "{count} attachments deleted", count).format(count=count)
    if not kept:
        return deleted
    # Translators: what follows the annotations deleted, as in "2 annotations deleted; 1 locked one was not".
    return ngettext("{deleted}; {count} locked one was not", "{deleted}; {count} locked ones were not", kept).format(
        deleted=deleted, count=kept
    )


def _menu_model() -> Gio.Menu:
    """The menu of an attachment, one section with a separator of its own before Delete (ui/context_menu.py)."""
    items = Gio.Menu()
    items.append(_("_Open"), "win.open-attachment")
    items.append(_("_Download…"), "win.download-attachment")
    items.append(_("_Rename…"), "win.rename-attachment")
    items.append_item(custom_item(SEPARATOR))
    items.append(_("_Delete"), "win.delete-attachment")
    menu = Gio.Menu()
    menu.append_section(None, items)
    return menu


def _files_of(files: Gio.ListModel | None) -> list[Gio.File]:
    """The files a file chooser gives."""
    if files is None:
        return []
    items = [files.get_item(index) for index in range(files.get_n_items())]
    return [item for item in items if item is not None]
