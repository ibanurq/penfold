"""The certificate to sign a document with, chosen in the "Sign Digitally" dialogue: found, opened and closed.

It is one of those the system keeps for the user, found when the dialogue opens, or one of a file. Finding them and
opening the one chosen are done in the background, as both take a while. The certificate and its key are in a process
apart (penfold/signing/), which ends with the dialogue: neither a file nor a password are remembered.
"""

import logging
import threading
from collections.abc import Callable
from gettext import gettext as _
from pathlib import Path
from typing import TYPE_CHECKING

from gi.repository import Gio, GLib, Gtk

from penfold.errors import CertificateFileError, CertificatePasswordError, PenfoldError, SigningError
from penfold.signing.signer import (
    FoundCertificate,
    Signer,
    find_certificates,
    open_certificate_file,
    open_found_certificate,
)
from penfold.system.focus import enable, window_number
from penfold.ui.certificate_failure import certificate_failure
from penfold.ui.dialogs.password_question import certificate_password_question
from penfold.ui.dialogs.sign_dialog import PenfoldSignDialog
from penfold.ui.file_dialogs import certificate_file_dialog, chosen_path

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

logger = logging.getLogger(__name__)

# What opens a certificate with a password, and what that gives: it, ready to sign, or why it could not be opened.
Open = Callable[[str], Signer]
Opened = Signer | PenfoldError


class CertificateChoice:
    """Choosing a certificate in the dialogue that signs a document."""

    def __init__(self, window: "PenfoldWindow", dialog: PenfoldSignDialog) -> None:
        """Prepare to choose it in a dialogue of a window."""
        self._window = window
        self._dialog = dialog
        # The one chosen, opened.
        self.signer: Signer | None = None
        # How many times a certificate was asked to be opened: only the last counts.
        self._attempts = 0
        self._is_stopped = False
        dialog.certificates.connect("certificate-chosen", lambda _page, found: self._choose_found(found))
        dialog.certificates.connect("file-requested", lambda _page: self._choose_file())

    def find(self) -> None:
        """Find the certificates that the system keeps, in the background, and show them."""

        def work() -> None:
            found: list[FoundCertificate] = []
            try:
                found = find_certificates()
            except Exception as error:  # noqa: BLE001 (whatever goes wrong, there is still that of a file)
                logger.error("Could not find the certificates of the system: %s", type(error).__name__)
            GLib.idle_add(finish, found)

        def finish(found: list[FoundCertificate]) -> bool:
            if not self._is_stopped:
                self._dialog.certificates.show_found(found)
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, name="penfold-certificates", daemon=True).start()

    def stop(self) -> None:
        """Close the certificate chosen; none that is being opened is wanted any more."""
        self._is_stopped = True
        if self.signer is not None:
            self.signer.close()
            enable(self._window)

    def forget_if_closed(self) -> None:
        """Have no certificate chosen, if the process with the one that was has ended by itself."""
        if self.signer is not None and self.signer.is_closed:
            self.signer = None
            self._dialog.show_certificate(None)
            enable(self._window)

    def _choose_found(self, found: FoundCertificate) -> None:
        window = window_number(self._window)

        def open_it(password: str) -> Signer:
            return open_found_certificate(found, password, window)

        if found.is_locked:
            self._ask_password(open_it, None)
        else:
            self._open_or_ask(open_it, None)

    def _choose_file(self) -> None:
        certificate_file_dialog().open(self._window, None, self._on_file_chosen)

    def _on_file_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        path = chosen_path(lambda: dialog.open_finish(result))
        if path is not None and not self._is_stopped:
            self._open_or_ask(lambda password: open_certificate_file(path, password), path)

    def _open_or_ask(self, open_it: Open, path: Path | None) -> None:
        """Open a certificate, of a file if it has a path; its password is only asked for if it has one."""
        self._dialog.set_busy(True)

        def opened(outcome: Opened) -> None:
            self._dialog.set_busy(False)
            if isinstance(outcome, CertificatePasswordError):
                self._ask_password(open_it, path)
            else:
                self._take(outcome)

        self._open(open_it, "", opened)

    def _ask_password(self, open_it: Open, path: Path | None) -> None:
        """Ask for the password of a certificate until it opens, or until Cancel."""

        def try_password(password: str, answer: Callable[[bool], None]) -> None:
            def opened(outcome: Opened) -> None:
                is_wrong = isinstance(outcome, CertificatePasswordError)
                answer(not is_wrong)
                if not is_wrong:
                    self._take(outcome)

            self._open(open_it, password, opened)

        file_name = None if path is None else path.name
        certificate_password_question(file_name, try_password, self._forget_attempt).present(self._window)

    def _forget_attempt(self) -> None:
        """The password was cancelled: the certificate being opened, if it is, is no longer wanted."""
        self._attempts += 1

    def _open(self, open_it: Open, password: str, then: Callable[[Opened], None]) -> None:
        """Open a certificate in the background; then gets it, or why it could not be opened."""
        self._attempts += 1
        attempt = self._attempts

        def work() -> None:
            try:
                outcome: Opened = open_it(password)
            except (CertificateFileError, SigningError) as error:
                outcome = error
            except Exception as error:  # noqa: BLE001 (whatever goes wrong, the window must know: it waits for it)
                # Only its type: what it says might have something of the file or its password.
                logger.error("Could not open a certificate, for a reason not foreseen: %s", type(error).__name__)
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
            if self.signer is not None:
                self.signer.close()
            self.signer = outcome
            self._dialog.show_certificate(outcome.certificate)
        elif isinstance(outcome, CertificateFileError):
            logger.warning("Could not use a certificate (%s)", type(outcome).__name__)
            self._window.show_message(*certificate_failure(outcome))
        else:
            logger.warning("Could not open a certificate: %s", outcome)
            self._window.show_message(_("Could not sign the document"))
