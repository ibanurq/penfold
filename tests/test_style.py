"""The style of the interface: it follows the system, and night mode puts it in dark style, as the pages."""

from collections.abc import Iterator
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw, Gio, Gtk

from penfold import config
from tests.gtk_helpers import process_pending_events

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.window import PenfoldWindow


@pytest.fixture
def settings(application: "PenfoldApplication") -> Iterator[Gio.Settings]:  # noqa: ARG001 (its startup)
    """Return Penfold's settings, with night mode put back to its default afterwards."""
    penfold_settings = Gio.Settings(schema_id=config.APP_ID)
    yield penfold_settings
    penfold_settings.reset("night-mode")
    process_pending_events()


@pytest.fixture
def window(application: "PenfoldApplication") -> "PenfoldWindow":
    """Open Penfold's window."""
    application.activate()
    process_pending_events()
    active = application.get_active_window()
    from penfold.ui.window import PenfoldWindow

    assert isinstance(active, PenfoldWindow)
    return active


def test_by_default_the_style_follows_the_system(settings: Gio.Settings) -> None:
    assert not settings.get_boolean("night-mode")
    assert Adw.StyleManager.get_default().get_color_scheme() == Adw.ColorScheme.DEFAULT


def test_night_mode_puts_the_interface_in_dark_style_and_back_to_the_system(settings: Gio.Settings) -> None:
    """As in other readers: reading in the dark, a light interface round the pages would dazzle too."""
    manager = Adw.StyleManager.get_default()
    settings.set_boolean("night-mode", True)
    process_pending_events()
    assert manager.get_color_scheme() == Adw.ColorScheme.FORCE_DARK
    assert manager.get_dark()
    settings.set_boolean("night-mode", False)
    process_pending_events()
    assert manager.get_color_scheme() == Adw.ColorScheme.DEFAULT


def test_the_main_menus_have_no_style_circles(window: "PenfoldWindow") -> None:
    """The style is the system's: the menu only has its items, the first of them Open."""
    buttons = (window.welcome_menu_button, window.sidebar.main_menu_button, window.document_header.main_menu_button)
    for button in buttons:
        popover = button.get_popover()
        assert isinstance(popover, Gtk.PopoverMenu)
        pending: list[Gtk.Widget] = [popover]
        while pending:
            widget = pending.pop()
            assert not isinstance(widget, Gtk.ToggleButton)
            pending += list(widget)
        model = button.get_menu_model()
        assert model is not None
        first = model.get_item_link(0, Gio.MENU_LINK_SECTION)
        assert first is not None
        action = first.get_item_attribute_value(0, Gio.MENU_ATTRIBUTE_ACTION, None)
        assert action is not None
        assert action.get_string() == "app.open"
