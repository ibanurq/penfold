"""Encrypting with AES, in a process apart (worker.py), what is added to a PDF with passwords or permissions.

The library that does it is the one that signs, and like the certificates it never works in the process that shows the
documents. Here no certificate is open: the process is only asked to encrypt.
"""

from types import TracebackType
from typing import Self

from penfold.signing.process import SigningProcess

# How long encrypting something may take, in seconds: an image added is several megabytes, on a slow computer.
ENCRYPTING_WAIT = 600


class AesProcess:
    """What encrypts with AES (an AesCbc of document/encryption.py), to be used in a "with".

    The process starts with the first thing it is asked, as most of what is saved is not encrypted this way.
    """

    def __init__(self) -> None:
        """Start nothing yet."""
        self._process: SigningProcess | None = None

    def __enter__(self) -> Self:
        """Itself."""
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, traceback: TracebackType | None
    ) -> None:
        """Stop the process, if it started."""
        if self._process is not None:
            self._process.stop()

    def __call__(self, key: bytes, first: bytes, data: bytes) -> bytes:
        """Encrypt some whole blocks, chained (CBC), with a key and the block that goes before the first.

        Raises:
            SigningError: it could not be done.
        """
        if self._process is None:
            self._process = SigningProcess()
        return encrypted_by(self._process, key, first, data)


def encrypted_by(process: SigningProcess, key: bytes, first: bytes, data: bytes) -> bytes:
    """Ask a process apart to encrypt some whole blocks with AES (see AesProcess).

    Raises:
        SigningError: it could not be done.
    """
    parts = {"key": key.hex(), "first": first.hex(), "data": data.hex()}
    return bytes.fromhex(process.ask({"action": "encrypt", **parts}, ENCRYPTING_WAIT)["encrypted"])
