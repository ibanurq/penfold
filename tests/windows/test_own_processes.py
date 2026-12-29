"""Running a module of Penfold apart on Windows, where the Penfold installed has no Python but its own program."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from penfold.system.windows import own_processes

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"


def test_a_module_is_run_and_answers(tmp_path: Path) -> None:
    (empty := tmp_path / "empty.p12").touch()
    process = own_processes.start_own_module("penfold.signing.worker")
    request = json.dumps({"action": "open", "path": str(empty), "password": ""})
    answers, errors = process.communicate(request.encode() + b"\n", timeout=60)
    assert (process.returncode, answers, errors) == (0, b'{"problem": "unreadable"}\n', b"")


def test_the_penfold_installed_runs_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Penfold.exe, also when what asks is the program that checks the installer. Without a window."""
    started: list[tuple[list[str], int]] = []

    class Popen:
        def __init__(self, arguments: list[str], creationflags: int, **_others: object) -> None:
            started.append((arguments, creationflags))

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(subprocess, "Popen", Popen)
    own_processes.start_own_module("penfold.signing.worker")
    program = [str(tmp_path / "Penfold.exe"), "--run-module", "penfold.signing.worker"]
    assert started == [(program, subprocess.CREATE_NO_WINDOW)]
