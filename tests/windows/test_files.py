"""Putting a file just written in the place of another on Windows, which does not let it while another has it open."""

import stat
import sys
import threading
from pathlib import Path

import pytest

from penfold.errors import FileInUseError
from penfold.system.windows import files

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"


@pytest.fixture
def written(tmp_path: Path) -> Path:
    """A file just written, to put in the place of another."""
    new = tmp_path / ".invoice.pdf.part"
    new.write_bytes(b"new")
    return new


@pytest.fixture
def target(tmp_path: Path) -> Path:
    """The file to replace."""
    old = tmp_path / "invoice.pdf"
    old.write_bytes(b"old")
    return old


@pytest.fixture
def few_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Not 3 seconds of attempts, when the file is not let go of."""
    monkeypatch.setattr(files, "ATTEMPTS", 3)
    monkeypatch.setattr(files, "WAIT", 0.01)


def test_a_file_is_put_in_the_place_of_another(written: Path, target: Path) -> None:
    files.replace_file(written, target)
    assert target.read_bytes() == b"new"
    assert not written.exists()


def test_a_file_another_program_holds_a_moment_is_replaced_once_let_go(written: Path, target: Path) -> None:
    """As an antivirus does, checking it: Python opens a file as most programs do, not sharing it to be deleted."""
    held = target.open("rb")
    threading.Timer(1, held.close).start()
    files.replace_file(written, target)
    assert held.closed
    assert target.read_bytes() == b"new"


@pytest.mark.usefixtures("few_attempts")
def test_a_file_another_program_keeps_open_is_left_as_it_was(written: Path, target: Path) -> None:
    with target.open("rb"):
        assert files.in_use(target)
        with pytest.raises(FileInUseError):
            files.replace_file(written, target)
    assert target.read_bytes() == b"old"
    assert written.read_bytes() == b"new"


@pytest.mark.usefixtures("few_attempts")
def test_a_read_only_file_is_not_taken_for_one_in_use(written: Path, target: Path) -> None:
    """It cannot be replaced either, but closing another program would not help."""
    target.chmod(stat.S_IREAD)
    try:
        with pytest.raises(PermissionError):
            files.replace_file(written, target)
        assert not files.in_use(target)
    finally:
        target.chmod(stat.S_IREAD | stat.S_IWRITE)
    assert target.read_bytes() == b"old"


def test_a_file_another_program_has_open_is_read(target: Path) -> None:
    """Most programs let others read what they have open."""
    with target.open("rb"), files.open_to_read(target) as file:
        assert file.read() == b"old"


@pytest.mark.usefixtures("few_attempts")
def test_a_file_that_cannot_be_read_because_another_program_holds_it_says_so(target: Path) -> None:
    handle = files.kernel32.CreateFileW(str(target), files.DELETE, 0, None, files.OPEN_EXISTING, 0, None)
    assert handle != files.INVALID_HANDLE_VALUE
    try:
        with pytest.raises(FileInUseError):
            files.open_to_read(target)
    finally:
        files.kernel32.CloseHandle(handle)
    with files.open_to_read(target) as file:
        assert file.read() == b"old"


def test_a_file_no_one_has_open_or_missing_is_not_in_use(target: Path, tmp_path: Path) -> None:
    assert not files.in_use(target)
    assert not files.in_use(tmp_path / "missing.pdf")
