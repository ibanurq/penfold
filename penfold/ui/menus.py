"""Menus shared by several parts of the interface."""

from gi.repository import Gio, Gtk

from penfold import config


def main_menu() -> Gio.MenuModel:
    """Return the main menu ☰."""
    builder = Gtk.Builder.new_from_resource(f"{config.RESOURCE_BASE_PATH}/ui/main_menu.ui")
    menu = builder.get_object("main_menu")
    assert isinstance(menu, Gio.MenuModel)
    return menu


def attach_main_menu(button: Gtk.MenuButton) -> None:
    """Give a button the main menu ☰."""
    button.set_menu_model(main_menu())
