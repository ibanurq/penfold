"""What the Flatpak lets Penfold do: everything, unless its permissions take something away.

The documents can be opened again after a restart unless the Flatpak lacks the home folder, and Penfold may connect
to the internet unless the Flatpak was given no network.
"""

import sys
from pathlib import Path

import pytest

from penfold.system.linux.flatpak import read_permissions

# Only for Linux (tests/conftest.py leaves this folder out on Windows): checking the types for Windows skips the rest
# of this file.
assert sys.platform != "win32"


def reopens_documents(flatpak_info: Path) -> bool:
    return read_permissions(flatpak_info).home_folder


def connects(flatpak_info: Path) -> bool:
    return read_permissions(flatpak_info).network


CONTEXT = """[Application]
name=io.github.ibanurq.Penfold
runtime=runtime/org.gnome.Platform/x86_64/49

[Context]
shared={shared}
sockets=wayland;fallback-x11;
devices=dri;
filesystems={filesystems}

[Instance]
instance-id=123456789
"""


def flatpak_info(tmp_path: Path, filesystems: str = "home;", shared: str = "ipc;") -> Path:
    info = tmp_path / "flatpak-info"
    info.write_text(CONTEXT.format(filesystems=filesystems, shared=shared), encoding="utf-8")
    return info


@pytest.mark.parametrize(
    "filesystems",
    [
        "home;",  # As Penfold is published.
        "home:ro;",
        "xdg-run/gvfs;home;",
        "host;",
        "host:rw;",
        "~/;",
    ],
)
def test_the_home_folder_lets_documents_be_opened_again(tmp_path: Path, filesystems: str) -> None:
    assert reopens_documents(flatpak_info(tmp_path, filesystems))


@pytest.mark.parametrize(
    "filesystems",
    [
        "",  # Taken away with Flatseal or flatpak override --nofilesystem=home.
        "!home;",
        "!host;",
        "xdg-documents;xdg-download:ro;",  # Some folders only: as without access.
        "~/Documents;",
        "host-os;host-etc;",
        "homework;",
    ],
)
def test_without_the_home_folder_documents_cannot_be_opened_again(tmp_path: Path, filesystems: str) -> None:
    assert not reopens_documents(flatpak_info(tmp_path, filesystems))


def test_without_filesystems_documents_cannot_be_opened_again(tmp_path: Path) -> None:
    info = tmp_path / "flatpak-info"
    info.write_text("[Application]\nname=io.github.ibanurq.Penfold\n\n[Context]\nshared=ipc;\n", encoding="utf-8")
    assert not reopens_documents(info)


def test_outside_the_flatpak_documents_can_always_be_opened_again(tmp_path: Path) -> None:
    assert reopens_documents(tmp_path / "missing")


@pytest.mark.parametrize("content", ["not a key file", "[Context\nfilesystems=", "\udcff"])
def test_unreadable_permissions_change_nothing(tmp_path: Path, content: str) -> None:
    info = tmp_path / "flatpak-info"
    info.write_bytes(content.encode("utf-8", errors="surrogateescape"))
    assert reopens_documents(info)


@pytest.mark.parametrize("shared", ["network;ipc;", "ipc;network;", "network;"])
def test_with_the_network_shared_penfold_may_connect(tmp_path: Path, shared: str) -> None:
    assert connects(flatpak_info(tmp_path, shared=shared))


@pytest.mark.parametrize(
    "shared",
    [
        "ipc;",  # Taken away with Flatseal or flatpak override --unshare=network.
        "",
        "ipc;!network;",
        "networks;",
    ],
)
def test_without_the_network_penfold_may_not_connect(tmp_path: Path, shared: str) -> None:
    assert not connects(flatpak_info(tmp_path, shared=shared))


def test_without_shared_penfold_may_not_connect(tmp_path: Path) -> None:
    info = tmp_path / "flatpak-info"
    info.write_text("[Application]\nname=io.github.ibanurq.Penfold\n\n[Context]\nsockets=wayland;\n", encoding="utf-8")
    assert not connects(info)


def test_outside_the_flatpak_penfold_may_always_connect(tmp_path: Path) -> None:
    assert connects(tmp_path / "missing")


@pytest.mark.parametrize("content", ["not a key file", "[Context\nshared=", "\udcff"])
def test_unreadable_permissions_let_it_try(tmp_path: Path, content: str) -> None:
    info = tmp_path / "flatpak-info"
    info.write_bytes(content.encode("utf-8", errors="surrogateescape"))
    assert connects(info)
