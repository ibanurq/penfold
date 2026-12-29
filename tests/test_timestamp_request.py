"""Asking a server for a timestamp: what is sent, what goes wrong, and cancelling. A server in the test answers."""

import socket
import threading
import time
from collections.abc import Iterator

import pytest

from penfold import config
from penfold.errors import InvalidTimestampError, NoTimestampAnswerError, SigningError
from penfold.network import timestamp_request
from penfold.network.connection import Connection, WrongAnswerError
from penfold.network.timestamp_request import LARGEST_ANSWER, TimestampRequest
from tests.timestamp_server import TimestampServer, serving

QUERY = b"a query"


@pytest.fixture
def server() -> Iterator[TimestampServer]:
    """A server that answers with what it was asked."""
    with serving(lambda query: b"answer to " + query) as answering:
        yield answering


def test_the_query_is_sent_and_its_answer_comes_whole(server: TimestampServer) -> None:
    server.answer = lambda query: query * 10_000
    assert TimestampRequest(server.url).send(QUERY) == QUERY * 10_000
    [(path, headers, content)] = server.asked
    assert (path, content) == ("/tsa", QUERY)
    assert headers["Content-Type"] == "application/timestamp-query"
    assert headers["User-Agent"] == f"Penfold/{config.VERSION}"


def test_it_is_sent_again_where_the_server_says(server: TimestampServer) -> None:
    server.location = "/elsewhere"
    assert TimestampRequest(server.url).send(QUERY) == b"answer to a query"
    assert [(path, content) for path, _headers, content in server.asked] == [("/tsa", QUERY), ("/elsewhere", QUERY)]


def test_what_is_not_an_address_is_not_followed(server: TimestampServer) -> None:
    server.location = "http://["
    with pytest.raises(InvalidTimestampError, match="not an address"):
        TimestampRequest(server.url).send(QUERY)


@pytest.mark.parametrize("scheme", ["https", "HTTPS", "ht\ttps"])
def test_it_is_not_sent_from_a_protected_address_to_another(
    server: TimestampServer, monkeypatch: pytest.MonkeyPatch, scheme: str
) -> None:
    """However the user wrote it."""

    class FakeAnswer:
        status, reason = 302, "Found"

        def getheader(self, _name: str) -> str:
            return server.url

    connection = Connection(1)
    monkeypatch.setattr(connection, "_ask_once", lambda *_arguments: FakeAnswer())
    with pytest.raises(WrongAnswerError, match="not protected"):
        connection.ask(f"{scheme}://timestamp.example.com", QUERY)
    assert server.asked == []


@pytest.mark.parametrize("status", [204, 404, 500])
def test_an_answer_that_is_not_that_is_not_a_timestamp(server: TimestampServer, status: int) -> None:
    server.status = status
    server.answer = lambda _query: b""
    with pytest.raises(InvalidTimestampError, match=str(status)):
        TimestampRequest(server.url).send(QUERY)


def test_an_answer_too_large_is_not_a_timestamp(server: TimestampServer) -> None:
    server.answer = lambda _query: bytes(LARGEST_ANSWER + 1)
    with pytest.raises(InvalidTimestampError, match="answers more"):
        TimestampRequest(server.url).send(QUERY)
    server.answer = lambda _query: bytes(LARGEST_ANSWER)
    assert len(TimestampRequest(server.url).send(QUERY)) == LARGEST_ANSWER


def test_without_a_server_there_is_no_answer(server: TimestampServer) -> None:
    server.stop()
    with pytest.raises(NoTimestampAnswerError):
        TimestampRequest(server.url).send(QUERY)


@pytest.mark.parametrize(
    "url",
    [
        "",
        "timestamp.example.com",
        "file:///etc/hostname",
        "http://",
        "https://:443/tsa",
        "http://a:b/",
        "http://[",
        "http://a b/",
    ],
)
def test_what_is_not_a_web_address_does_not_answer(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """It is not even tried: without a server in the address, Windows would connect to this same computer."""
    connected: list[object] = []

    def connect(address: object, *_arguments: object) -> None:
        connected.append(address)
        raise OSError

    monkeypatch.setattr(socket, "create_connection", connect)
    with pytest.raises(NoTimestampAnswerError):
        TimestampRequest(url).send(QUERY)
    assert connected == []


def wait_for(server: TimestampServer) -> None:
    """Have a server receive the queries, but not answer until the test ends."""

    def answer(_query: bytes) -> bytes:
        server.release.wait(10)
        return b""

    server.answer = answer


def test_waiting_has_an_end(server: TimestampServer) -> None:
    wait_for(server)
    with pytest.raises(NoTimestampAnswerError):
        TimestampRequest(server.url, longest_wait=0.3).send(QUERY)


def test_a_slow_answer_has_an_end_too(server: TimestampServer, monkeypatch: pytest.MonkeyPatch) -> None:
    """Though something comes every little while."""
    monkeypatch.setattr(timestamp_request, "Connection", lambda _timeout: Connection(10))
    wait_for(server)
    with pytest.raises(NoTimestampAnswerError, match="took more than"):
        TimestampRequest(server.url, longest_wait=0.3).send(QUERY)


@pytest.mark.parametrize("is_connected", [True, False])
def test_cancelling_stops_waiting_at_once(
    server: TimestampServer, monkeypatch: pytest.MonkeyPatch, is_connected: bool
) -> None:
    """Also while connecting, which nothing can stop."""
    if is_connected:
        wait_for(server)
    else:

        def connect(*_arguments: object) -> None:
            server.release.wait(10)
            raise OSError

        monkeypatch.setattr(Connection, "_connect", connect)
    request = TimestampRequest(server.url)
    errors: list[SigningError] = []

    def send() -> None:
        try:
            request.send(QUERY)
        except SigningError as error:
            errors.append(error)

    sending = threading.Thread(target=send)
    sending.start()
    while is_connected and not server.asked:
        time.sleep(0.01)
    request.cancel()
    sending.join(2)
    assert [type(error) for error in errors] == [NoTimestampAnswerError]


def test_cancelled_before_it_sends_nothing(server: TimestampServer) -> None:
    request = TimestampRequest(server.url)
    request.cancel()
    with pytest.raises(NoTimestampAnswerError):
        request.send(QUERY)
    server.stop()
    assert server.asked == []
