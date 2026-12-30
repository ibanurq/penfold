"""Opening documents in a window: a PDF chosen, dropped or recent, with its password if it has one, and merged files.

A PDF already open in a window is not opened twice: that window comes to the front. With a document shown, one chosen
may open in a new window, as Preferences say. The history keeps the documents opened and where each one was left.
"""

import logging
from collections.abc import Callable, Sequence
from gettext import gettext as _
from gettext import ngettext
from pathlib import Path
from typing import TYPE_CHECKING

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

from penfold import config
from penfold.document.document import OpenDocument, PdfToMerge
from penfold.document.image_pages import is_image
from penfold.document.protection import Protection
from penfold.document.signatures import Signature
from penfold.document.sources import starts_as_pdf
from penfold.errors import DocumentOpenError, ImageOpenError, PasswordRequiredError, PenfoldError
from penfold.ui.dialogs.merge_dialog import MergeRequest, PenfoldMergeDialog
from penfold.ui.dialogs.password_question import password_question
from penfold.ui.document_view import ReadingPosition
from penfold.ui.given_files import dropped_files, paths_of
from penfold.ui.image_converting import ImageConversion
from penfold.ui.open_failure import damaged_pdf, file_reason, open_failure, unreadable_drop
from penfold.ui.preferences_dialog import OPEN_IN_NEW_WINDOWS_KEY, REMEMBER_POSITION_KEY, RESPECT_PERMISSIONS_KEY
from penfold.ui.recent_documents import recent_documents
from penfold.ui.recent_list import RecentPopover

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

logger = logging.getLogger(__name__)

# Bringing another window forward: how long to wait for this one to have the focus back (after a file chooser), and
# then for the other one to have it, before offering a button that brings it.
FOCUS_WAIT_MS = 1000
FORWARD_CHECK_MS = 500


class DocumentOpening:
    """What a window opens, and its recent documents: the history, with where each document was left."""

    def __init__(
        self,
        window: "PenfoldWindow",
        showing: Callable[[Path], "PenfoldWindow | None"],
        new_window: Callable[[Gtk.Application], "PenfoldWindow"],
    ) -> None:
        """Open documents in a window; showing gives the window that shows a PDF, if any, and new_window makes one."""
        self._window = window
        self._showing = showing
        self._new_window = new_window
        self._settings = Gio.Settings(schema_id=config.APP_ID)
        self._history = recent_documents(self._settings)
        self._set_up_recent_documents()
        drop_target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop_target.connect("drop", self._on_drop)
        # On what the window holds, not on the window: with a dialogue open, libadwaita lets no drag reach the contents.
        # The window would see it come in, but not end, and the next file dropped would be lost.
        window.toast_overlay.add_controller(drop_target)

    def open_file(self, path: Path) -> bool:
        """Show a PDF in this window and return True; if it cannot be opened, say so and keep what was shown.

        A PDF that needs a password is shown once it is typed: False until then.
        """
        return self._open(path, self._window.show_document)

    @property
    def opens_in_new_windows(self) -> bool:
        """Whether a PDF chosen here opens in a new window: with a document shown, if Preferences say so."""
        return self._window.document is not None and self._settings.get_boolean(OPEN_IN_NEW_WINDOWS_KEY)

    def _open_in_new_window(self, path: Path, application: Gtk.Application) -> None:
        """Open a PDF in a new window, created only once it is open: a password, or why it cannot be opened, here.

        If this window was closed meanwhile (the new one waits for it to have the focus), the new window opens it as a
        PDF opened from the desktop: the password, or why it cannot be opened, there.
        """
        if self._window.get_visible():
            self._open(path, self._show_in_new_window)
            return
        window = self._new_window(application)
        window.present()
        window.document_opening.open_file(path)

    def _open(self, path: Path, show: Callable[[OpenDocument], bool], password: str = "") -> bool:
        try:
            document = OpenDocument.open(path, password)
        except PasswordRequiredError:
            self._ask_password(path, show)
            return False
        except DocumentOpenError as error:
            self._cannot_open(path, error)
            return False
        return show(document)

    def go_on_with(self, copy: Path, protection: Protection) -> bool:
        """Show, instead of the document shown, a copy just made of it with its changes, where it was being read.

        It is opened with the passwords it was made with, as far as they are known. Return True; if the copy cannot be
        opened, say so and keep what was shown.
        """

        def show(document: OpenDocument) -> bool:
            if protection.permissions_password:
                document.unlock_protection(protection.permissions_password)
            return self._window.show_document(document, goes_on=True)

        return self._open(copy, show, protection.password)

    def _show_in_new_window(self, document: OpenDocument) -> bool:
        application = self._window.get_application()
        assert application is not None
        window = self._new_window(application)
        window.present()
        if window.show_document(document, quiet=True):
            return True
        window.destroy()
        self._window.show_message(damaged_pdf())
        return False

    def view_signed_file(self, signature: Signature) -> None:
        """Show, in another window and only to be read, the file in which a signature of the document was made.

        If one already shows it, that one comes to the front.
        """
        document, application = self._window.document, self._window.get_application()
        if document is None or application is None:
            return
        for other in application.get_windows():
            shown = other.document if isinstance(other, type(self._window)) else None
            if shown is not None and shown.signed_version is signature:
                other.present()
                return
        try:
            signed = document.open_signed_file(signature)
        except DocumentOpenError as error:
            self._cannot_open(document.path, error)
            return
        self._show_in_new_window(signed)

    def open_last_document(self) -> bool:
        """At start, show the last document shown (the first of the history) and return True.

        If there is none, or it no longer exists or cannot be opened, the welcome page stays, saying nothing. One
        that needs a password asks for it, as when opened by hand (False until it is typed).
        """
        documents = self._history.documents()
        if not documents or not documents[0].is_file():
            return False
        path = documents[0]
        try:
            document = OpenDocument.open(path)
        except PasswordRequiredError:
            self._ask_password(path)
            return False
        except DocumentOpenError:
            logger.info("Could not open the last document, %s", path, exc_info=True)
            return False
        return self._window.show_document(document, quiet=True)

    def open_recent(self, path: Path) -> None:
        """Open a recent document in this window, asking first about unsaved changes.

        One that no longer exists says so, always in the same words, and goes out of the list.
        """
        if not path.is_file():
            self._history.forget(path)
            self._window.toast_overlay.add_toast(Adw.Toast(title=_("This document no longer exists or has been moved")))
            return
        self.open_chosen(path)

    def open_chosen(self, path: Path, *, asked: bool = False) -> None:
        """Open a PDF chosen in this window (Recent, Open… or dropped).

        A PDF already open in a window is not opened twice: that window comes to the front, and its own does nothing.
        Otherwise it opens in a new window if Preferences say so and there is a document here (once this window has
        the focus back, so that the new one comes to the front), or else here, asking first about unsaved changes,
        unless it was asked already (asked: Open… asks before the file chooser).
        """
        showing = self._showing(path)
        if showing is not None:
            self.bring_forward(showing)
        elif self.opens_in_new_windows:
            application = self._window.get_application()
            assert application is not None
            self._once_active(lambda: self._open_in_new_window(path, application))
        elif asked:
            self.open_file(path)
        else:
            self._window.document_saving.confirm_discard(lambda proceed: proceed and self.open_file(path))

    def bring_forward(self, other: "PenfoldWindow") -> None:
        """Bring another window to the front, as soon as this one has the focus (it may be back from a file chooser).

        GNOME brings a window forward only when asked from the one with the focus, right after something the user did.
        When it does not (a PDF dropped from the file manager, which has the focus), a toast here says so, with a button
        that brings it: a click of the user's own. This window itself is already in front: nothing happens.
        """
        if other is not self._window:
            self._once_active(lambda: self._present_other(other))

    def _once_active(self, then: Callable[[], object]) -> None:
        """Call then at once if the window has the focus, or else once it has it, or after FOCUS_WAIT_MS without it."""
        window = self._window
        if window.is_active():
            then()
            return
        waiting: dict[str, int] = {}

        def go() -> None:
            window.disconnect(waiting["handler"])
            then()

        def on_active(_window: Gtk.Window, _property: GObject.ParamSpec) -> None:
            if window.is_active():
                GLib.source_remove(waiting["timeout"])
                go()

        def on_timeout() -> bool:
            go()
            return GLib.SOURCE_REMOVE

        waiting["handler"] = window.connect("notify::is-active", on_active)
        waiting["timeout"] = GLib.timeout_add(FOCUS_WAIT_MS, on_timeout)

    def _present_other(self, other: "PenfoldWindow") -> None:
        self._show_other(other)
        GLib.timeout_add(FORWARD_CHECK_MS, self._offer_to_show, other)

    def _offer_to_show(self, other: "PenfoldWindow") -> bool:
        if self._window.get_visible() and other.get_visible() and not other.is_active():
            toast = Adw.Toast(title=_("This document is already open in another window"), button_label=_("_Show"))
            toast.connect("button-clicked", lambda _toast: self._show_other(other))
            self._window.toast_overlay.add_toast(toast)
        return GLib.SOURCE_REMOVE

    @staticmethod
    def _show_other(other: "PenfoldWindow") -> None:
        if other.get_visible():  # It may have been closed meanwhile.
            other.present()

    def _set_up_recent_documents(self) -> None:
        """The clock of the welcome page and Recent in each main menu ☰ open the drop-down of the recent documents.

        Without any to show, they are grey. They follow the file of the history, which other windows and Preferences
        change too.
        """
        window = self._window
        self.recent_popover = self._new_recent_popover()
        window.recent_button.set_popover(self.recent_popover)
        # Recent opens it under the button of the menu chosen, once the menu has closed.
        self.menu_recent_popover = self._new_recent_popover()
        self.menu_recent_popover.connect("closed", lambda _popover: GLib.idle_add(self._take_away_menu_recent))
        self._main_menu_button = window.welcome_menu_button
        for button in (
            window.welcome_menu_button,
            window.sidebar.main_menu_button,
            window.document_header.main_menu_button,
        ):
            menu = button.get_popover()
            assert menu is not None
            menu.connect("show", lambda _menu, button=button: setattr(self, "_main_menu_button", button))
        self._recent_action = Gio.SimpleAction(name="recent-documents")
        self._recent_action.connect("activate", lambda _action, _parameter: GLib.idle_add(self._show_menu_recent))
        window.add_action(self._recent_action)
        self._history_monitor = self._history.watch(self._on_history_changed)
        self.show_recent_documents()

    def _new_recent_popover(self) -> RecentPopover:
        popover = RecentPopover(self._history, self._recent_shown)
        popover.connect("document-chosen", lambda _popover, path: self.open_recent(Path(path)))
        return popover

    def _show_menu_recent(self) -> bool:
        """Open the drop-down of the recent documents under the main menu ☰ it was chosen in."""
        popover = self.menu_recent_popover
        if popover.get_parent() is not self._main_menu_button:
            if popover.get_parent() is not None:
                popover.unparent()
            popover.set_parent(self._main_menu_button)
        popover.popup()
        return GLib.SOURCE_REMOVE

    def _take_away_menu_recent(self) -> bool:
        """Once closed, the drop-down leaves its button; not if it has been opened again meanwhile."""
        if self.menu_recent_popover.get_parent() is not None and not self.menu_recent_popover.get_visible():
            self.menu_recent_popover.unparent()
        return GLib.SOURCE_REMOVE

    def _recent_shown(self) -> list[Path]:
        """The recent documents to show: all but the one in this window, which is already in sight."""
        document = self._window.document
        shown = document.path.absolute() if document is not None and document.has_file else None
        return [path for path in self._history.documents() if path != shown]

    def _on_history_changed(self) -> None:
        """Follow the history while the window is open; once it is closed, stop watching it.

        A closed window may live on a while (Python still refers to it), but its menus are no longer to be touched.
        """
        if self._window.get_application() is None:  # Closed: GTK does not emit "destroy" while Python refers to it.
            self._history_monitor.cancel()
            return
        self.show_recent_documents()

    def show_recent_documents(self) -> None:
        """Offer the recent documents if there are any to show; else grey them out."""
        available = bool(self._recent_shown())
        self._window.recent_button.set_sensitive(available)
        self._recent_action.set_enabled(available)

    def _ask_password(self, path: Path, show: Callable[[OpenDocument], bool] | None = None) -> None:
        """Ask for the password of a PDF until it opens, or until Cancel; then show it (by default, in this window)."""
        show = show or self._window.show_document

        def try_password(password: str) -> bool:
            try:
                document = OpenDocument.open(path, password)
            except PasswordRequiredError:
                return False
            except DocumentOpenError as error:
                self._cannot_open(path, error)
                return True
            show(document)
            return True

        password_question(path.name, try_password).present(self._window)

    def _cannot_open(self, path: Path, error: DocumentOpenError) -> None:
        logger.warning("Could not open %s (%s)", path, type(error).__name__)
        self._window.show_message(*open_failure(error))

    def merge_files(self, paths: list[Path], without_path: Sequence[str] = ()) -> None:
        """Open Merge Files, with these files in the list, asking first about unsaved changes.

        It says which are left out: those that are neither PDFs nor images or cannot be read, as the ones without a
        path, by their names.
        """

        def open_dialog(proceed: bool) -> None:
            if not proceed:
                return
            dialog = PenfoldMergeDialog()
            dialog.connect("merge-requested", self._on_merge_requested)
            # Shown first: what it says of the files (a password, those left out) shows in it, not in a window apart.
            dialog.present(self._window)
            dialog.add_files(paths, without_path)

        self._window.document_saving.confirm_discard(open_dialog)

    def _on_merge_requested(self, dialog: PenfoldMergeDialog, request: MergeRequest) -> None:
        """Merge what was chosen, once the images, if any, are made pages; the dialogue waits for them."""
        pdfs = [file for file in request.files if isinstance(file, PdfToMerge)]
        if len(pdfs) == len(request.files):
            dialog.finish()
            self.merge(pdfs, request)
            return
        ImageConversion(
            dialog, request.files, finished=lambda files: self.merge(files, request), failed=self._cannot_merge
        ).start()

    def _cannot_merge(self, error: Exception) -> None:
        """Say that the files cannot be merged; if it is for an image, which one."""
        body = file_reason(error.path.name, error) if isinstance(error, ImageOpenError) else ""
        self._window.show_message(_("Could not merge the files"), body)

    def merge(self, files: Sequence[PdfToMerge], request: MergeRequest) -> None:
        """Show the files merged as asked, unsaved, and say so, or that they cannot be; the images are PDFs already."""
        window = self._window
        try:
            document = OpenDocument.merge(
                files,
                request.proposed,
                order=request.order,
                bookmark_per_file=request.bookmark_per_file,
                keep_bookmarks=request.keep_bookmarks,
                respect_permissions=self._settings.get_boolean(RESPECT_PERMISSIONS_KEY),
            )
        except PenfoldError as error:
            logger.warning("Could not merge (%s)", type(error).__name__)
            window.show_message(_("Could not merge the files"))
            return
        # Its pages may not be drawable (Poppler counts fewer than pikepdf): its file, not saved yet, is not named.
        if not window.show_document(document, quiet=True):
            window.show_message(_("Could not merge the files"))
            return
        count = document.page_count
        window.toast_overlay.add_toast(
            Adw.Toast(
                title=ngettext("Files merged: {count} page", "Files merged: {count} pages", count).format(count=count)
            )
        )

    def remembered_position(self, document: OpenDocument) -> ReadingPosition | None:
        """Where the document was left, if positions are remembered; never for one without a file of its own."""
        if not document.has_file or not self._settings.get_boolean(REMEMBER_POSITION_KEY):
            return None
        return self._history.position(document.path)

    def remember_document(self, *, with_position: bool = False) -> None:
        """Put the document shown first in the history, if it has a file (not a new one, nor a signed version).

        It is remembered when shown, when saved under another name and when closed or replaced; then with where it is
        being read, if positions are remembered.
        """
        document = self._window.document
        if document is None or not document.has_file:
            return
        position = None
        if with_position and self._settings.get_boolean(REMEMBER_POSITION_KEY):
            position = self._window.document_view.reading_position()
        self._history.remember(document.path, position)

    def _on_drop(self, _target: Gtk.DropTarget, value: Gdk.FileList | None, _x: float, _y: float) -> bool:
        """A PDF dropped on the window opens as one chosen in it (see open_chosen).

        Several at once, or an image, open Merge Files with them in the list. A message says when there is none that can
        be read.
        """
        paths, without_path = paths_of(dropped_files(value))
        if len(paths) > 1 or (paths and not starts_as_pdf(paths[0]) and is_image(paths[0])):
            self.merge_files(paths, without_path)
        elif paths:
            self.open_chosen(paths[0])
        else:
            self._window.show_message(*unreadable_drop())
        return bool(paths)
