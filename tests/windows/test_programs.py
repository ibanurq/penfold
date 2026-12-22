"""Finding the programs Penfold runs apart on Windows, such as Tesseract, and starting them."""

import sys
from pathlib import Path

from penfold.system.windows import programs

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"


def test_a_program_is_found_by_its_name_without_exe() -> None:
    found = programs.find_program("tesseract")
    assert found is not None
    assert Path(found).suffix.lower() == ".exe"


def test_a_program_not_installed_is_not_found() -> None:
    assert programs.find_program("no-such-program") is None


def test_a_program_is_started_without_a_window_and_with_nothing_to_read() -> None:
    """A program of the console, as Tesseract: started so, it has no console window, which Windows would show black."""
    check = "import ctypes, sys; print(ctypes.windll.kernel32.GetConsoleWindow(), repr(sys.stdin.read()))"
    started = programs.start_program([sys.executable, "-c", check])
    output, errors = started.communicate(timeout=60)
    assert (started.returncode, errors) == (0, b"")
    assert output.split() == [b"0", b"''"]
