"""What the Penfold installed on Windows does otherwise: its own programs, and nothing of its own to other programs."""

import os
import sys
from pathlib import Path

import pytest
from gi.repository import Gtk

from penfold.system.windows import diagnostics, installation, opening, programs

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder of a Penfold installed, as PyInstaller says it, with a program of its own."""
    folder = tmp_path / "Iñaki" / "Programs" / "Penfold"
    folder.mkdir(parents=True)
    (folder / "tesseract.exe").write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(folder), raising=False)
    return folder


def test_run_from_its_code_it_is_not_installed() -> None:
    assert installation.installed_folder() is None
    assert programs.tessdata_folder() is None


def test_installed_it_says_its_package(installed: Path) -> None:
    assert installation.installed_folder() == installed
    assert diagnostics.package_name() == "Windows installer"


def test_installed_only_its_own_programs_are_found(installed: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never one in the folder it is started in, that of the document double-clicked."""
    documents = installed.parent / "Documents"
    documents.mkdir()
    for name in ("tesseract.exe", "another.exe"):
        (documents / name).write_bytes(b"")
    monkeypatch.chdir(documents)
    assert programs.find_program("tesseract") == str(installed / "tesseract.exe")
    assert programs.find_program("another") is None
    assert programs.tessdata_folder() == installed / "share" / "tessdata"


def test_a_file_is_opened_without_the_variables_of_the_penfold_installed(
    installed: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Another program made with GTK would look for its own files where they say."""
    system = r"C:\Windows\system32"
    monkeypatch.setenv("GI_TYPELIB_PATH", str(installed / "gi_typelibs"))
    monkeypatch.setenv("PATH", os.pathsep.join((str(installed), system)))
    monkeypatch.setenv("SOMETHING_ELSE", "as it was")
    given: list[tuple[str | None, ...]] = []

    def start(_path: Path) -> None:
        given.append(tuple(map(os.environ.get, ("GI_TYPELIB_PATH", "PATH", "SOMETHING_ELSE"))))

    monkeypatch.setattr(opening.os, "startfile", start)
    opening.open_with_system(tmp_path / "photo.png", Gtk.Window(), lambda: None)
    assert given == [(None, system, "as it was")]
    assert os.environ["GI_TYPELIB_PATH"] == str(installed / "gi_typelibs")
    assert os.environ["PATH"] == os.pathsep.join((str(installed), system))
