"""Whether Penfold may connect to the internet: always, unless the Flatpak was given no network."""

from pathlib import Path

import pytest

from penfold.network.permission import connects

CONTEXT = """[Application]
name=io.github.ibanurq.Penfold
runtime=runtime/org.gnome.Platform/x86_64/49

[Context]
shared={shared}
sockets=wayland;fallback-x11;
devices=dri;
filesystems=home;

[Instance]
instance-id=123456789
"""


def flatpak_info(tmp_path: Path, shared: str) -> Path:
    info = tmp_path / "flatpak-info"
    info.write_text(CONTEXT.format(shared=shared), encoding="utf-8")
    return info


@pytest.mark.parametrize("shared", ["network;ipc;", "ipc;network;", "network;"])
def test_with_the_network_shared_penfold_may_connect(tmp_path: Path, shared: str) -> None:
    assert connects(flatpak_info(tmp_path, shared))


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
    assert not connects(flatpak_info(tmp_path, shared))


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
