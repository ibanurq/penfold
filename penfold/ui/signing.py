"""Signing the document from the window: the dialogue, the certificate file, the signature and the copy at the end.

The certificate is opened, and the document signed, in the background, as both take a while; the certificate and its
key are in a process apart (penfold/signing/), which ends with the dialogue: neither the file nor its password are
remembered. The document is signed in a copy, with its changes, and the window goes on with it: the file it had stays as
it was. Closing the dialogue before then stops everything, and there is no copy.
"""

import logging
import threading
from collections.abc import Callable
from gettext import gettext as _
from pathlib import Path
from typing import TYPE_CHECKING

from gi.repository import Adw, Gio, GLib, Gtk

from penfold.document.document import OpenDocument
from penfold.errors import CertificateFileError, CertificatePasswordError, PenfoldError, SaveError, SigningError
from penfold.signing.signed_copy import SigningPlan, sign_document
from penfold.signing.signer import Signer, open_certificate_file
from penfold.ui.certificate_failure import certificate_failure
from penfold.ui.dialogs.password_question import certificate_password_question
from penfold.ui.dialogs.sign_dialog import PenfoldSignDialog
from penfold.ui.file_dialogs import certificate_file_dialog, pdf_file_dialog
from penfold.ui.save_failure import save_cause
from penfold.ui.signed_document import signed_path

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

logger = logging.getLogger(__name__)

# What opening a certificate gives: it, ready to sign, or why it could not be opened.
Opened = Signer | PenfoldError


class DocumentSigning:
    """Signing a document from its window, once."""

    def __init__(self, window: "PenfoldWindow", document: OpenDocument) -> None:
        """Prepare to sign a document shown in a window."""
        self._window = window
        self._document = document
        self._dialog = PenfoldSignDialog(may_limit=not document.signed)
        # The certificate chosen, opened.
        self._signer: Signer | None = None
        # How many times a certificate was asked to be opened: only the last counts.
        self._attempts = 0
        self._is_stopped = False

    def open_dialog(self) -> None:
        """Ask with what certificate to sign it, and what may be changed afterwards."""
        dialog = self._dialog
        dialog.connect("file-requested", lambda _dialog: self._choose_certificate())
        dialog.connect("sign-requested", lambda _dialog: self._choose_target())
        dialog.connect("closed", lambda _dialog: self.stop())
        dialog.present(self._window)

    def stop(self) -> None:
        """Stop, if it is not done: the dialogue was closed, also with the window, or the document is being closed."""
        self._is_stopped = True
        if self._signer is not None:
            self._signer.close()

    # The certificate.

    def _choose_certificate(self) -> None:
        certificate_file_dialog().open(self._window, None, self._on_certificate_chosen)

    def _on_certificate_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        path = _chosen_path(lambda: dialog.open_finish(result))
        if path is None or self._is_stopped:
            return
        self._dialog.set_busy(True)

        def opened(outcome: Opened) -> None:
            self._dialog.set_busy(False)
            if isinstance(outcome, CertificatePasswordError):
                self._ask_password(path)
            else:
                self._take(outcome)

        # Without a password first: it is only asked for if the file has one.
        self._open(path, "", opened)

    def _ask_password(self, path: Path) -> None:
        """Ask for the password of a certificate file until it opens, or until Cancel."""

        def try_password(password: str, answer: Callable[[bool], None]) -> None:
            def opened(outcome: Opened) -> None:
                is_wrong = isinstance(outcome, CertificatePasswordError)
                answer(not is_wrong)
                if not is_wrong:
                    self._take(outcome)

            self._open(path, password, opened)

        certificate_password_question(path.name, try_password, self._forget_attempt).present(self._window)

    def _forget_attempt(self) -> None:
        """The password was cancelled: the certificate being opened, if it is, is no longer wanted."""
        self._attempts += 1

    def _open(self, path: Path, password: str, then: Callable[[Opened], None]) -> None:
        """Open a certificate file in the background; then gets it, or why it could not be opened."""
        self._attempts += 1
        attempt = self._attempts

        def work() -> None:
            try:
                outcome: Opened = open_certificate_file(path, password)
            except (CertificateFileError, SigningError) as error:
                outcome = error
            except Exception as error:  # noqa: BLE001 (whatever goes wrong, the window must know: it waits for it)
                # Only its type: what it says might have something of the file or its password.
                logger.error("Could not open a certificate file, for a reason not foreseen: %s", type(error).__name__)
                outcome = CertificateFileError()
            GLib.idle_add(finish, outcome)

        def finish(outcome: Opened) -> bool:
            if not self._is_stopped and attempt == self._attempts:
                then(outcome)
            elif isinstance(outcome, Signer):
                outcome.close()
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, name="penfold-certificate", daemon=True).start()

    def _take(self, outcome: Opened) -> None:
        """Sign with a certificate just opened, instead of any chosen before; or say why it cannot be used."""
        if isinstance(outcome, Signer):
            if self._signer is not None:
                self._signer.close()
            self._signer = outcome
            self._dialog.show_certificate(outcome.certificate)
            return
        logger.warning("Could not use a certificate file (%s)", type(outcome).__name__)
        if isinstance(outcome, CertificateFileError):
            self._window.show_message(*certificate_failure(outcome))
        else:
            self._window.show_message(_("Could not sign the document"))

    # The signature.

    def _choose_target(self) -> None:
        proposed = Gio.File.new_for_path(str(signed_path(self._document)))
        pdf_file_dialog(_("Save As"), proposed).save(self._window, None, self._on_target_chosen)

    def _on_target_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        path = _chosen_path(lambda: dialog.save_finish(result))
        if path is not None and self._signer is not None and not self._is_stopped:
            self._sign(SigningPlan.take(self._document, path, self._dialog.limit), self._signer)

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
                self._on_failed(signer, error)
            else:
                written(True)
                self._on_signed(plan.saving.target)
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, name="penfold-sign", daemon=True).start()

    def _on_failed(self, signer: Signer, error: SigningError) -> None:
        """Say so, with the dialogue still open: another certificate, or another file for the copy, may do."""
        self._dialog.set_busy(False)
        if signer.is_closed:
            self._signer = None
            self._dialog.show_certificate(None)
        cause = error.__cause__
        body = save_cause(cause) if isinstance(cause, SaveError) else ""
        self._window.show_message(_("Could not sign the document"), body)

    def _on_signed(self, copy: Path) -> None:
        """Go on with the signed copy, and say so."""
        self._dialog.force_close()
        if self._window.document_opening.go_on_with(copy):
            self._window.toast_overlay.add_toast(Adw.Toast(title=_("Document signed")))


def _chosen_path(finish: Callable[[], Gio.File | None]) -> Path | None:
    """The file chosen in a file chooser, from what ends asking for it; None if it was cancelled."""
    try:
        file = finish()
    except GLib.Error:
        return None
    path = file.get_path() if file is not None else None
    return None if path is None else Path(path)
