"""Saving and printing the document of a window, and the question about unsaved changes before it goes.

Saving writes in the background, keeping the window responsive. Before the document is replaced or the window closed,
unsaved changes are asked about: saved, discarded, or kept by cancelling.
"""

import logging
import threading
from collections.abc import Callable
from gettext import gettext as _
from gettext import ngettext
from pathlib import Path
from typing import TYPE_CHECKING

from gi.repository import Adw, Gio, GLib, Gtk

from penfold.document.saving import SavePlan, save
from penfold.errors import SaveError
from penfold.ui.dialogs.print_dialog import PenfoldPrintDialog
from penfold.ui.dialogs.save_as_dialog import PenfoldSaveAsDialog
from penfold.ui.file_dialogs import pdf_file_dialog
from penfold.ui.printing import DocumentPrinting

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

logger = logging.getLogger(__name__)

# Answers to the question about unsaved changes.
RESPONSE_CANCEL = "cancel"
RESPONSE_DISCARD = "discard"
RESPONSE_SAVE = "save"


class DocumentSaving:
    """The window's Save, Save As and Print, and its question about unsaved changes."""

    def __init__(self, window: "PenfoldWindow") -> None:
        """Save and print the document the window shows."""
        self._window = window
        self._saving = False
        # Whether the reader already answered about the unsaved changes before closing the window.
        self._close_confirmed = False

    @property
    def close_confirmed(self) -> bool:
        """Whether the window may close without asking about unsaved changes: they were asked about already."""
        return self._close_confirmed

    def save(self, then: Callable[[bool], object] | None = None) -> None:
        """Save over the document's file, in the background; then says whether it was saved.

        A new document (merged) has no file yet: it is saved as Save As does.
        """
        document = self._window.document
        if document is not None and document.is_new:
            self.save_as(then)
        elif document is not None:
            self._write(document.save_plan(), then)

    def save_as(self, then: Callable[[bool], object] | None = None) -> None:
        """Choose a file and save the document there; it becomes the document's file.

        Asked by the user (without then) for a document with a form, it first asks whether to flatten it, if the PDF
        allows changing its content.
        """
        document = self._window.document
        if document is None:
            return
        if then is None and document.form_fields and document.permissions.modify:
            dialog = PenfoldSaveAsDialog()
            dialog.connect("continue-requested", lambda _dialog, flatten: self._choose_target(None, flatten=flatten))
            dialog.present(self._window)
        else:
            self._choose_target(then, flatten=False)

    def _choose_target(self, then: Callable[[bool], object] | None, *, flatten: bool) -> None:
        """Choose where to save; a flattened copy is proposed as "name_flattened.pdf"."""
        document = self._window.document
        if document is None:
            return
        path = document.path
        if flatten:
            path = path.with_name(path.stem + _("_flattened.pdf"))
        dialog = pdf_file_dialog(_("Save As"), Gio.File.new_for_path(str(path)))
        dialog.save(self._window, None, self._on_save_as_chosen, (then, flatten))

    def _on_save_as_chosen(
        self,
        dialog: Gtk.FileDialog,
        result: Gio.AsyncResult,
        request: tuple[Callable[[bool], object] | None, bool],
    ) -> None:
        then, flatten = request
        try:
            file = dialog.save_finish(result)
        except GLib.Error:
            file = None  # Cancelled.
        path = file.get_path() if file is not None else None
        document = self._window.document
        if document is None or path is None:
            if then is not None:
                then(False)
            return
        self._write(document.save_plan(Path(path), flatten=flatten), then)

    def print_shortcut(self) -> None:
        """Ctrl+P prints; in a PDF that does not allow it, where Print is greyed out, it says so."""
        document = self._window.document
        if document is not None and not document.permissions.print:
            self._window.toast_overlay.add_toast(Adw.Toast(title=_("This PDF does not allow printing")))
        else:
            self._window.activate_action("win.print", None)

    def open_print_dialog(self) -> None:
        """Ask which annotations to print, then print with the system's dialogue.

        Without any annotation there is nothing to ask: the system's dialogue opens at once.
        """
        document = self._window.document
        if document is None:
            return
        printing = DocumentPrinting(self._window, document, self._window.show_message)
        if not document.annotations:
            printing.start(frozenset())
            return
        dialog = PenfoldPrintDialog()
        dialog.connect("print-requested", lambda _dialog, left_out: printing.start(left_out))
        dialog.present(self._window)

    def _write(self, plan: SavePlan, then: Callable[[bool], object] | None) -> None:
        """Write a plan in a worker thread, keeping the window responsive; report how it went in the main thread."""
        window = self._window
        document = window.document
        self._saving = True
        self.update_actions()

        def work() -> None:
            try:
                failed = save(plan)
            except SaveError:
                logger.exception("Could not save %s", plan.target)
                GLib.idle_add(finish, False, 0)
            else:
                GLib.idle_add(finish, True, failed)

        def finish(saved: bool, failed_fields: int) -> bool:
            self._saving = False
            if failed_fields:
                # A field that fails does not stop the save, but the reader must know.
                message = ngettext(
                    "The value of {count} form field could not be saved",
                    "The values of {count} form fields could not be saved",
                    failed_fields,
                )
                window.toast_overlay.add_toast(Adw.Toast(title=message.format(count=failed_fields)))
            if document is not None and document is window.document:
                if saved and plan.flatten:
                    # An exported copy: the document keeps its file and its changes.
                    message = _("Flattened copy saved as “{name}”").format(name=plan.target.name)
                    window.toast_overlay.add_toast(Adw.Toast(title=message))
                elif saved:
                    document.mark_saved(plan)
                else:
                    window.show_message(_("Could not save “{name}”").format(name=plan.target.name))
            self.update_actions()
            if then is not None:
                then(saved)
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, name="penfold-save", daemon=True).start()

    def update_actions(self) -> None:
        """Save while not saving; a PDF with permissions too, keeping them. Print only if the PDF allows it.

        A signed PDF is never saved over (it has no changes to save, and saving would break its signatures).
        """
        document = self._window.document
        enabled = document is not None and not self._saving
        for name, allowed in (
            ("save", document is not None and not document.signed),
            ("save-as", True),
            ("print", document is not None and document.permissions.print),
        ):
            self._window.enable_action(name, enabled and allowed)

    def confirm_discard(self, then: Callable[[bool], object]) -> None:
        """Before the document is replaced or closed, ask what to do with unsaved changes; then says whether to go on.

        Without unsaved changes nothing is asked. Save saves (asking where if it has to) and goes on only if it was
        saved; Discard goes on; Cancel, or closing the question, does not. What is being edited on a page counts: it is
        accepted first, as closing the window does (a text box being written, with Ctrl+Q or Ctrl+O).
        """
        window = self._window
        window.document_view.finish_editing()
        document = window.document
        if document is None or not document.is_modified:
            then(True)
            return
        dialog = _save_question()
        dialog.connect("response", self._on_unsaved_response, then)
        window.present()
        dialog.present(window)

    def _on_unsaved_response(self, dialog: Adw.AlertDialog, response: str, then: Callable[[bool], object]) -> None:
        # Closing the question answers again with the close response: only the first answer counts.
        dialog.disconnect_by_func(self._on_unsaved_response)
        if response == RESPONSE_SAVE:
            self.save(then)
        else:
            then(response == RESPONSE_DISCARD)

    def close_after_asking(self, then: Callable[[bool], object] | None = None) -> None:
        """Close the window, asking first about unsaved changes; then says whether it closed (Ctrl+Q).

        With a dialogue open (Properties…), it does what closing the window does with libadwaita: it closes the
        dialogue, as Esc does, keeping what was chosen in it, and the window stays. Waiting for the dialogue to close
        the window then would close it without asking about what was changed in the dialogue.
        """
        window = self._window
        dialog = window.get_visible_dialog()
        if dialog is not None:
            dialog.close()
            if then is not None:
                then(False)
            return

        def close(proceed: bool) -> None:
            if proceed:
                self._close_confirmed = True
                # The window refuses to close while the question is still on it: close once it has gone.
                question = window.get_visible_dialog()
                if question is None:
                    window.close()
                else:
                    question.connect("closed", lambda _question: window.close())
            if then is not None:
                then(proceed)

        self.confirm_discard(close)


def _save_question() -> Adw.AlertDialog:
    """Save, discard or keep the unsaved changes of a document.

    The document's name is in the title of the window behind. In the heading, a long name would wrap, and GTK warns
    about a heading that wraps.
    """
    dialog = Adw.AlertDialog(
        heading=_("Save Changes?"),
        body=_("The document contains unsaved changes. If you don’t save them, they will be permanently lost."),
        close_response=RESPONSE_CANCEL,
        default_response=RESPONSE_SAVE,
    )
    dialog.add_response(RESPONSE_CANCEL, _("_Cancel"))
    dialog.add_response(RESPONSE_DISCARD, _("_Discard"))
    dialog.add_response(RESPONSE_SAVE, _("_Save"))
    dialog.set_response_appearance(RESPONSE_DISCARD, Adw.ResponseAppearance.DESTRUCTIVE)
    dialog.set_response_appearance(RESPONSE_SAVE, Adw.ResponseAppearance.SUGGESTED)
    return dialog
