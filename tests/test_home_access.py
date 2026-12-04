"""Whether the documents can be opened again after a restart: always, unless the Flatpak lacks the home folder."""

from pathlib import Path

import pytest

from penfold.home_access import reopens_documents

CONTEXT = """[Application]
name=io.github.ibanurq.Penfold
runtime=runtime/org.gnome.Platform/x86_64/49

[Context]
shared=ipc;
sockets=wayland;fallback-x11;
devices=dri;
filesystems={filesystems}

[Instance]
instance-id=123456789
"""


def flatpak_info(tmp_path: Path, filesystems: str) -> Path:
    info = tmp_path / "flatpak-info"
    info.write_text(CONTEXT.format(filesystems=filesystems), encoding="utf-8")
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
