"""Downloading a file, in a thread of its own: how far it went, cancelling, and making sure it arrived whole.

The file is received next to where it goes, under a hidden name, and moved there only once it has arrived whole and is
the one expected: its size, and its fingerprint, the one Git gives each file it keeps (GitHub says it for each file
without downloading it). Cancelled or failed, what was received is deleted. Waiting more than a while without receiving
anything counts as failing.
"""

import contextlib
import hashlib
import http.client
import socket
import ssl
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO
from urllib.parse import urljoin, urlsplit

from gi.repository import GLib

from penfold import config
from penfold.errors import PenfoldError

# How long to wait without receiving anything before giving up, in seconds.
TIMEOUT = 30.0
# How much is read at once, in bytes.
CHUNK = 64 * 1024
# How often the progress is said, at most, in seconds.
PROGRESS_INTERVAL = 0.1
# The answers that say the file is elsewhere, and how many times it may be sent elsewhere.
REDIRECTS = frozenset({301, 302, 303, 307, 308})
MAX_REDIRECTS = 5
# How the files being received start: hidden, and known as unfinished.
PARTIAL_PREFIX = ".download-"


class DownloadError(PenfoldError):
    """The file could not be downloaded: no connection, an answer other than the file, or not the file expected."""


class _CancelledError(Exception):
    """The download was cancelled while it was going on."""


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
        self._timeout = timeout
        self._cancelled = threading.Event()
        # Guards the connection, which cancel closes from the main thread, and the moment the file is put in place.
        self._lock = threading.Lock()
        self._connection: http.client.HTTPConnection | None = None
        # Its socket, kept apart: the connection lets go of it when the answer is the last one it brings.
        self._socket: socket.socket | None = None
        self._response: http.client.HTTPResponse | None = None
        self._thread = threading.Thread(target=self._work, name="penfold-download", daemon=True)

    def start(self) -> None:
        """Start downloading, in the background."""
        self._thread.start()

    def cancel(self) -> None:
        """Stop downloading at once: nothing more is said, and what was received is deleted."""
        with self._lock:
            self._cancelled.set()
            if self._socket is not None:
                # Shut and closed below the TLS layer, so that the thread waiting to receive wakes up now, and not
                # when the time to wait runs out: on Linux, shutting it wakes it; on Windows, only closing it does.
                # Its answer holds it too, and close() leaves it open while it does: it is let go of (detach) and
                # closed by its number.
                with contextlib.suppress(OSError):
                    socket.socket.shutdown(self._socket, socket.SHUT_RDWR)
                with contextlib.suppress(OSError):
                    socket.close(socket.socket.detach(self._socket))
                self._socket = None

    def _work(self) -> None:
        # Whatever happens, finished is called (unless cancelled): whoever asked for the file waits for it.
        outcome: DownloadError | None = DownloadError("the download stopped unexpectedly")
        try:
            self._download()
            outcome = None
        except DownloadError as error:
            outcome = error
        except _CancelledError:
            outcome = None  # Not said (see _tell).
        finally:
            GLib.idle_add(self._tell, self._finished, outcome)

    def _download(self) -> None:
        """Receive the file under a hidden name next to the destination, check it and put it in place.

        Raises:
            DownloadError: it could not be received or is not the file expected.
            _CancelledError: it was cancelled.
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
            except OSError as error:  # Writing it.
                raise DownloadError(str(error)) from error
            with self._lock:
                if self._cancelled.is_set():
                    raise _CancelledError
                try:
                    path.replace(self._destination)
                except OSError as error:
                    raise DownloadError(str(self._destination)) from error
        finally:
            path.unlink(missing_ok=True)
            self._close()

    def _receive(self, file: IO[bytes]) -> None:
        """Receive the file into an open file, checking its size and its fingerprint.

        Raises:
            DownloadError: it could not be received or is not the file expected.
            OSError: it could not be written.
            _CancelledError: it was cancelled.
        """
        size = self._remote.size
        fingerprint = _git_hash(size)
        received, said = 0, 0.0
        response = self._answer()
        while True:
            chunk = self._read(response)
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

    def _answer(self) -> http.client.HTTPResponse:
        """Ask for the file, following where it is sent, and return the answer that brings it.

        Raises:
            DownloadError: there is no connection, or the answer is not the file.
            _CancelledError: it was cancelled.
        """
        url = self._remote.url
        for _ in range(MAX_REDIRECTS + 1):
            parts = urlsplit(url)
            connection = self._connect(parts.scheme, parts.hostname or "", parts.port)
            path = parts.path + (f"?{parts.query}" if parts.query else "")
            try:
                connection.request("GET", path, headers={"User-Agent": f"Penfold/{config.VERSION}"})
                self._hold(connection.sock)
                response = connection.getresponse()
            except (OSError, ValueError, http.client.HTTPException) as error:
                raise self._failure(error) from error
            with self._lock:
                self._response = response
            if response.status == http.client.OK:
                return response
            if response.status not in REDIRECTS or not response.getheader("Location"):
                raise DownloadError(f"{url}: {response.status} {response.reason}")
            url = urljoin(url, response.getheader("Location"))
            self._close()
        raise DownloadError(f"{self._remote.url} is sent elsewhere too many times")

    def _connect(self, scheme: str, host: str, port: int | None) -> http.client.HTTPConnection:
        """Prepare a connection to a server and return it (it connects when asked for something).

        Raises:
            DownloadError: not a web address.
            _CancelledError: it was cancelled.
        """
        connection: http.client.HTTPConnection
        if scheme == "https":
            connection = http.client.HTTPSConnection(
                host, port, timeout=self._timeout, context=ssl.create_default_context()
            )
        elif scheme == "http":
            connection = http.client.HTTPConnection(host, port, timeout=self._timeout)
        else:
            raise DownloadError(f"{self._remote.url} is not a web address")
        with self._lock:
            if self._cancelled.is_set():
                raise _CancelledError
            self._connection = connection
        return connection

    def _hold(self, connected: socket.socket) -> None:
        """Keep the socket of the connection just made, for cancel to shut and close it.

        Raises:
            _CancelledError: it was cancelled while connecting.
        """
        with self._lock:
            if self._cancelled.is_set():
                raise _CancelledError
            self._socket = connected

    def _read(self, response: http.client.HTTPResponse) -> bytes:
        """The next chunk of the file; nothing once it is all received.

        Raises:
            DownloadError: the connection failed, or nothing came for too long.
            _CancelledError: it was cancelled.
        """
        try:
            chunk = response.read(CHUNK)
        except (OSError, ValueError, http.client.HTTPException) as error:
            raise self._failure(error) from error
        if self._cancelled.is_set():
            raise _CancelledError
        return chunk

    def _failure(self, error: Exception) -> Exception:
        """What a failed connection means: cancelled, if it was closed to cancel; else, a download that failed."""
        if self._cancelled.is_set():
            return _CancelledError()
        return DownloadError(str(error) or type(error).__name__)

    def _close(self) -> None:
        """Close the connection, if there is one, and its answer."""
        with self._lock:
            for opened in (self._response, self._connection):
                if opened is not None:
                    opened.close()
            self._response, self._connection, self._socket = None, None, None

    def _tell[*Arguments](self, function: Callable[[*Arguments], None], *arguments: *Arguments) -> bool:
        """Call a function in the main loop, once, unless cancelled."""
        if not self._cancelled.is_set():
            function(*arguments)
        return GLib.SOURCE_REMOVE
