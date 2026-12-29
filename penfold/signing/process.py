"""The process apart that has the key and signs (worker.py), from here: what it is asked, and its end."""

import json
import subprocess
import threading
from types import TracebackType
from typing import Any, Self

from penfold.errors import SigningCancelledError, SigningError
from penfold.system.own_processes import start_own_module

WORKER = "penfold.signing.worker"
# How long it may take to end once it is stopped, in seconds.
ENDING_WAIT = 10


class SigningProcess:
    """The process apart, asked one thing at a time. It has to be stopped (or used in a "with")."""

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

    def __enter__(self) -> Self:
        """Itself."""
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, traceback: TracebackType | None
    ) -> None:
        """Stop it."""
        self.stop()

    def ask(self, request: dict[str, object], wait: float) -> dict[str, Any]:
        """The answer to a request; the process is stopped if it takes longer than these seconds.

        Raises:
            SigningCancelledError: the user did not give the system what the key needs.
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
        if "cancelled" in answer:
            raise SigningCancelledError(answer["cancelled"])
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
