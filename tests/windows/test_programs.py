"""Finding the programs Penfold runs apart on Windows, such as Tesseract."""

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
