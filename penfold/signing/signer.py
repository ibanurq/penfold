"""A certificate ready to sign: opened in a process apart (worker.py), which has its key or asks the system for it.

It comes from a file, or it is one of those the system keeps for the user, which find_certificates() lists. Penfold
gives that process the password, and does not keep it; the file, only that process reads it. Only what the certificate
says of itself comes back. The process lasts until the certificate is closed.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Self

from penfold.document.signatures import Certificate, read_certificate
from penfold.errors import (
    CertificateFileError,
    CertificatePasswordError,
    ExpiredCertificateError,
    FutureCertificateError,
    InvalidTimestampError,
    MissingKeyError,
    NotForSigningError,
    SigningError,
    UnknownKeyError,
)
from penfold.signing.opened import Problem
from penfold.signing.process import SigningProcess
from penfold.signing.timestamp import AskServer, TimestampQuery
from penfold.system.certificate_stores import certificate_stores

logger = logging.getLogger(__name__)

# A certificate file has a few thousand bytes: a larger one, chosen by mistake, is not read.
LARGEST_CERTIFICATE_FILE = 10_000_000
# How long the process may take, in seconds: to open a certificate file or a store (tenths of a second, but the file
# itself says how much work checking its password is), and to sign (a very large PDF, on a slow disk).
OPENING_WAIT = 60
SIGNING_WAIT = 600

PROBLEMS: dict[Problem, type[CertificateFileError]] = {
    Problem.UNREADABLE: CertificateFileError,
    Problem.PASSWORD: CertificatePasswordError,
    Problem.NO_KEY: MissingKeyError,
    Problem.NOT_FOR_SIGNING: NotForSigningError,
    Problem.UNKNOWN_KEY: UnknownKeyError,
}


@dataclass(frozen=True)
class Room:
    """The place a signature has in a PDF: what it signs is the rest of the file.

    Attributes:
        path: the PDF.
        start: where its place starts, with the "<" before the signature.
        end: where it ends, after the ">".
    """

    path: Path
    start: int
    end: int

    def request(self) -> dict[str, object]:
        """How the process that signs is told."""
        return {"path": str(self.path.absolute()), "start": self.start, "end": self.end}


class Signer:
    """A certificate, with its key in a process apart. It has to be closed (or used in a "with")."""

    def __init__(self, process: SigningProcess, certificate: Certificate) -> None:
        """Take the process that has the key, and what the certificate says of itself."""
        self._process = process
        self.certificate = certificate

    def __enter__(self) -> Self:
        """Itself."""
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, traceback: TracebackType | None
    ) -> None:
        """Close it."""
        self.close()

    @property
    def is_closed(self) -> bool:
        """Whether it can no longer sign: it was closed, or its process ended by itself."""
        return self._process.has_ended

    def sign(self, room: Room, ask: AskServer | None = None) -> bytes:
        """The signature of a PDF, to be written in its place; with its timestamp, if there is a server to ask for it.

        Raises:
            NoTimestampAnswerError: the server does not answer.
            InvalidTimestampError: what it gives is not a good timestamp of the signature.
            SigningCancelledError: the user did not give the system what the key needs.
            SigningError: it could not be signed.
        """
        signed = self._process.ask({"action": "sign", **room.request()}, SIGNING_WAIT)
        if ask is None:
            return bytes.fromhex(signed["signature"])
        query = TimestampQuery.of(bytes.fromhex(signed["value"]))
        token = query.token_in(ask(query.encoded()))
        request = {"action": "add-timestamp", "token": token.hex(), **room.request()}
        stamped = self._process.ask(request, SIGNING_WAIT)
        if stamped["good"] is not True:
            message = "the timestamp is not signed as it should"
            raise InvalidTimestampError(message)
        return bytes.fromhex(stamped["signature"])

    def is_signed(self, room: Room) -> bool:
        """Whether a PDF has in its place the signature of this certificate, and it is that of the rest of the file.

        Raises:
            SigningError: it could not be told.
        """
        return self._process.ask({"action": "check", **room.request()}, SIGNING_WAIT)["good"] is True

    def encrypt(self, key: bytes, first: bytes, data: bytes) -> bytes:
        """Encrypt with AES what is added to a PDF with a password (an AesCbc of document/encryption.py).

        Raises:
            SigningError: it could not be done.
        """
        parts = {"key": key.hex(), "first": first.hex(), "data": data.hex()}
        return bytes.fromhex(self._process.ask({"action": "encrypt", **parts}, SIGNING_WAIT)["encrypted"])

    def close(self) -> None:
        """End the process, and the key with it; also while it signs, from another thread, which then fails."""
        self._process.stop()


def open_certificate_file(path: Path, password: str = "") -> Signer:
    """Open a certificate file (".p12" or ".pfx") to sign with it.

    Without a password, one that needs it raises CertificatePasswordError.

    Raises:
        CertificateFileError: it cannot be used to sign; its subclasses say why.
        SigningError: the process that signs failed.
    """
    try:
        if path.stat().st_size > LARGEST_CERTIFICATE_FILE:
            raise CertificateFileError
    except OSError as error:
        raise CertificateFileError from error
    return _opened({"action": "open", "path": str(path.absolute()), "password": password})


@dataclass(frozen=True)
class FoundCertificate:
    """A certificate for signing that the system keeps for the user.

    Attributes:
        certificate: what it says of itself.
        encoded: it, as it is written (DER).
        store: where it is (certificate_stores).
        is_locked: whether its store has a password, which has to be given to sign.
        problem: why it cannot sign, if it cannot.
    """

    certificate: Certificate
    encoded: bytes
    store: str
    is_locked: bool
    problem: CertificateFileError | None


def find_certificates() -> list[FoundCertificate]:
    """The certificates for signing that the system keeps for the user: first those that can sign, and the longest.

    One that is in several stores is given once. A store that cannot be read is left out: it is only logged.
    """
    found: dict[bytes, FoundCertificate] = {}
    for store in certificate_stores():
        try:
            certificates = _certificates_in(store)
        except SigningError as error:
            logger.warning("The certificates of a store could not be read: %s", error)
            continue
        for each in certificates:
            before = found.get(each.encoded)
            if before is None or (before.is_locked and not each.is_locked):
                found[each.encoded] = each
    return sorted(found.values(), key=_how_soon_to_show)


def _how_soon_to_show(found: FoundCertificate) -> tuple[bool, float, str]:
    """What to sort the certificates by: whether they can sign, until when, and their holder."""
    until = found.certificate.valid_until
    return found.problem is not None, float("inf") if until is None else -until.timestamp(), found.certificate.holder


def _certificates_in(store: str) -> list[FoundCertificate]:
    """The certificates for signing of a store, which a process apart opens: if it is damaged, only that one fails.

    Raises:
        SigningError: it cannot be read.
    """
    with SigningProcess() as process:
        answer = process.ask({"action": "find", "store": store}, OPENING_WAIT)
    found = []
    for written, is_known_key in answer["certificates"]:
        encoded = bytes.fromhex(written)
        certificate = read_certificate(encoded)
        if certificate is not None:
            problem = _out_of_time(certificate) if is_known_key else UnknownKeyError()
            found.append(FoundCertificate(certificate, encoded, store, answer["locked"], problem))
    return found


def open_found_certificate(found: FoundCertificate, password: str = "", window: int = 0) -> Signer:
    """Open a certificate of those the system keeps, to sign with it.

    Without a password, one that needs it raises CertificatePasswordError. On Windows it has none: once it signs,
    Windows itself asks for what the key needs, on top of a window (penfold/system/focus.py, window_number).

    Raises:
        CertificateFileError: it cannot be used to sign; its subclasses say why.
        SigningError: the process that signs failed, or the certificate is no longer where it was.
    """
    place = {"store": found.store, "certificate": found.encoded.hex()}
    return _opened({"action": "open-found", **place, "password": password, "window": window})


def _opened(request: dict[str, object]) -> Signer:
    """The certificate that a process apart opens, as a request asks.

    Raises:
        CertificateFileError: it cannot be used to sign; its subclasses say why.
        SigningError: the process failed.
    """
    process = SigningProcess()
    try:
        answer = process.ask(request, OPENING_WAIT)
        if "problem" in answer:
            raise PROBLEMS[Problem(answer["problem"])]
        certificate = read_certificate(bytes.fromhex(answer["certificates"][0]))
        if certificate is None:
            raise CertificateFileError
        problem = _out_of_time(certificate)
        if problem is not None:
            raise problem
    except BaseException:
        process.stop()
        raise
    return Signer(process, certificate)


def _out_of_time(certificate: Certificate) -> CertificateFileError | None:
    """Why a certificate cannot sign now, if its time is over or has not come."""
    now = datetime.now(UTC)
    if certificate.valid_until is not None and certificate.valid_until < now:
        return ExpiredCertificateError(certificate.valid_until)
    if certificate.valid_from is not None and certificate.valid_from > now:
        return FutureCertificateError(certificate.valid_from)
    return None
