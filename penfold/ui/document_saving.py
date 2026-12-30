"""Saving and printing the document of a window, and the question about unsaved changes before it goes.

Saving writes in the background, keeping the window responsive. Before the document is replaced or the window closed,
unsaved changes are asked about: saved, discarded, or kept by cancelling. While something is being written from the
document in the background (a save, pages extracted, a print), that waits for it to end: what is being saved may be
all there was to save, and the rest reads the document. Meanwhile the reader may go on working in the window (a comment
being written, a file chooser, Properties…): a key pressed or a click there and what waited no longer goes on, so that
nothing closes or is replaced under them. A dialogue open on the window applies what was chosen in it only as it
closes: until then it is not a change, so nothing goes on over it either.
"""

import logging
import threading
from collections.abc import Callable
from gettext import gettext as _
from gettext import ngettext
from pathlib import Path
from typing import TYPE_CHECKING

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from penfold.document.saving import SavePlan, save
from penfold.errors import FileInUseError, SaveError
from penfold.ui.dialogs.print_dialog import PenfoldPrintDialog
from penfold.ui.dialogs.save_as_dialog import PenfoldSaveAsDialog
from penfold.ui.file_dialogs import pdf_file_dialog
from penfold.ui.printing import DocumentPrinting
from penfold.ui.save_failure import save_failure
from penfold.ui.signed_document import proposed_path, saves_over

if TYPE_CHECKING:
    from penfold.document.document import OpenDocument
    from penfold.ui.window import PenfoldWindow

logger = logging.getLogger(__name__)

# Answers to the question about unsaved changes.
RESPONSE_CANCEL = "cancel"
RESPONSE_DISCARD = "discard"
RESPONSE_SAVE = "save"

# What the reader does in the window: what waits for the writes to end no longer goes on (see _on_event).
READER_ACTS = frozenset({Gdk.EventType.KEY_PRESS, Gdk.EventType.BUTTON_PRESS, Gdk.EventType.TOUCH_BEGIN})


class DocumentSaving:
    """The window's Save, Save As and Print, and its question about unsaved changes."""

    def __init__(self, window: "PenfoldWindow") -> None:
        """Save and print the document the window shows."""
        self._window = window
        self._saving = False
        # How many writes from the document are going on in the background: a save, pages extracted, a print.
        self._writes = 0
        # Whether the reader already answered about the unsaved changes before closing the window.
        self._close_confirmed = False
        # What waits for the writes to end before asking about unsaved changes (it is told whether to go on).
        self._waiting: Callable[[bool], object] | None = None
        # The question about unsaved changes once answered, until it has closed: what it went on to finds it still open.
        self._answered: Adw.AlertDialog | None = None
        # Every key pressed and every click in the window, before anything in it answers them.
        watching = Gtk.EventControllerLegacy(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        watching.connect("event", self._on_event)
        window.add_controller(watching)

    @property
    def may_close(self) -> bool:
        """Whether the window may close at once: nothing is being written and nothing is unsaved, or it was asked."""
        document = self._window.document
        return self._close_confirmed or not (self._writes or (document is not None and document.is_modified))

    def save(self, then: Callable[[bool], object] | None = None) -> None:
        """Save over the document's file, in the background; then, if it is written, waits for it (see _write).

        A new document (merged) has no file yet, and that of a signed PDF or a PDF/A stays as it is
        (signed_document.saves_over): they are saved as Save As does. If no file is chosen, then is told not to go on.
        """
        document = self._window.document
        if document is not None and (document.is_new or not saves_over(document)):
            self.save_as(then)
        elif document is not None:
            self._write(document.save_plan(), then)

    def save_shortcut(self) -> None:
        """Ctrl+S saves; in a PDF not saved over (signed, or PDF/A), where Save is greyed out, it asks where to save.

        What is being edited on a page counts: it is accepted first. Without changes, nothing is asked.
        """
        window = self._window
        window.document_view.finish_editing()
        document = window.document
        if document is None or saves_over(document):
            window.activate_action("win.save", None)
        elif document.is_modified:
            window.activate_action("win.save-as", None)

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
        """Choose where to save; a flattened copy is proposed as "name_flattened.pdf".

        For a signed PDF or a PDF/A with changes, another name is proposed too (signed_document.proposed_path).
        """
        document = self._window.document
        if document is None:
            return
        path = document.path
        path = path.with_name(path.stem + _("_flattened.pdf")) if flatten else proposed_path(document)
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
        printing = DocumentPrinting(self._window, document, self._window.show_message, writing=self.background_write)
        if not document.annotations:
            printing.start(frozenset())
            return
        dialog = PenfoldPrintDialog()
        dialog.connect("print-requested", lambda _dialog, left_out: printing.start(left_out))
        dialog.present(self._window)

    def _write(self, plan: SavePlan, then: Callable[[bool], object] | None) -> None:
        """Write a plan in a worker thread, keeping the window responsive; report how it went in the main thread.

        Then (what Save in the question about unsaved changes goes on to) waits for the save, as a request made while it
        is written does: asked again meanwhile, only the last goes on; once saved, it asks about what changed meanwhile.
        """
        window = self._window
        document = window.document
        self._saving = True
        written = self.background_write()
        self.update_actions()
        if then is not None:
            self._wait(then)

        def work() -> None:
            try:
                failed = save(plan)
            except FileInUseError as error:
                logger.warning("Could not save %s: another program has it open", plan.target)
                GLib.idle_add(finish, 0, error)
            except SaveError as error:
                logger.exception("Could not save %s", plan.target)
                GLib.idle_add(finish, 0, error)
            else:
                GLib.idle_add(finish, failed, None)

        def finish(failed_fields: int, error: SaveError | None) -> bool:
            self._saving = False
            self._report(plan, document, failed_fields, error)
            self.update_actions()
            written(error is None)
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, name="penfold-save", daemon=True).start()

    def _report(
        self, plan: SavePlan, document: "OpenDocument | None", failed_fields: int, error: SaveError | None
    ) -> None:
        """Tell how a save went (error is None if saved); the document saved is marked so, if still the window's."""
        window = self._window
        if failed_fields:
            # A field that fails does not stop the save, but the reader must know.
            message = ngettext(
                "The value of {count} form field could not be saved",
                "The values of {count} form fields could not be saved",
                failed_fields,
            )
            window.toast_overlay.add_toast(Adw.Toast(title=message.format(count=failed_fields)))
        if document is None or document is not window.document:
            return
        if error is not None:
            window.show_message(*save_failure(error))
        elif plan.flatten or document.signed_version is not None:
            # An exported copy: the document keeps its file and its changes. A signed version goes on being one.
            message = _("Flattened copy saved as “{name}”") if plan.flatten else _("Signed version saved as “{name}”")
            title = message.format(name=plan.target.name)
            window.toast_overlay.add_toast(Adw.Toast(title=title, use_markup=False))
        else:
            document.mark_saved(plan)

    def background_write(self) -> Callable[[bool], None]:
        """Count something written from the document in the background (a save, pages extracted, a print) until it ends.

        Replacing the document or closing the window waits for it (see confirm_discard). What is returned is called
        once it ends, with whether it went well: if not, what waits does not go on (the reader has just been told).
        """
        self._writes += 1
        ended = False

        def end(went_well: bool) -> None:
            nonlocal ended
            if ended:
                return
            ended = True
            self._writes -= 1
            if not went_well:
                waiting, self._waiting = self._waiting, None
                if waiting is not None:
                    waiting(False)
            if not self._writes:
                self._after_writing()

        return end

    def update_actions(self) -> None:
        """Save while not saving; a PDF with permissions too, keeping them. Print only if the PDF allows it.

        A signed PDF is not saved over until it is saved in a copy, unless Preferences say so; nor is a PDF/A.
        """
        document = self._window.document
        enabled = document is not None and not self._saving
        for name, allowed in (
            ("save", document is not None and saves_over(document)),
            ("save-as", True),
            ("print", document is not None and document.permissions.print),
        ):
            self._window.enable_action(name, enabled and allowed)

    def confirm_discard(self, then: Callable[[bool], object]) -> None:
        """Before the document is replaced or closed, ask what to do with unsaved changes; then says whether to go on.

        Without unsaved changes nothing is asked. Save saves (asking where if it has to) and waits for that save as
        below; Discard goes on; Cancel, or closing the question, does not. What is being edited on a page counts: it is
        accepted first, as closing the window does (a text box being written, with Ctrl+Q or Ctrl+O).

        With a dialogue open (Properties…), it does what closing the window does with libadwaita: it closes the
        dialogue, as Esc does, keeping what was chosen in it as a change, and does not go on; asked again, it asks.

        While something is being written from the document (a save, pages extracted, a print), it waits for it to end,
        and asks only about what is still unsaved then; if it went wrong, or the reader went on working in the window
        meanwhile (see _on_event), it does not go on.
        """
        window = self._window
        window.document_view.finish_editing()
        document = window.document
        dialog = self._dialogue_open()
        # Without a document nothing is lost: PDFs from the desktop are merged in an empty window with Preferences open.
        if document is not None and dialog is not None:
            dialog.close()
            then(False)
            return
        if self._writes:
            self._wait(then)
            return
        if document is None or not document.is_modified:
            then(True)
            return
        question = _save_question()
        question.connect("response", self._on_unsaved_response, then)
        question.connect("closed", self._on_question_closed)
        window.present()
        question.present(window)

    def _dialogue_open(self) -> Adw.Dialog | None:
        """The dialogue open on the window, if any; not the question about unsaved changes once answered (closing)."""
        dialog = self._window.get_visible_dialog()
        return None if dialog is self._answered else dialog

    def _wait(self, then: Callable[[bool], object]) -> None:
        """Ask once the writes end; asked again meanwhile, only the last goes on: the one before is told not to."""
        waiting, self._waiting = self._waiting, then
        if waiting is not None:
            waiting(False)

    def _on_event(self, controller: Gtk.EventControllerLegacy, _event: object) -> bool:
        """A key pressed, a click or a touch in the window: what waits for the writes is told not to go on.

        The reader went on working in the window (writing a comment, choosing a folder, in Properties…): closing it or
        replacing its document once the writes end would lose what they were doing. Nothing says so; asked again, it
        waits again. A key that asks again (Ctrl+W twice) only ends the wait before it: the last one goes on.
        """
        event = controller.get_current_event()  # PyGObject gives None for the event of this signal.
        if self._waiting is not None and event is not None and event.get_event_type() in READER_ACTS:
            waiting, self._waiting = self._waiting, None
            waiting(False)
        return Gdk.EVENT_PROPAGATE

    def _after_writing(self) -> None:
        """What waited for the writes asks now about what is still unsaved (one that went wrong already told it no).

        It does not go on with a dialogue open (Properties…): what it applies as it closes is not a change yet. The
        dialogue stays; asked again once it has closed, it asks.
        """
        waiting, self._waiting = self._waiting, None
        if waiting is not None and self._dialogue_open() is None:
            self.confirm_discard(waiting)
        elif waiting is not None:
            waiting(False)

    def _on_unsaved_response(self, dialog: Adw.AlertDialog, response: str, then: Callable[[bool], object]) -> None:
        # Closing the question answers again with the close response: only the first answer counts.
        dialog.disconnect_by_func(self._on_unsaved_response)
        self._answered = dialog
        if response == RESPONSE_SAVE:
            self.save(then)
        else:
            then(response == RESPONSE_DISCARD)

    def _on_question_closed(self, dialog: Adw.AlertDialog) -> None:
        if self._answered is dialog:
            self._answered = None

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
