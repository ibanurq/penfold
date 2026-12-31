"""Putting a file just written in the place of another on Linux: in one step, even while another program has it open."""

import sys
from pathlib import Path

from penfold.system.linux import files

# Only for Linux (tests/conftest.py leaves this folder out on Windows): checking the types for Windows skips the rest
# of this file.
assert sys.platform != "win32"


def test_a_file_is_put_in_the_place_of_another_that_is_open(tmp_path: Path) -> None:
    """Whoever has the old one open goes on reading it."""
    new = tmp_path / ".invoice.pdf.part"
    new.write_bytes(b"new")
    target = tmp_path / "invoice.pdf"
    target.write_bytes(b"old")
    with target.open("rb") as held:
        files.replace_file(new, target)
        assert held.read() == b"old"
    assert target.read_bytes() == b"new"
    assert not new.exists()


def test_a_file_another_program_has_open_is_read(tmp_path: Path) -> None:
    path = tmp_path / "invoice.pdf"
    path.write_bytes(b"old")
    with path.open("ab"), files.open_to_read(path) as file:
        assert file.read() == b"old"
