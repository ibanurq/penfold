"""The process apart that has the key of a certificate and signs with it. signer.py starts it and talks to it.

It is asked in lines of JSON, one a request, and answers each with another; bytes go in hexadecimal. The first request
opens a certificate, of a file or of the system; the rest sign with it. Another asks which ones the system has. The
password only comes in by there, never in the arguments or the environment, which other programs can see, and the file
of a certificate is only read here. Nothing of them is written anywhere: neither in a file nor in what it says of its
faults. It ends when there is nothing left to read, also if Penfold ends without warning.

It only uses Python's own modules and Penfold's that need no other: it is run without the packages installed
(penfold/system/own_processes.py).
"""

import contextlib
import ctypes
import faulthandler
import json
import mmap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from penfold.errors import CertificateStoreError, KeyCancelledError
from penfold.signing.cms import CmsSignature, is_good, is_timestamp_good
from penfold.signing.gnutls import Datum, Gnutls, GnutlsError
from penfold.signing.opened import OpenedCertificate, Problem, Unusable
from penfold.signing.pkcs12 import open_certificate
from penfold.signing.stored import certificates_in, open_stored
from penfold.system.own_processes import keep_memory_private

# What the process reads the requests from, and writes the answers to.
STANDARD_INPUT = 0
STANDARD_OUTPUT = 1
# The most bytes GnuTLS can be given at once: it counts them in 32 bits.
MOST_COVERED = (1 << 32) - 1
# A signature starts with its type and its length: from this one on, the byte says how many the length takes.
LONG_LENGTH = 0x80

type Message = dict[str, Any]


class FileError(Exception):
    """The file to sign is not as the request says."""


class Worker:
    """What answers the requests: the certificate opened, and the last signature made with it."""

    def __init__(self, gnutls: Gnutls) -> None:
        """Start without a certificate."""
        self._gnutls = gnutls
        self._certificate: OpenedCertificate | None = None
        self._signature: CmsSignature | None = None

    def answer(self, request: Message) -> Message:
        """Do what a request asks; what cannot be done is answered too ("problem", "cancelled" or "error")."""
        actions = {
            "find": self._find,
            "open": self._open,
            "open-found": self._open_found,
            "sign": self._sign,
            "add-timestamp": self._add_timestamp,
            "check-timestamp": self._check_timestamp,
            "check": self._check,
            "encrypt": self._encrypt,
        }
        try:
            return actions[request["action"]](request)
        except Unusable as unusable:
            return {"problem": unusable.problem}
        except KeyCancelledError as cancelled:
            return {"cancelled": str(cancelled)}
        except (GnutlsError, CertificateStoreError, OSError, FileError) as error:
            return {"error": f"{type(error).__name__}: {error}"}

    def _find(self, request: Message) -> Message:
        """The "certificates" for signing of a "store", each with whether its key can sign; and if it is "locked"."""
        found, is_locked = certificates_in(self._gnutls, request["store"])
        return {"certificates": [(encoded.hex(), is_known_key) for encoded, is_known_key in found], "locked": is_locked}

    def _open(self, request: Message) -> Message:
        """Open the certificate file in "path", with its "password"; its certificates, the one that signs first."""
        try:
            data = Path(request["path"]).read_bytes()
        except OSError as error:
            raise Unusable(Problem.UNREADABLE) from error
        self._certificate = open_certificate(self._gnutls, data, request["password"])
        return self._chain()

    def _open_found(self, request: Message) -> Message:
        """Open a "certificate" of a "store", with its "password", if it has one; the same as with a file.

        If the system asks the user for something, it does it on top of a "window".
        """
        encoded = bytes.fromhex(request["certificate"])
        password, window = request["password"], request["window"]
        self._certificate = open_stored(self._gnutls, request["store"], encoded, password, window)
        return self._chain()

    def _chain(self) -> Message:
        """The certificate opened and those of its authorities, in order."""
        return {"certificates": [self._gnutls.encoded(each).hex() for each in self._opened().chain]}

    def _sign(self, request: Message) -> Message:
        """Sign the file in "path", all but the bytes from "start" to "end", where the signature goes.

        It is the "signature", and "value" what a timestamp is asked for.
        """
        with _covered(request) as covered:
            self._signature = CmsSignature(self._gnutls, self._opened(), covered)
        return {"signature": self._signature.encoded.hex(), "value": self._signature.value.hex()}

    def _add_timestamp(self, request: Message) -> Message:
        """The same signature again, of the same file, with its timestamp ("token"); the key is not used.

        The timestamp is checked first (see _check_timestamp): without a signature, it is not "good".
        """
        if self._signature is None:
            raise FileError("nothing was signed")
        checked = self._check_timestamp(request)
        if not checked["good"]:
            return checked
        with _covered(request) as covered:
            stamped = self._signature.with_timestamp(covered, bytes.fromhex(request["token"]))
        return {**checked, "signature": stamped.hex()}

    def _check_timestamp(self, request: Message) -> Message:
        """Whether a timestamp ("token") is "good": signed, and with a certificate for that. No other has to be open."""
        return {"good": is_timestamp_good(self._gnutls, bytes.fromhex(request["token"]))}

    def _check(self, request: Message) -> Message:
        """Whether the signature in the file, where it goes, is that of the certificate over the rest of the file."""
        signature = _written_signature(request)
        with _covered(request) as covered:
            return {"good": is_good(self._gnutls, signature, self._opened().chain[0], covered)}

    def _encrypt(self, request: Message) -> Message:
        """The "data" encrypted with AES, with its "key" and the block that goes "first" (document/encryption.py).

        It is for what signing adds to an encrypted PDF: no certificate has to be open.
        """
        key, first, data = (bytes.fromhex(request[part]) for part in ("key", "first", "data"))
        return {"encrypted": self._gnutls.encrypted(key, first, data).hex()}

    def _opened(self) -> OpenedCertificate:
        if self._certificate is None:
            raise FileError("no certificate was opened")
        return self._certificate


@contextlib.contextmanager
def _covered(request: Message) -> Iterator[Datum]:
    """What a signature covers: a file, all but the bytes where the signature goes.

    GnuTLS has to be given it together. The file is seen as if it were in memory, and what is behind the signature,
    moved over its place: only what is moved takes memory, and the file does not change.

    Raises:
        OSError: it cannot be read.
        FileError: the signature does not go there, or the file is too large.
    """
    start, end = request["start"], request["end"]
    with Path(request["path"]).open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_COPY) as seen:
        if not 0 < start < end < len(seen):
            raise FileError("the signature does not go there")
        size = len(seen) - (end - start)
        if size > MOST_COVERED:
            raise FileError("the file is too large")
        seen.move(start, end, len(seen) - end)
        # Where the file is seen. The file cannot be closed while this lasts.
        place = (ctypes.c_char * len(seen)).from_buffer(seen)
        try:
            yield Datum(ctypes.addressof(place), size)
        finally:
            del place


def _written_signature(request: Message) -> bytes:
    """The signature in a file, in hexadecimal between "<" and ">", without the zeros that fill its room.

    Raises:
        OSError: it cannot be read.
        FileError: there is no signature there.
    """
    with Path(request["path"]).open("rb") as file:
        file.seek(request["start"])
        written = file.read(request["end"] - request["start"])
    try:
        signature = bytes.fromhex(written.removeprefix(b"<").removesuffix(b">").decode("ascii"))
    except ValueError as error:
        raise FileError("there is no signature there") from error
    first, length = 2, signature[1] if len(signature) > 1 else 0
    if length < LONG_LENGTH:
        return signature[: first + length]
    behind = first + (length & ~LONG_LENGTH)
    return signature[: behind + int.from_bytes(signature[first:behind])]


def main() -> int:
    """Answer the requests until there are none left; the exit status."""
    # If the library breaks the process, where it was: only the lines of code, nothing of what they had.
    faulthandler.enable()
    keep_memory_private()
    worker = Worker(Gnutls())
    with open(STANDARD_INPUT, "rb") as requests, open(STANDARD_OUTPUT, "wb") as answers:
        for request in requests:
            answers.write(json.dumps(worker.answer(json.loads(request))).encode() + b"\n")
            answers.flush()
    return 0
