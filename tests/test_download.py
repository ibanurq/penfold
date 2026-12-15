"""Downloading a file: in place only when whole and the one expected, how far it went, failing and cancelling.

A small web server in the test itself serves the files: the tests never connect to the internet.
"""

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from penfold.network.download import CHUNK, Download, DownloadError, RemoteFile, git_fingerprint
from tests.gtk_helpers import process_pending_events, wait_until

CONTENT = bytes(range(256)) * 1000  # 256 000 bytes: several chunks.


class _Server:
    """A web server on this computer that serves CONTENT in several ways, by path."""

    def __init__(self) -> None:
        self.release = threading.Event()  # Lets /slow and /silent go on.
        self.asked: list[str] = []
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True)

    def url(self, path: str) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host!s}:{port}{path}"

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self.release.set()
        self._server.shutdown()
        self._server.server_close()

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                pass

            def do_GET(self) -> None:
                server.asked.append(self.path)
                if self.path == "/moved":
                    self.send_response(302)
                    self.send_header("Location", "/file")
                    self.end_headers()
                elif self.path == "/missing":
                    self.send_error(404)
                elif self.path in {"/file", "/slow", "/silent", "/short"}:
                    self._send_file()
                else:
                    self.send_error(500)

            def _send_file(self) -> None:
                self.send_response(200)
                self.send_header("Content-Length", str(len(CONTENT)))
                self.end_headers()
                if self.path == "/silent":
                    server.release.wait(10)
                    return
                if self.path == "/short":
                    self.wfile.write(CONTENT[: len(CONTENT) // 2])
                    return
                self.wfile.write(CONTENT[:CHUNK])
                self.wfile.flush()
                if self.path == "/slow":
                    server.release.wait(10)
                self.wfile.write(CONTENT[CHUNK:])

        return Handler


@pytest.fixture
def server() -> Iterator[_Server]:
    serving = _Server()
    serving.start()
    yield serving
    serving.stop()


class _Watcher:
    """What a download says: its progress and how it finished."""

    def __init__(self) -> None:
        self.progress: list[tuple[int, int]] = []
        self.outcomes: list[DownloadError | None] = []

    def download(self, remote: RemoteFile, destination: Path, timeout: float = 5.0) -> Download:
        return Download(
            remote,
            destination,
            progress=lambda received, size: self.progress.append((received, size)),
            finished=self.outcomes.append,
            timeout=timeout,
        )

    def finish(self, download: Download) -> DownloadError | None:
        download.start()
        wait_until(lambda: bool(self.outcomes))
        return self.outcomes[0]


def expected(url: str, content: bytes = CONTENT) -> RemoteFile:
    return RemoteFile(url, len(content), git_fingerprint(content))


def test_git_fingerprint_is_the_one_git_gives() -> None:
    # What git hash-object says of a file with "hello\n".
    assert git_fingerprint(b"hello\n") == "ce013625030ba8dba906f756967f9e9ca394464a"


def test_downloads_the_file_into_place_and_says_how_far_it_went(server: _Server, tmp_path: Path) -> None:
    watcher = _Watcher()
    destination = tmp_path / "models" / "cat.traineddata"

    assert watcher.finish(watcher.download(expected(server.url("/file")), destination)) is None

    assert destination.read_bytes() == CONTENT
    assert list(destination.parent.iterdir()) == [destination]
    assert watcher.progress[-1] == (len(CONTENT), len(CONTENT))
    assert all(size == len(CONTENT) for _received, size in watcher.progress)


def test_follows_where_the_file_is_sent(server: _Server, tmp_path: Path) -> None:
    watcher = _Watcher()
    destination = tmp_path / "file"

    assert watcher.finish(watcher.download(expected(server.url("/moved")), destination)) is None

    assert server.asked == ["/moved", "/file"]
    assert destination.read_bytes() == CONTENT


def test_a_file_that_is_not_the_one_expected_is_not_kept(server: _Server, tmp_path: Path) -> None:
    watcher = _Watcher()
    remote = RemoteFile(server.url("/file"), len(CONTENT), git_fingerprint(b"another file"))

    assert isinstance(watcher.finish(watcher.download(remote, tmp_path / "file")), DownloadError)

    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("size", [len(CONTENT) - 1, len(CONTENT) + 1])
def test_a_file_of_another_size_is_not_kept(server: _Server, tmp_path: Path, size: int) -> None:
    watcher = _Watcher()
    remote = RemoteFile(server.url("/file"), size, git_fingerprint(CONTENT))

    assert isinstance(watcher.finish(watcher.download(remote, tmp_path / "file")), DownloadError)

    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("path", ["/missing", "/short"])
def test_an_answer_without_the_whole_file_fails(server: _Server, tmp_path: Path, path: str) -> None:
    watcher = _Watcher()

    assert isinstance(watcher.finish(watcher.download(expected(server.url(path)), tmp_path / "file")), DownloadError)

    assert list(tmp_path.iterdir()) == []


def test_waiting_too_long_without_receiving_anything_fails(server: _Server, tmp_path: Path) -> None:
    watcher = _Watcher()

    outcome = watcher.finish(watcher.download(expected(server.url("/silent")), tmp_path / "file", timeout=0.3))

    assert isinstance(outcome, DownloadError)
    assert list(tmp_path.iterdir()) == []


def test_without_a_server_it_fails(server: _Server, tmp_path: Path) -> None:
    watcher = _Watcher()
    url = server.url("/file")
    server.stop()

    assert isinstance(watcher.finish(watcher.download(expected(url), tmp_path / "file")), DownloadError)


def test_only_web_addresses_are_downloaded(tmp_path: Path) -> None:
    watcher = _Watcher()
    source = tmp_path / "source"
    source.write_bytes(CONTENT)

    outcome = watcher.finish(watcher.download(expected(source.as_uri()), tmp_path / "file"))

    assert isinstance(outcome, DownloadError)
    assert not (tmp_path / "file").exists()


def test_cancelling_stops_at_once_says_nothing_more_and_keeps_nothing(server: _Server, tmp_path: Path) -> None:
    watcher = _Watcher()
    folder = tmp_path / "models"
    download = watcher.download(expected(server.url("/slow")), folder / "file", timeout=10.0)
    download.start()
    wait_until(lambda: bool(watcher.progress))  # The first chunk arrived; the rest waits for the server.

    download.cancel()

    # The thread wakes up without waiting for the server, and deletes what it received.
    wait_until(lambda: not any(folder.iterdir()), timeout=2.0)
    server.release.set()
    said = len(watcher.progress)
    wait_until(lambda: not download._thread.is_alive(), timeout=2.0)
    process_pending_events()
    assert watcher.outcomes == []
    assert len(watcher.progress) == said


def test_cancelling_before_it_starts_downloads_nothing(server: _Server, tmp_path: Path) -> None:
    watcher = _Watcher()
    download = watcher.download(expected(server.url("/file")), tmp_path / "file")

    download.cancel()
    download.start()

    wait_until(lambda: not download._thread.is_alive(), timeout=2.0)
    process_pending_events()
    assert server.asked == []
    assert watcher.outcomes == []
    assert list(tmp_path.iterdir()) == []
