"""A certificate ready to sign: its file opened in a process apart (worker.py), which keeps the key.

Penfold gives that process the certificate file and its password, and does not keep them: only what the certificate
says of itself comes back. The process lasts until the certificate is closed.
"""

import json
import subprocess
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from penfold.document.signatures import Certificate, read_certificate
from penfold.errors import (
    CertificateFileError,
    CertificatePasswordError,
    ExpiredCertificateError,
    FutureCertificateError,
    MissingKeyError,
    NotForSigningError,
    SigningError,
    UnknownKeyError,
)
from penfold.signing.pkcs12 import Problem
from penfold.system.own_processes import start_own_module

WORKER = "penfold.signing.worker"
# A certificate file has a few thousand bytes: a larger one, chosen by mistake, is not read.
LARGEST_CERTIFICATE_FILE = 10_000_000
# How long the process may take, in seconds: to open a certificate file (tenths of a second, but the file itself says
# how much work checking its password is), and to sign (a very large PDF, on a slow disk).
OPENING_WAIT = 60
SIGNING_WAIT = 600
# How long it may take to end once it is stopped.
ENDING_WAIT = 10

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

    def __init__(self, worker: "_Worker", certificate: Certificate) -> None:
        """Take the process that has the key, and what the certificate says of itself."""
        self._worker = worker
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
        return self._worker.has_ended

    def sign(self, room: Room) -> bytes:
        """The signature of a PDF, to be written in its place.

        Raises:
            SigningError: it could not be signed.
        """
        return bytes.fromhex(self._worker.ask({"action": "sign", **room.request()}, SIGNING_WAIT)["signature"])

    def is_signed(self, room: Room) -> bool:
        """Whether a PDF has in its place the signature of this certificate, and it is that of the rest of the file.

        Raises:
            SigningError: it could not be told.
        """
        return self._worker.ask({"action": "check", **room.request()}, SIGNING_WAIT)["good"] is True

    def close(self) -> None:
        """End the process, and the key with it; also while it signs, from another thread, which then fails."""
        self._worker.stop()


class _Worker:
    """The process apart, from here: what it is asked, one thing at a time, and its end."""

    def __init__(self) -> None:
        """Start it.

        Raises:
            SigningError: it could not be started.
        """
        try:
            self._process = start_own_module(WORKER)
        except OSError as error:
            raise SigningError("The process that signs could not be started") from error
        self._in_use = threading.Lock()
        # Whether it ended: it was stopped, took too long or failed.
        self.has_ended = False

    def ask(self, request: dict[str, object], wait: float) -> dict[str, Any]:
        """The answer to a request; the process is stopped if it takes longer than these seconds.

        Raises:
            SigningError: it failed, or it was stopped.
        """
        with self._in_use:
            if self.has_ended:
                raise SigningError("The certificate is closed")
            too_long = threading.Timer(wait, self._process.kill)
            too_long.start()
            try:
                line = self._exchange(json.dumps(request).encode() + b"\n")
            finally:
                too_long.cancel()
            if not line:
                raise SigningError(self._end())
        answer: dict[str, Any] = json.loads(line)
        if "error" in answer:
            raise SigningError(answer["error"])
        return answer

    def stop(self) -> None:
        """End the process, whatever it is doing."""
        self._process.kill()
        with self._in_use:
            if not self.has_ended:
                self._end()

    def _exchange(self, request: bytes) -> bytes:
        """Write a line to the process and read its answer; nothing if it has ended."""
        requests, answers = self._process.stdin, self._process.stdout
        if requests is None or answers is None:
            return b""
        try:
            requests.write(request)
            requests.flush()
            return answers.readline()
        except OSError:
            return b""

    def _end(self) -> str:
        """Make sure the process ends; how it did, with what it said of its faults."""
        self.has_ended = True
        self._process.kill()
        try:
            _answers, said = self._process.communicate(timeout=ENDING_WAIT)
        except (OSError, subprocess.TimeoutExpired):
            said = b""
        return f"The process that signs ended ({self._process.returncode}) {said.decode(errors='replace').strip()}"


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
        data = path.read_bytes()
    except OSError as error:
        raise CertificateFileError from error
    worker = _Worker()
    try:
        return Signer(worker, _open(worker, data, password))
    except BaseException:
        worker.stop()
        raise


def _open(worker: _Worker, data: bytes, password: str) -> Certificate:
    """Have the process open a certificate file; what the certificate that signs says of itself.

    Raises:
        CertificateFileError: it cannot be used to sign; its subclasses say why.
        SigningError: the process failed.
    """
    answer = worker.ask({"action": "open", "file": data.hex(), "password": password}, OPENING_WAIT)
    if "problem" in answer:
        raise PROBLEMS[Problem(answer["problem"])]
    certificate = read_certificate(bytes.fromhex(answer["certificates"][0]))
    if certificate is None:
        raise CertificateFileError
    now = datetime.now(UTC)
    if certificate.valid_until is not None and certificate.valid_until < now:
        raise ExpiredCertificateError(certificate.valid_until)
    if certificate.valid_from is not None and certificate.valid_from > now:
        raise FutureCertificateError(certificate.valid_from)
    return certificate
