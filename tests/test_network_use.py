"""Only penfold/network/ connects to the internet: no other file of Penfold uses anything that does.

It looks at what each file imports and at the parts of GIO that connect, so that it does not depend on remembering it.
Opening a link in the browser does not count: the browser connects, not Penfold.
"""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

PACKAGE_DIRECTORY = Path(__file__).parent.parent / "penfold"
NETWORK_DIRECTORY = PACKAGE_DIRECTORY / "network"

# The modules that connect, or are only there to connect (urllib.parse only reads addresses).
NETWORK_MODULES = (
    "socket",
    "socketserver",
    "ssl",
    "asyncio",
    "http",
    "urllib.request",
    "urllib.error",
    "ftplib",
    "smtplib",
    "imaplib",
    "poplib",
    "xmlrpc",
    "requests",
    "urllib3",
    "httpx",
    "aiohttp",
    "gi.repository.Soup",
)
# The parts of GIO that connect: sockets, addresses, name lookups, secure connections, proxies and the network monitor.
GIO_NETWORK_PARTS = ("Socket", "Resolver", "Tls", "Dtls", "Proxy", "Network", "InetAddress", "InetSocketAddress")


def network_uses(source: str) -> Iterator[str]:
    """Yield what a Python source uses that connects to the internet."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "Gio":
            if node.attr.startswith(GIO_NETWORK_PARTS):
                yield f"Gio.{node.attr}"
            continue
        else:
            continue
        yield from (
            module
            for module in modules
            if any(module == used or module.startswith(f"{used}.") for used in NETWORK_MODULES)
        )


def test_no_file_outside_the_network_layer_connects() -> None:
    uses = [
        f"{source_file.relative_to(PACKAGE_DIRECTORY)} uses {used}"
        for source_file in sorted(PACKAGE_DIRECTORY.rglob("*.py"))
        if not source_file.is_relative_to(NETWORK_DIRECTORY)
        for used in network_uses(source_file.read_text(encoding="utf-8"))
    ]
    assert not uses, "Only penfold/network/ may connect to the internet:\n" + "\n".join(uses)


@pytest.mark.parametrize(
    "source",
    [
        "import socket",
        "import urllib.request",
        "from urllib.request import urlopen",
        "from urllib import request",
        "import http.client",
        "from http.client import HTTPSConnection",
        "from gi.repository import Soup",
        "client = Gio.SocketClient()",
        "Gio.Resolver.get_default()",
        "Gio.NetworkMonitor.get_default()",
        "Gio.TlsClientConnection.new(stream, None)",
    ],
)
def test_finds_what_connects(source: str) -> None:
    assert list(network_uses(source))


@pytest.mark.parametrize(
    "source",
    [
        "from urllib.parse import urljoin",
        "import urllib.parse",
        "from gi.repository import Gio, GLib",
        "Gio.File.new_for_path(path)",
        "launcher = Gtk.UriLauncher.new(uri)",
        "from penfold.network.download import Download",
    ],
)
def test_leaves_alone_what_does_not_connect(source: str) -> None:
    assert not list(network_uses(source))
