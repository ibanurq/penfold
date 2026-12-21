"""Opening a file with its application on Windows, as a double click does, and where its copy goes."""

import sys
from pathlib import Path

import pytest
from gi.repository import Gtk

from penfold.system.shared import copies
from penfold.system.windows import opening

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"


def test_a_file_is_opened_as_a_double_click_does(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    opened: list[Path] = []
    monkeypatch.setattr(opening.os, "startfile", opened.append)
    opening.open_with_system(tmp_path / "photo.png", Gtk.Window(), lambda: None)
    assert opened == [tmp_path / "photo.png"]


def test_a_file_windows_cannot_open_is_said(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def cannot_open(_path: Path) -> None:
        raise OSError

    failed: list[bool] = []
    monkeypatch.setattr(opening.os, "startfile", cannot_open)
    opening.open_with_system(tmp_path / "photo.png", Gtk.Window(), lambda: failed.append(True))
    assert failed == [True]


def test_the_copies_are_in_the_temporary_folder_without_those_left(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    left = tmp_path / f"{copies.OPENED_PREFIX}old"
    left.mkdir()
    monkeypatch.setattr(opening.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(copies, "_opened_folder", None)
    folder = opening.folder_for_opening()
    assert folder.parent.parent == tmp_path
    assert not left.exists()  # left by a Penfold that did not stop properly
