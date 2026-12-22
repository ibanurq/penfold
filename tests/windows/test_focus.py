"""Handing over the focus to the Penfold running on Windows.

That its window comes to the front is not seen here: Windows only keeps it behind while someone uses another program.
"""

import sys
from types import SimpleNamespace

import pytest

from penfold.system.windows import focus

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"


def test_windows_is_asked_to_let_any_program_come_to_the_front(monkeypatch: pytest.MonkeyPatch) -> None:
    allowed: list[int] = []
    monkeypatch.setattr(focus, "user32", SimpleNamespace(AllowSetForegroundWindow=allowed.append))
    focus.hand_over_focus()
    assert allowed == [focus.ASFW_ANY]


def test_windows_takes_what_it_is_asked() -> None:
    """Whether it allows it or not depends on what is in use."""
    focus.hand_over_focus()
