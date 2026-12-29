"""Asking a server for a timestamp (RFC 3161, 3.4): what is sent to it, and what it answers.

What is sent is only a fingerprint: the server knows nothing of the document. What is asked and what is answered are
built and read in penfold/signing/timestamp.py.
"""

import threading

from penfold.errors import InvalidTimestampError, NoTimestampAnswerError
from penfold.network.connection import CancelledError, Connection, ConnectionFailedError, WrongAnswerError

# How long the server has to answer, in all, in seconds: it usually takes less than three.
LONGEST_WAIT = 30.0
# A timestamp takes some 6,000 bytes: an answer much larger is something else.
LARGEST_ANSWER = 200_000
HEADERS = {"Content-Type": "application/timestamp-query", "Accept": "application/timestamp-reply"}


class TimestampRequest:
    """What is asked of a server, once."""

    def __init__(self, url: str, longest_wait: float = LONGEST_WAIT) -> None:
        """Prepare to ask it of the server in an address."""
        self._url = url
        self._longest_wait = longest_wait
        self._connection = Connection(longest_wait)
        self._answered = threading.Event()
        self._outcome: bytes | Exception = CancelledError()

    def send(self, query: bytes) -> bytes:
        """Send a query, and wait for its answer: in a worker thread.

        Connecting, which cannot be stopped, is done in another thread: cancelling, or the time running out, is not
        kept waiting for it.

        Raises:
            NoTimestampAnswerError: the server does not answer, or it was cancelled.
            InvalidTimestampError: it answers something else.
        """
        threading.Thread(target=self._work, args=(query,), name="penfold-timestamp", daemon=True).start()
        if not self._answered.wait(self._longest_wait):
            self._connection.cancel()
            message = f"{self._url} took more than {self._longest_wait} seconds"
            raise NoTimestampAnswerError(message)
        outcome = self._outcome
        if isinstance(outcome, bytes):
            return outcome
        kind = InvalidTimestampError if isinstance(outcome, WrongAnswerError) else NoTimestampAnswerError
        raise kind(f"{self._url}: {outcome or type(outcome).__name__}") from outcome

    def cancel(self) -> None:
        """Stop waiting for it, from another thread."""
        self._connection.cancel()
        self._answered.set()

    def _work(self, query: bytes) -> None:
        try:
            self._outcome = self._exchange(query)
        except (ConnectionFailedError, WrongAnswerError, CancelledError) as error:
            self._outcome = error
        finally:
            self._connection.close()
            self._answered.set()

    def _exchange(self, query: bytes) -> bytes:
        """Send the query and receive the whole answer.

        Raises:
            ConnectionFailedError: the server cannot be reached, or stops answering.
            WrongAnswerError: it answers something else.
            CancelledError: it was cancelled.
        """
        response = self._connection.ask(self._url, query, HEADERS)
        answer = bytearray()
        while received := self._connection.read(response, LARGEST_ANSWER):
            answer += received
            if len(answer) > LARGEST_ANSWER:
                message = f"it answers more than {LARGEST_ANSWER} bytes"
                raise WrongAnswerError(message)
        return bytes(answer)
