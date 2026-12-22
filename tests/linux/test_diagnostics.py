"""What Penfold tells of Linux to whoever looks into a problem (the system, its desktop, its package); no log files."""

import sys
from pathlib import Path

import pytest

from penfold.system.linux import diagnostics, flatpak

# Only for Linux (tests/conftest.py leaves this folder out on Windows): checking the types for Windows skips the rest
# of this file.
assert sys.platform != "win32"


def release_file(folder: Path, content: str) -> Path:
    folder.mkdir(exist_ok=True)
    path = folder / "os-release"
    path.write_text(content, encoding="utf-8")
    return path


def test_the_name_of_the_system_is_the_one_it_gives_itself(tmp_path: Path) -> None:
    content = 'NAME="Debian GNU/Linux"\nPRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nVERSION_ID="13"\n'
    assert diagnostics.release_name(release_file(tmp_path, content)) == "Debian GNU/Linux 13 (trixie)"


@pytest.mark.parametrize("content", ['NAME="Debian GNU/Linux"\n', 'PRETTY_NAME=""\n', 'PRETTY_NAME="Debian\n'])
def test_without_a_name_to_give_there_is_none(tmp_path: Path, content: str) -> None:
    assert diagnostics.release_name(release_file(tmp_path, content)) is None


def test_a_file_that_is_not_there_gives_no_name(tmp_path: Path) -> None:
    assert diagnostics.release_name(tmp_path / "os-release") is None


def test_the_computers_own_name_comes_first_then_the_desktop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """In the Flatpak, the computer's own name is in /run/host; the runtime's, in /etc."""
    host = release_file(tmp_path / "host", 'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\n')
    runtime = release_file(tmp_path, 'PRETTY_NAME="GNOME 49 (Flatpak runtime)"\n')
    monkeypatch.setattr(diagnostics, "RELEASE_FILES", (tmp_path / "missing", host, runtime))
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
    assert diagnostics.system_name() == "Debian GNU/Linux 13 (trixie), GNOME"


def test_without_a_name_nor_a_desktop_it_is_linux(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(diagnostics, "RELEASE_FILES", (tmp_path / "missing",))
    monkeypatch.delenv("XDG_CURRENT_DESKTOP", raising=False)
    assert diagnostics.system_name() == "Linux"


def test_the_package_is_the_flatpak_only_in_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(flatpak, "in_flatpak", lambda: True)
    assert diagnostics.package_name() == "Flatpak"
    monkeypatch.setattr(flatpak, "in_flatpak", lambda: False)
    assert diagnostics.package_name() is None


def test_the_log_of_a_session_is_kept_in_no_file_there_is_the_terminal() -> None:
    assert diagnostics.log_folder() is None
