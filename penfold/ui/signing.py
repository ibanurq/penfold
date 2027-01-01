"""Signing the document from the window: the dialogue, the signature, with its timestamp, and the copy at the end.

The certificate is chosen in the dialogue (certificate_choice.py). The document is signed in the background, as it takes
a while, in a copy, with its changes, and the window goes on with it: the file it had stays as it was. Closing the
dialogue before then stops everything, and there is no copy.

If the timestamp cannot be had, the document is not signed without it unless the user says so.
"""

import logging
import threading
from gettext import gettext as _
from pathlib import Path
from typing import TYPE_CHECKING

from gi.repository import Adw, Gio, GLib, Gtk

from penfold.document.document import OpenDocument
from penfold.errors import (
    InvalidTimestampError,
    NoTimestampAnswerError,
    SaveError,
    SigningCancelledError,
    SigningError,
)
from penfold.network.permission import may_connect
from penfold.network.timestamp_request import TimestampRequest
from penfold.signing.signed_copy import SigningPlan, sign_document
from penfold.ui.certificate_choice import CertificateChoice
from penfold.ui.dialogs.sign_dialog import PenfoldSignDialog
from penfold.ui.file_dialogs import chosen_path, pdf_file_dialog
from penfold.ui.save_failure import save_cause
from penfold.ui.signed_document import signed_path
from penfold.ui.timestamp_servers import TimestampServer, TimestampServers

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

logger = logging.getLogger(__name__)

RESPONSE_BACK = "back"
RESPONSE_SIGN = "sign"


class DocumentSigning:
    """Signing a document from its window, once."""

    def __init__(self, window: "PenfoldWindow", document: OpenDocument) -> None:
        """Prepare to sign a document shown in a window."""
        self._window = window
        self._document = document
        self._servers = TimestampServers()
        self._dialog = PenfoldSignDialog(self._servers, may_limit=not document.signed, may_connect=may_connect())
        self._certificate = CertificateChoice(window, self._dialog)
        # What the timestamp is asked with, while the document is signed.
        self._request: TimestampRequest | None = None
        self._is_stopped = False

    def open_dialog(self) -> None:
        """Ask with what certificate to sign it, with what timestamp, and what may be changed afterwards."""
        dialog = self._dialog
        dialog.connect("sign-requested", lambda _dialog: self._choose_target())
        dialog.connect("closed", lambda _dialog: self.stop())
        dialog.present(self._window)
        self._certificate.find()

    def stop(self) -> None:
        """Stop, if it is not done: the dialogue was closed, also with the window, or the document is being closed."""
        self._is_stopped = True
        self._certificate.stop()
        self._dialog.servers.stop()
        if self._request is not None:
            self._request.cancel()

    def _choose_target(self) -> None:
        proposed = Gio.File.new_for_path(str(signed_path(self._document)))
        pdf_file_dialog(_("Save As"), proposed).save(self._window, None, self._on_target_chosen)

    def _on_target_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        path = chosen_path(lambda: dialog.save_finish(result))
        if path is not None and not self._is_stopped:
            self._sign(path, self._dialog.server)

    def _sign(self, target: Path, server: TimestampServer | None) -> None:
        """Sign the document in a worker thread, keeping the window responsive, with the timestamp of a server."""
        signer = self._certificate.signer
        if signer is None:
            return
        plan = SigningPlan.take(self._document, target, self._dialog.limit)
        self._dialog.set_busy(True)
        self._request = request = None if server is None else TimestampRequest(server.url)
        if request is not None:
            self._dialog.show_progress()
        written = self._window.document_saving.background_write()

        def work() -> None:
            try:
                sign_document(plan, signer, None if request is None else request.send)
            except SigningError as error:
                if not self._is_stopped:
                    _log_failure(target, error)
                GLib.idle_add(finish, error)
            else:
                GLib.idle_add(finish, None)

        def finish(error: SigningError | None) -> bool:
            # Once stopped, nobody waits for the copy any more: whoever waits to close the document goes on.
            written(error is None or self._is_stopped)
            if not self._is_stopped:
                self._on_finished(plan, server, error)
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, name="penfold-sign", daemon=True).start()

    def _on_finished(self, plan: SigningPlan, server: TimestampServer | None, error: SigningError | None) -> None:
        """Go on with the copy, or say what went wrong."""
        if error is None:
            if server is not None:
                self._servers.propose(server)
            self._on_signed(plan)
        elif server is not None and isinstance(error, NoTimestampAnswerError | InvalidTimestampError):
            self._on_no_timestamp(plan.saving.target, server, error)
        elif isinstance(error, SigningCancelledError):
            # Whoever cancels the PIN knows it: the dialogue waits as it was.
            self._dialog.set_busy(False)
        else:
            self._on_failed(error)

    def _on_failed(self, error: SigningError) -> None:
        """Say so, with the dialogue still open: another certificate, or another file for the copy, may do."""
        self._dialog.set_busy(False)
        self._certificate.forget_if_closed()
        cause = error.__cause__
        body = save_cause(cause) if isinstance(cause, SaveError) else ""
        self._window.show_message(_("Could not sign the document"), body)

    def _on_no_timestamp(self, target: Path, server: TimestampServer, error: SigningError) -> None:
        """Ask whether to sign without the timestamp, or go back to the dialogue: another server may do."""
        self._dialog.set_busy(False)
        if isinstance(error, NoTimestampAnswerError):
            body = _("The server “{name}” does not respond. The document has not been signed yet.")
        else:
            body = _("The server “{name}” has not given a valid timestamp. The document has not been signed yet.")
        question = Adw.AlertDialog(
            heading=_("Could not get the timestamp"),
            body=body.format(name=server.name),
            close_response=RESPONSE_BACK,
        )
        question.add_response(RESPONSE_BACK, _("_Back"))
        question.add_response(RESPONSE_SIGN, _("_Sign Without Timestamp"))

        def answered(_question: Adw.AlertDialog, response: str) -> None:
            if response == RESPONSE_SIGN and not self._is_stopped:
                self._sign(target, None)

        question.connect("response", answered)
        question.present(self._window)

    def _on_signed(self, plan: SigningPlan) -> None:
        """Go on with the signed copy, and say so."""
        self._dialog.force_close()
        if self._window.document_opening.go_on_with(plan.saving.target, plan.protection):
            self._window.toast_overlay.add_toast(Adw.Toast(title=_("Document signed")))


def _log_failure(target: Path, error: SigningError) -> None:
    """Log why a document was not signed; in a line if nothing is wrong here: a server fails, or the user cancels."""
    if isinstance(error, NoTimestampAnswerError | InvalidTimestampError):
        logger.warning("Could not get the timestamp: %s: %s", type(error).__name__, error)
    elif isinstance(error, SigningCancelledError):
        logger.info("The user cancelled what the key needs: %s", error)
    else:
        logger.error("Could not sign %s", target, exc_info=error)
