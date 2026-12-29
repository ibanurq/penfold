"""Cutting a connection on Linux while a thread waits to receive from it."""

import socket
import sys
import threading

from penfold.network.connection import Connection

# Only for Linux (tests/conftest.py leaves this folder out on Windows): checking the types for Windows skips the rest
# of this file.
assert sys.platform != "win32"


def test_the_thread_that_waits_wakes_up_with_its_socket_still_open() -> None:
    """If it were closed, something else opened just then might have its number, by which TLS goes on reading."""
    here, there = socket.socketpair()
    received: list[bytes] = []
    waiting = threading.Thread(target=lambda: received.append(here.recv(1)), daemon=True)
    with here, there:
        here.settimeout(10)
        connection = Connection(10)
        connection._hold(here)
        waiting.start()
        connection.cancel()
        waiting.join(5)
        assert received == [b""]
        assert here.fileno() != -1
