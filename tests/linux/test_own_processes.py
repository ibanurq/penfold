"""Running a module of Penfold apart on Linux, and keeping the memory of that process to itself."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from penfold.system.linux import own_processes

# Only for Linux (tests/conftest.py leaves this folder out on Windows): checking the types for Windows skips the rest
# of this file.
assert sys.platform != "win32"

# prctl: whether the memory of the process can be written down or read (prctl's own manual).
PR_GET_DUMPABLE = 3


def test_the_memory_of_the_process_is_not_written_down() -> None:
    """In a process of its own: it cannot be undone."""
    asked = f"""
import ctypes, resource
from penfold.system.linux.own_processes import keep_memory_private
prctl = ctypes.CDLL(None).prctl
print(prctl({PR_GET_DUMPABLE}, 0, 0, 0, 0))
keep_memory_private()
print(prctl({PR_GET_DUMPABLE}, 0, 0, 0, 0), *resource.getrlimit(resource.RLIMIT_CORE))
"""
    said = subprocess.run([sys.executable, "-c", asked], capture_output=True, check=True).stdout
    assert said.split() == [b"1", b"0", b"0", b"0"]


def test_a_module_is_run_without_the_users_variables(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A module of Python's own is not taken from a folder of the user's."""
    (tmp_path / "json.py").write_text("raise SystemExit(7)", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    (empty := tmp_path / "empty.p12").touch()
    process = own_processes.start_own_module("penfold.signing.worker")
    request = json.dumps({"action": "open", "path": str(empty), "password": ""})
    answers, errors = process.communicate(request.encode() + b"\n", timeout=60)
    assert (process.returncode, answers, errors) == (0, b'{"problem": "unreadable"}\n', b"")
