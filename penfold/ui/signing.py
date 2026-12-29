"""Signing the document from the window: the dialogue, the signature and the copy at the end.

The certificate is chosen in the dialogue (certificate_choice.py). The document is signed in the background, as it takes
a while, in a copy, with its changes, and the window goes on with it: the file it had stays as it was. Closing the
dialogue before then stops everything, and there is no copy.
"""

import logging
import threading
from gettext import gettext as _
from pathlib import Path
from typing import TYPE_CHECKING

from gi.repository import Adw, Gio, GLib, Gtk

from penfold.document.document import OpenDocument
from penfold.errors import SaveError, SigningError
from penfold.signing.signed_copy import SigningPlan, sign_document
from penfold.signing.signer import Signer
from penfold.ui.certificate_choice import CertificateChoice
from penfold.ui.dialogs.sign_dialog import PenfoldSignDialog
from penfold.ui.file_dialogs import chosen_path, pdf_file_dialog
from penfold.ui.save_failure import save_cause
from penfold.ui.signed_document import signed_path

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

logger = logging.getLogger(__name__)


class DocumentSigning:
    """Signing a document from its window, once."""

    def __init__(self, window: "PenfoldWindow", document: OpenDocument) -> None:
        """Prepare to sign a document shown in a window."""
        self._window = window
        self._document = document
        self._dialog = PenfoldSignDialog(may_limit=not document.signed)
        self._certificate = CertificateChoice(window, self._dialog)
        self._is_stopped = False

    def open_dialog(self) -> None:
        """Ask with what certificate to sign it, and what may be changed afterwards."""
        dialog = self._dialog
        dialog.connect("sign-requested", lambda _dialog: self._choose_target())
        dialog.connect("closed", lambda _dialog: self.stop())
        dialog.present(self._window)
        self._certificate.find()

    def stop(self) -> None:
        """Stop, if it is not done: the dialogue was closed, also with the window, or the document is being closed."""
        self._is_stopped = True
        self._certificate.stop()

    def _choose_target(self) -> None:
        proposed = Gio.File.new_for_path(str(signed_path(self._document)))
        pdf_file_dialog(_("Save As"), proposed).save(self._window, None, self._on_target_chosen)

    def _on_target_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        path, signer = chosen_path(lambda: dialog.save_finish(result)), self._certificate.signer
        if path is not None and signer is not None and not self._is_stopped:
            self._sign(SigningPlan.take(self._document, path, self._dialog.limit), signer)

    def _sign(self, plan: SigningPlan, signer: Signer) -> None:
        """Sign the document in a worker thread, keeping the window responsive."""
        self._dialog.set_busy(True)
        written = self._window.document_saving.background_write()

        def work() -> None:
            try:
                sign_document(plan, signer)
            except SigningError as error:
                if not self._is_stopped:
                    logger.exception("Could not sign %s", plan.saving.target)
                GLib.idle_add(finish, error)
            else:
                GLib.idle_add(finish, None)

        def finish(error: SigningError | None) -> bool:
            if self._is_stopped:
                # Nobody waits for the copy any more: whoever waits to close the document goes on.
                written(True)
            elif error is not None:
                written(False)
                self._on_failed(error)
            else:
                written(True)
                self._on_signed(plan.saving.target)
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, name="penfold-sign", daemon=True).start()

    def _on_failed(self, error: SigningError) -> None:
        """Say so, with the dialogue still open: another certificate, or another file for the copy, may do."""
        self._dialog.set_busy(False)
        self._certificate.forget_if_closed()
        cause = error.__cause__
        body = save_cause(cause) if isinstance(cause, SaveError) else ""
        self._window.show_message(_("Could not sign the document"), body)

    def _on_signed(self, copy: Path) -> None:
        """Go on with the signed copy, and say so."""
        self._dialog.force_close()
        if self._window.document_opening.go_on_with(copy):
            self._window.toast_overlay.add_toast(Adw.Toast(title=_("Document signed")))
