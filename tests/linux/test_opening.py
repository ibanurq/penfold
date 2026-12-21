"""Opening a file with its application on Linux, directly or through the Flatpak's portal, and where its copy goes."""

import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gio, Gtk

from penfold.system.linux import flatpak, opening
from penfold.system.shared import copies
from tests.test_sidebar import window

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

# Only for Linux (tests/conftest.py leaves this folder out on Windows): checking the types for Windows skips the rest
# of this file.
assert sys.platform != "win32"

__all__ = ["window"]


def test_outside_the_flatpak_a_file_is_opened_directly(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    monkeypatch.setattr(flatpak, "FLATPAK_INFO", tmp_path / "missing")
    monkeypatch.setattr(
        Gio.AppInfo, "launch_default_for_uri_async", lambda uri, _context, _cancellable, _callback: asked.append(uri)
    )
    opening.open_with_system(tmp_path / "photo.png", window, lambda: None)
    assert asked == [(tmp_path / "photo.png").as_uri()]


def test_inside_the_flatpak_a_file_is_opened_through_the_portal(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flatpak_info = tmp_path / ".flatpak-info"
    flatpak_info.write_text("[Application]\n")
    launched: list[str] = []

    class Launcher:
        def __init__(self, file: Gio.File) -> None:
            self.file = file

        def launch(self, *_arguments: object) -> None:
            launched.append(str(self.file.get_path()))

    monkeypatch.setattr(flatpak, "FLATPAK_INFO", flatpak_info)
    monkeypatch.setattr(Gtk.FileLauncher, "new", Launcher)
    opening.open_with_system(tmp_path / "photo.png", window, lambda: None)
    assert launched == [str(tmp_path / "photo.png")]


def test_inside_the_flatpak_the_copies_are_in_its_cache_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its temporary folder is out of the system's sight: the portal could not open them there."""
    flatpak_info = tmp_path / ".flatpak-info"
    flatpak_info.write_text("[Application]\n")
    cache = tmp_path / "cache"
    left = cache / f"{copies.OPENED_PREFIX}old"
    left.mkdir(parents=True)
    monkeypatch.setattr(flatpak, "FLATPAK_INFO", flatpak_info)
    monkeypatch.setattr(opening.GLib, "get_user_cache_dir", lambda: str(cache))
    monkeypatch.setattr(copies, "_opened_folder", None)
    folder = opening.folder_for_opening()
    assert folder.parent.parent == cache
    assert not left.exists()  # left by a Penfold that did not stop properly


def test_outside_the_flatpak_the_copies_are_in_the_temporary_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(flatpak, "FLATPAK_INFO", tmp_path / "missing")
    monkeypatch.setattr(copies, "_opened_folder", None)
    folder = opening.folder_for_opening()
    assert folder.parent.parent == Path(tempfile.gettempdir())
