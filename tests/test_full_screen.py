"""Full screen: F11 or the document menu, everything still in sight; Esc leaves it when nothing else is to cancel."""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gdk

from tests.gtk_helpers import process_pending_events
from tests.sample_pdfs import make_pdf
from tests.test_document_window import open_and_wait, window

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]


class FullScreenCalls:
    """Stands for the desktop, which would put the window in full screen and take it out."""

    def __init__(self, window: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch) -> None:
        self.full = False
        monkeypatch.setattr(window, "is_fullscreen", self.is_full)
        monkeypatch.setattr(window, "unfullscreen", self._leave)

    def is_full(self) -> bool:
        return self.full

    def _leave(self) -> None:
        self.full = False


def press_escape(window: "PenfoldWindow") -> bool:
    return bool(window.sidebar_control._on_key_pressed(None, Gdk.KEY_Escape, 0, Gdk.ModifierType(0)))  # type: ignore[arg-type]


def test_f11_and_the_menu_item_belong_to_the_full_screen_action(application: "PenfoldApplication") -> None:
    assert application.get_accels_for_action("win.full-screen") == ["F11"]


def test_the_tick_follows_the_window(window: "PenfoldWindow", tmp_path: Path) -> None:
    open_and_wait(window, make_pdf(tmp_path / "a.pdf"))
    action = window.lookup_action("full-screen")
    assert action is not None
    state = action.get_state()
    assert state is not None
    assert not state.get_boolean()
    window.set_property("fullscreened", True)
    process_pending_events()
    state = action.get_state()
    assert state is not None
    assert state.get_boolean() == window.get_property("fullscreened")


def test_escape_leaves_full_screen_only_when_nothing_else_is_to_cancel(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_and_wait(window, make_pdf(tmp_path / "a.pdf"))
    desktop = FullScreenCalls(window, monkeypatch)
    desktop.full = True
    window.sidebar_control.open_find()
    process_pending_events()
    assert press_escape(window)
    assert desktop.is_full()  # It closed Find.
    assert press_escape(window)
    assert not desktop.is_full()
    assert not press_escape(window)
