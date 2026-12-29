"""Downloading a file, in a thread of its own: how far it went, cancelling, and making sure it arrived whole.

The file is received next to where it goes, under a hidden name, and moved there only once it has arrived whole and is
the one expected: its size, and its fingerprint, the one Git gives each file it keeps (GitHub says it for each file
without downloading it). Cancelled or failed, what was received is deleted. Waiting more than a while without receiving
anything counts as failing.
"""

import hashlib
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from gi.repository import GLib

from penfold.errors import PenfoldError
from penfold.network.connection import CancelledError, Connection, ConnectionFailedError, WrongAnswerError

# How long to wait without receiving anything before giving up, in seconds.
TIMEOUT = 30.0
# How much is read at once, in bytes.
CHUNK = 64 * 1024
# How often the progress is said, at most, in seconds.
PROGRESS_INTERVAL = 0.1
# How the files being received start: hidden, and known as unfinished.
PARTIAL_PREFIX = ".download-"


class DownloadError(PenfoldError):
    """The file could not be downloaded: no connection, an answer other than the file, or not the file expected."""


@dataclass(frozen=True)
class RemoteFile:
    """A file to download: where it is, its size in bytes and its fingerprint (Git's, in hexadecimal)."""

    url: str
    size: int
    fingerprint: str


def git_fingerprint(content: bytes) -> str:
    """The fingerprint Git gives a file with this content (what GitHub says of each file it keeps)."""
    fingerprint = _git_hash(len(content))
    fingerprint.update(content)
    return fingerprint.hexdigest()


def _git_hash(size: int) -> "hashlib._Hash":
    """Git's fingerprint of a file of some size, ready to be given its content: SHA-1 of a header and the content."""
    return hashlib.sha1(f"blob {size}\0".encode())


class Download:
    """Downloads one file in a thread of its own, saying how it goes, and can be cancelled.

    The functions it is given are called in the main thread: progress with the bytes received and the size of the file,
    every now and then; finished, once, with None when the file is in place, or with what went wrong. After cancel,
    neither is called again (and the file may still be in place, if it arrived just then).
    """

    def __init__(
        self,
        remote: RemoteFile,
        destination: Path,
        *,
        progress: Callable[[int, int], None],
        finished: Callable[[DownloadError | None], None],
        timeout: float = TIMEOUT,
    ) -> None:
        """Prepare downloading a file to a path; its folder is made if need be."""
        self._remote = remote
        self._destination = destination
        self._progress = progress
        self._finished = finished
        self._connection = Connection(timeout)
        self._thread = threading.Thread(target=self._work, name="penfold-download", daemon=True)

    def start(self) -> None:
        """Start downloading, in the background."""
        self._thread.start()

    def cancel(self) -> None:
        """Stop downloading at once: nothing more is said, and what was received is deleted."""
        self._connection.cancel()

    def _work(self) -> None:
        # Whatever happens, finished is called (unless cancelled): whoever asked for the file waits for it.
        outcome: DownloadError | None = DownloadError("the download stopped unexpectedly")
        try:
            self._download()
            outcome = None
        except DownloadError as error:
            outcome = error
        except CancelledError:
            outcome = None  # Not said (see _tell).
        finally:
            GLib.idle_add(self._tell, self._finished, outcome)

    def _download(self) -> None:
        """Receive the file under a hidden name next to the destination, check it and put it in place.

        Raises:
            DownloadError: it could not be received or is not the file expected.
            CancelledError: it was cancelled.
        """
        folder = self._destination.parent
        try:
            folder.mkdir(parents=True, exist_ok=True)
            partial = tempfile.NamedTemporaryFile(dir=folder, prefix=PARTIAL_PREFIX, delete=False)  # noqa: SIM115
        except OSError as error:
            raise DownloadError(str(folder)) from error
        path = Path(partial.name)
        try:
            try:
                with partial:
                    self._receive(partial)
            except (ConnectionFailedError, WrongAnswerError, OSError) as error:  # Receiving it, or writing it.
                raise DownloadError(str(error)) from error
            with self._connection.unless_cancelled():
                try:
                    path.replace(self._destination)
                except OSError as error:
                    raise DownloadError(str(self._destination)) from error
        finally:
            path.unlink(missing_ok=True)
            self._connection.close()

    def _receive(self, file: IO[bytes]) -> None:
        """Receive the file into an open file, checking its size and its fingerprint.

        Raises:
            DownloadError: it is not the file expected.
            ConnectionFailedError: there is no connection, or nothing came for too long.
            WrongAnswerError: the server does not answer with a file.
            OSError: it could not be written.
            CancelledError: it was cancelled.
        """
        size = self._remote.size
        fingerprint = _git_hash(size)
        received, said = 0, 0.0
        response = self._connection.ask(self._remote.url)
        while True:
            chunk = self._connection.read(response, CHUNK)
            if not chunk:
                break
            received += len(chunk)
            if received > size:
                raise DownloadError(f"{self._remote.url} is larger than {size} bytes")
            fingerprint.update(chunk)
            file.write(chunk)
            now = time.monotonic()
            if now - said >= PROGRESS_INTERVAL or received == size:
                said = now
                GLib.idle_add(self._tell, self._progress, received, size)
        if received != size:
            raise DownloadError(f"{self._remote.url} ended at {received} of {size} bytes")
        if fingerprint.hexdigest() != self._remote.fingerprint:
            raise DownloadError(f"{self._remote.url} is not the file expected")

    def _tell[*Arguments](self, function: Callable[[*Arguments], None], *arguments: *Arguments) -> bool:
        """Call a function in the main loop, once, unless cancelled."""
        if not self._connection.is_cancelled:
            function(*arguments)
        return GLib.SOURCE_REMOVE
