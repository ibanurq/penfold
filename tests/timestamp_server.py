"""A server of timestamps in the tests themselves, which never connect to the internet, and what gives good ones.

The timestamps are made by OpenSSL, with a made-up certificate: without it, only the answers that are not good can be
tried.
"""

import shutil
import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tests.sample_certificates import MadeCertificate, authority, make_certificate

HAS_OPENSSL = shutil.which("openssl") is not None
TIME_STAMPING = "1.3.6.1.5.5.7.3.8"
CONFIGURATION = """
[tsa]
default_tsa = made_up
[made_up]
serial = serial
default_policy = 1.2.3.4
digests = sha256
signer_digest = sha256
ess_cert_id_chain = no
"""


def timestamp_authority(
    *purposes: str, kind: str = "rsa", is_critical: bool = True, says_purpose: bool = True
) -> MadeCertificate:
    """The certificate of a made-up authority that gives timestamps, or of one that says it is for something else."""
    given = (purposes or (TIME_STAMPING,)) if says_purpose else ()
    name = "CN=Sellos de prueba,C=ES"
    return make_certificate(name, kind=kind, purposes=given, is_critical=is_critical, authority=authority())


class TimestampAuthority:
    """What answers a query with a good timestamp."""

    def __init__(self, folder: Path, made: MadeCertificate | None = None) -> None:
        """Work in a folder, with a certificate."""
        self._folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "configuration").write_text(CONFIGURATION, encoding="utf-8")
        (folder / "serial").write_text("01\n", encoding="utf-8")
        (folder / "certificate").write_bytes((made or timestamp_authority()).as_text())

    def answer(self, query: bytes) -> bytes:
        """The answer to a query (TimeStampResp)."""
        (self._folder / "query").write_bytes(query)
        files = ("-signer", "certificate", "-inkey", "certificate", "-chain", "certificate", "-out", "answer")
        command = ("openssl", "ts", "-reply", "-config", "configuration", "-queryfile", "query", *files)
        subprocess.run(command, cwd=self._folder, check=True, capture_output=True)
        return (self._folder / "answer").read_bytes()


class TimestampServer:
    """A web server on this computer that answers queries as the test says."""

    def __init__(self, answer: Callable[[bytes], bytes]) -> None:
        """Answer every query with what a function gives; it may be changed."""
        self.answer = answer
        self.status = 200
        self.location = ""
        self.release = threading.Event()  # Lets go on what waits for it, when the test ends.
        self.asked: list[tuple[str, Message, bytes]] = []
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True)

    @property
    def url(self) -> str:
        """Its address."""
        host, port = self._server.server_address[:2]
        return f"http://{host!s}:{port}/tsa"

    def start(self) -> None:
        """Start answering."""
        self._thread.start()

    def stop(self) -> None:
        """Stop answering, once."""
        self.release.set()
        if self._thread.is_alive():
            self._server.shutdown()
            self._thread.join()
            self._server.server_close()

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                """Say nothing."""

            def do_POST(self) -> None:
                query = self.rfile.read(int(self.headers["Content-Length"]))
                server.asked.append((self.path, self.headers, query))
                if server.location and self.path == "/tsa":
                    self.send_response(302)
                    self.send_header("Location", server.location)
                    self.end_headers()
                    return
                answer = server.answer(query)
                self.send_response(server.status)
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

        return Handler


@contextmanager
def serving(answer: Callable[[bytes], bytes]) -> Iterator[TimestampServer]:
    """A server while it is used."""
    server = TimestampServer(answer)
    server.start()
    try:
        yield server
    finally:
        server.stop()
