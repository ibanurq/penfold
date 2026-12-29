"""Bringing a window to the front on Windows, and handing over the focus to the Penfold running.

That it does come to the front is not seen here: Windows only keeps it behind while someone uses another program.
"""

import ctypes
import logging
import os
import sys
from collections.abc import Iterator
from ctypes import wintypes
from types import SimpleNamespace

import pytest
from gi.repository import Gtk

from penfold.system.windows import focus
from tests.gtk_helpers import process_pending_events

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"

# A window of another program.
ANOTHER = 1


@pytest.fixture
def window() -> Iterator[Gtk.Window]:
    gtk_window = Gtk.Window(title="Factura ñ € Ω")
    yield gtk_window
    gtk_window.destroy()
    process_pending_events()


@pytest.mark.parametrize("answer", [1, 0])
def test_windows_is_asked_to_let_any_program_come_to_the_front(monkeypatch: pytest.MonkeyPatch, answer: int) -> None:
    allowed: list[int] = []

    def allow(process: int) -> int:
        allowed.append(process)
        return answer

    monkeypatch.setattr(focus, "user32", SimpleNamespace(AllowSetForegroundWindow=allow))
    assert focus.hand_over_focus() is bool(answer)
    assert allowed == [focus.ASFW_ANY]


def test_windows_takes_what_it_is_asked(window: Gtk.Window) -> None:
    """Whether it allows it or not depends on what is in use."""
    assert focus.hand_over_focus() in {True, False}
    focus.bring_to_front(window)
    assert window.get_visible()


def test_a_window_of_gtk_is_known_to_windows(window: Gtk.Window) -> None:
    window.present()
    surface = window.get_surface()
    assert surface is not None
    handle = focus.window_handle(surface)
    user32 = ctypes.WinDLL("user32")
    process = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(process))
    assert process.value == os.getpid()
    title = ctypes.create_unicode_buffer(100)
    user32.GetWindowTextW(wintypes.HWND(handle), title, len(title))
    assert title.value == "Factura ñ € Ω"


@pytest.mark.parametrize("lets", [True, False])
def test_windows_is_asked_for_the_window_shown_and_the_log_keeps_its_answer(
    window: Gtk.Window, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, *, lets: bool
) -> None:
    front: list[int | None] = [ANOTHER]
    asked: list[int | None] = []

    def ask(handle: int | None) -> int:
        asked.append(handle)
        if lets:
            front[0] = handle
        return int(lets)

    fake = SimpleNamespace(GetForegroundWindow=lambda: front[0], SetForegroundWindow=ask)
    monkeypatch.setattr(focus, "user32", fake)
    with caplog.at_level(logging.INFO, focus.__name__):
        focus.bring_to_front(window)
    assert window.get_visible()
    surface = window.get_surface()
    assert surface is not None
    assert asked == [focus.window_handle(surface)]
    (record,) = [record for record in caplog.records if record.name == focus.__name__]
    assert record.getMessage() == (
        f"A window to bring to the front: there already, False; Windows lets it, {lets}; there now, {lets}"
    )


def test_a_window_that_was_disabled_can_be_used_again(window: Gtk.Window) -> None:
    """As what asks for a PIN leaves it if its process is ended."""
    assert focus.window_number(window) == 0
    focus.enable(window)
    window.present()
    number = focus.window_number(window)
    surface = window.get_surface()
    assert surface is not None
    assert number == focus.window_handle(surface)
    user32 = ctypes.WinDLL("user32")
    for is_enabled in (False, True):
        user32.EnableWindow(wintypes.HWND(number), is_enabled)
        focus.enable(window)
        assert user32.IsWindowEnabled(wintypes.HWND(number))
