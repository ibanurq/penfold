"""Asking something of a web server, in whatever thread, and cancelling it from another.

Whoever asks waits for the answer, which cancelling ends at once. Waiting more than a while without receiving anything
counts as failing. An answer may say that what is asked is elsewhere: it is asked again there, unless that goes from a
protected address (https) to one that is not.
"""

import contextlib
import http.client
import socket
import ssl
import threading
from collections.abc import Iterator, Mapping
from urllib.parse import urljoin, urlsplit

from penfold import config
from penfold.errors import PenfoldError
from penfold.system.connections import SHUTTING_WAKES

# The answers that say it is elsewhere, and how many times it may be sent elsewhere.
REDIRECTS = frozenset({301, 302, 303, 307, 308})
MAX_REDIRECTS = 5


class ConnectionFailedError(PenfoldError):
    """The server cannot be reached, or stops answering: there is no connection, or it is not there."""


class WrongAnswerError(PenfoldError):
    """The server answers, but not with what is asked."""


class CancelledError(Exception):
    """What was asked was cancelled while it was going on."""


class Connection:
    """What is asked of a web server, once, and its answer."""

    def __init__(self, timeout: float) -> None:
        """Prepare it, to wait at most these seconds without receiving anything."""
        self._timeout = timeout
        self._cancelled = threading.Event()
        # Guards the connection, which cancel closes from another thread, and what is done unless cancelled.
        self._lock = threading.Lock()
        self._connection: http.client.HTTPConnection | None = None
        # Its socket, kept apart: the connection lets go of it when the answer is the last one it brings. It is only for
        # cancel: it is closed with the connection and its answer.
        self._socket: socket.socket | None = None
        self._response: http.client.HTTPResponse | None = None

    @property
    def is_cancelled(self) -> bool:
        """Whether it was cancelled."""
        return self._cancelled.is_set()

    def cancel(self) -> None:
        """Stop it at once, from any thread: whoever waits gets CancelledError."""
        with self._lock:
            self._cancelled.set()
            if self._socket is not None:
                # Shut below the TLS layer, so that the thread waiting to receive wakes up now, and not when the time to
                # wait runs out. That thread then closes it.
                with contextlib.suppress(OSError):
                    socket.socket.shutdown(self._socket, socket.SHUT_RDWR)
                if not SHUTTING_WAKES:
                    # Its answer holds it too, and close() leaves it open while it does: it is let go of (detach) and
                    # closed by its number. Only where there is no other way: TLS goes on with that number, which may be
                    # that of something else opened just then.
                    with contextlib.suppress(OSError):
                        socket.close(socket.socket.detach(self._socket))
                self._socket = None

    @contextlib.contextmanager
    def unless_cancelled(self) -> Iterator[None]:
        """Do something that cancelling has to come before, or wait for.

        Raises:
            CancelledError: it was cancelled.
        """
        with self._lock:
            if self._cancelled.is_set():
                raise CancelledError
            yield

    def ask(
        self, url: str, content: bytes | None = None, headers: Mapping[str, str] | None = None
    ) -> http.client.HTTPResponse:
        """Ask for what is in an address, or send some content there, and return the answer, once it starts to come.

        Raises:
            ConnectionFailedError: the server cannot be reached.
            WrongAnswerError: it does not answer with what is asked.
            CancelledError: it was cancelled.
        """
        asked = url
        for _ in range(MAX_REDIRECTS + 1):
            response = self._ask_once(url, content, headers or {})
            if response.status == http.client.OK:
                return response
            elsewhere = response.getheader("Location")
            if response.status not in REDIRECTS or not elsewhere:
                raise WrongAnswerError(f"{url}: {response.status} {response.reason}")
            before, url = url, _elsewhere(url, elsewhere)
            if _is_protected(before) and not _is_protected(url):
                raise WrongAnswerError(f"{before} is sent to an address that is not protected")
            self.close()
        raise WrongAnswerError(f"{asked} is sent elsewhere too many times")

    def read(self, response: http.client.HTTPResponse, most: int) -> bytes:
        """What comes next in an answer, at most so many bytes; nothing once it is all received.

        Raises:
            ConnectionFailedError: the connection failed, or nothing came for too long.
            CancelledError: it was cancelled.
        """
        try:
            received = response.read(most)
        except (OSError, ValueError, http.client.HTTPException) as error:
            raise self._failure(error) from error
        if self._cancelled.is_set():
            raise CancelledError
        return received

    def close(self) -> None:
        """Close the connection, if there is one, and its answer."""
        with self._lock:
            for opened in (self._response, self._connection):
                if opened is not None:
                    opened.close()
            self._response, self._connection, self._socket = None, None, None

    def _ask_once(self, url: str, content: bytes | None, headers: Mapping[str, str]) -> http.client.HTTPResponse:
        """Ask it of an address, whatever it answers.

        Raises:
            ConnectionFailedError: the server cannot be reached, or that is not an address.
            CancelledError: it was cancelled.
        """
        try:
            parts = urlsplit(url)
            connection = self._connect(parts.scheme, parts.hostname or "", parts.port)
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            method = "GET" if content is None else "POST"
            connection.request(method, path, content, {"User-Agent": f"Penfold/{config.VERSION}", **headers})
            self._hold(connection.sock)
            response = connection.getresponse()
        except (OSError, ValueError, http.client.HTTPException) as error:
            raise self._failure(error) from error
        with self._lock:
            self._response = response
        return response

    def _connect(self, scheme: str, host: str, port: int | None) -> http.client.HTTPConnection:
        """Prepare a connection to a server and return it (it connects when asked for something).

        Raises:
            ValueError: that is not a web address.
            CancelledError: it was cancelled.
        """
        # Without a server in the address, Windows would connect to this same computer.
        if scheme not in {"http", "https"} or not host:
            message = "not a web address"
            raise ValueError(message)
        connection: http.client.HTTPConnection
        if scheme == "https":
            context = ssl.create_default_context()
            connection = http.client.HTTPSConnection(host, port, timeout=self._timeout, context=context)
        else:
            connection = http.client.HTTPConnection(host, port, timeout=self._timeout)
        with self.unless_cancelled():
            self._connection = connection
        return connection

    def _hold(self, connected: socket.socket) -> None:
        """Keep the socket of the connection just made, for cancel to shut it.

        Raises:
            CancelledError: it was cancelled while connecting.
        """
        with self.unless_cancelled():
            self._socket = connected

    def _failure(self, error: Exception) -> Exception:
        """What a failed connection means: cancelled, if it was closed to cancel; else, that it failed."""
        if self._cancelled.is_set():
            return CancelledError()
        return ConnectionFailedError(str(error) or type(error).__name__)


def _elsewhere(url: str, location: str) -> str:
    """The address that a server says that what is asked of another is in, which may be only a part of one.

    Raises:
        WrongAnswerError: it is not an address.
    """
    try:
        return urljoin(url, location)
    except ValueError as error:
        raise WrongAnswerError(f"{url} is sent to what is not an address") from error


def _is_protected(url: str) -> bool:
    """Whether an address is protected (https), as connecting to it reads it: also in capital letters."""
    return urlsplit(url).scheme == "https"
