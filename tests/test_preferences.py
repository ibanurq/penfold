"""The Preferences dialogue: where it opens from, and every change kept at once."""

from collections.abc import Iterator
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw, Gio, Gtk

from penfold import config
from tests.gtk_helpers import process_pending_events, wait_until

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.preferences_dialog import PenfoldPreferencesDialog


@pytest.fixture
def settings() -> Iterator[Gio.Settings]:
    """Return Penfold's settings, put back to their defaults afterwards (they are shared by the whole session)."""
    penfold_settings = Gio.Settings(schema_id=config.APP_ID)
    yield penfold_settings
    for key in (
        "author-name",
        "show-annotation-bar",
        "respect-permissions",
        "remember-position",
        "remembered-documents",
        "dark-pages",
        "dark-images",
    ):
        penfold_settings.reset(key)


@pytest.fixture
def dialog(application: "PenfoldApplication") -> Iterator["PenfoldPreferencesDialog"]:
    """Open Preferences from the menu's action, over Penfold's window."""
    from penfold.ui.preferences_dialog import PenfoldPreferencesDialog

    application.activate()
    application.activate_action("preferences", None)
    process_pending_events()
    window = application.get_active_window()
    assert isinstance(window, Adw.ApplicationWindow)
    preferences = window.get_visible_dialog()
    assert isinstance(preferences, PenfoldPreferencesDialog)
    yield preferences
    preferences.force_close()


def test_preferences_open_with_ctrl_comma(application: "PenfoldApplication") -> None:
    assert application.get_accels_for_action("app.preferences") == ["<Control>comma"]


def main_menu_actions() -> list[str]:
    """The actions of the main menu ☰, in order."""
    from penfold.ui.menus import main_menu

    menu = main_menu()
    actions = []
    for section in range(menu.get_n_items()):
        items = menu.get_item_link(section, Gio.MENU_LINK_SECTION)
        assert items is not None
        for item in range(items.get_n_items()):
            action = items.get_item_attribute_value(item, "action")
            if action is not None:  # the style circles have none
                actions.append(action.get_string())
    return actions


def test_preferences_come_before_the_keyboard_shortcuts_in_the_main_menu() -> None:
    actions = main_menu_actions()
    assert actions[actions.index("app.preferences") + 1] == "app.shortcuts"


def test_donate_comes_just_before_about_which_is_last_in_the_main_menu() -> None:
    assert main_menu_actions()[-2:] == ["app.donate", "app.about"]  # Donate, then About


def test_the_keyboard_shortcuts_list_preferences(application: "PenfoldApplication") -> None:
    from penfold.ui.shortcuts_dialog import shortcut_groups

    annotations, general = shortcut_groups(application)[:2]
    # Annotations first: H, U and Esc.
    assert [shortcut.accelerator for shortcut in annotations.shortcuts] == ["h", "u", "Escape"]
    assert ("Open the preferences", "<Control>comma") in [
        (shortcut.description, shortcut.accelerator) for shortcut in general.shortcuts
    ]


def test_the_keyboard_shortcuts_have_every_group(application: "PenfoldApplication") -> None:
    from penfold.ui.shortcuts_dialog import shortcut_groups

    groups = {group.title: group.shortcuts for group in shortcut_groups(application)}
    # The groups of keys, the side panel's last.
    assert list(groups) == ["Annotations", "General", "Find", "View", "Moving around", "Side panel"]
    assert [shortcut.accelerator for shortcut in groups["Find"]] == [
        "<Control>f",
        "<Control>g",
        "<Shift><Control>g",
        "Escape",
    ]
    assert groups["View"][0].accelerator == "F9"
    assert [shortcut.accelerator for shortcut in groups["Side panel"]] == ["Delete", "F2", "Menu <Shift>F10", "Escape"]
    for shortcuts in groups.values():
        for shortcut in shortcuts:
            for accelerator in shortcut.accelerator.split():
                assert Gtk.accelerator_parse(accelerator)[0], accelerator  # Keys GTK can show.


def test_by_default_there_is_no_author_and_permissions_are_respected(
    dialog: "PenfoldPreferencesDialog", settings: Gio.Settings
) -> None:
    assert (settings.get_string("author-name"), settings.get_boolean("respect-permissions")) == ("", True)
    assert (dialog.author_entry.get_text(), dialog.permissions_row.get_active()) == ("", True)


def test_changes_are_kept_at_once(dialog: "PenfoldPreferencesDialog", settings: Gio.Settings) -> None:
    dialog.author_entry.set_text("Ana")
    dialog.permissions_row.set_active(False)
    assert (settings.get_string("author-name"), settings.get_boolean("respect-permissions")) == ("Ana", False)


def test_the_dialogue_shows_the_kept_settings(
    application: "PenfoldApplication",  # noqa: ARG001 (loads the interface files)
    settings: Gio.Settings,
) -> None:
    settings.set_string("author-name", "Ana")
    settings.set_boolean("respect-permissions", False)
    from penfold.ui.preferences_dialog import PenfoldPreferencesDialog

    dialog = PenfoldPreferencesDialog()
    assert (dialog.author_entry.get_text(), dialog.permissions_row.get_active()) == ("Ana", False)


def test_the_empty_author_hints_at_the_name_annotations_get(dialog: "PenfoldPreferencesDialog") -> None:
    from penfold.document.annotations import DEFAULT_AUTHOR

    assert dialog.author_entry.get_placeholder_text() == DEFAULT_AUTHOR


def test_the_author_row_keeps_its_title_small_on_top_and_gives_the_entry_the_focus_when_activated(
    dialog: "PenfoldPreferencesDialog",
) -> None:
    title = dialog.author_entry.get_prev_sibling()
    assert isinstance(title, Gtk.Label)
    assert (title.get_label(), title.has_css_class("author-title")) == ("Author", True)
    assert not dialog.author_entry.get_has_frame()
    # The row can take the focus, so the dialogue opens with it there, not with the name selected in the entry.
    assert dialog.author_row.get_focusable()

    def entry_has_focus() -> bool:
        focus = dialog.get_focus()  # the text inside the entry
        return focus is not None and focus.is_ancestor(dialog.author_entry)

    dialog.author_row.activate()
    wait_until(entry_has_focus)


def test_the_author_shows_a_pencil_while_empty_and_a_clear_button_once_written(
    dialog: "PenfoldPreferencesDialog",
    settings: Gio.Settings,  # noqa: ARG001 (puts the author back afterwards)
) -> None:
    entry, icon = dialog.author_entry, Gtk.EntryIconPosition.SECONDARY

    def shown() -> tuple[str | None, bool]:
        return entry.get_icon_name(icon), entry.get_icon_activatable(icon)

    assert shown() == ("document-edit-symbolic", False)
    entry.set_text("Ana")
    assert shown() == ("edit-clear-symbolic", True)


def test_the_clear_button_empties_the_author(dialog: "PenfoldPreferencesDialog", settings: Gio.Settings) -> None:
    dialog.author_entry.set_text("Ana")
    dialog.author_entry.emit("icon-press", Gtk.EntryIconPosition.SECONDARY)
    assert (settings.get_string("author-name"), dialog.author_entry.get_icon_name(Gtk.EntryIconPosition.SECONDARY)) == (
        "",
        "document-edit-symbolic",
    )


def test_the_permissions_option_has_no_explanation(dialog: "PenfoldPreferencesDialog") -> None:
    assert not dialog.permissions_row.get_subtitle()


def test_the_annotation_bar_option_is_off_by_default_and_kept_at_once(
    dialog: "PenfoldPreferencesDialog", settings: Gio.Settings
) -> None:
    assert dialog.annotation_bar_row.get_active() is False
    dialog.annotation_bar_row.set_active(True)
    assert settings.get_boolean("show-annotation-bar")


def test_remembering_the_position_is_on_by_default_and_kept_at_once(
    dialog: "PenfoldPreferencesDialog", settings: Gio.Settings
) -> None:
    assert dialog.position_row.get_active() is True
    dialog.position_row.set_active(False)
    assert settings.get_boolean("remember-position") is False


def test_the_last_document_option_follows_its_setting(
    dialog: "PenfoldPreferencesDialog",
    settings: Gio.Settings,  # noqa: ARG001 (puts it back afterwards)
) -> None:
    penfold_settings = Gio.Settings(schema_id=config.APP_ID)
    dialog.last_document_row.set_active(True)
    assert penfold_settings.get_boolean("open-last-document")
    dialog.last_document_row.set_active(False)  # Off, as in all tests (conftest).
    assert not penfold_settings.get_boolean("open-last-document")


def test_the_pages_in_night_mode_are_dark_gray_by_default_and_kept_at_once(
    dialog: "PenfoldPreferencesDialog", settings: Gio.Settings
) -> None:
    rows = dialog.pages_row.get_model()
    assert isinstance(rows, Gtk.StringList)
    assert [rows.get_string(row) for row in range(rows.get_n_items())] == ["Black", "Dark Gray", "Sepia"]
    assert rows.get_string(dialog.pages_row.get_selected()) == "Dark Gray"
    dialog.pages_row.set_selected(2)
    assert settings.get_string("dark-pages") == "sepia"
    settings.set_string("dark-pages", "black")  # From another window: the row follows.
    assert rows.get_string(dialog.pages_row.get_selected()) == "Black"


def test_the_images_in_night_mode_look_as_the_pages_by_default_and_are_kept_at_once(
    dialog: "PenfoldPreferencesDialog", settings: Gio.Settings
) -> None:
    rows = dialog.images_row.get_model()
    assert isinstance(rows, Gtk.StringList)
    assert [rows.get_string(row) for row in range(rows.get_n_items())] == ["Same as Pages", "Unchanged", "Dimmed"]
    assert rows.get_string(dialog.images_row.get_selected()) == "Same as Pages"
    dialog.images_row.set_selected(2)
    assert settings.get_string("dark-images") == "dimmed"
    settings.set_string("dark-images", "unchanged")  # From another window: the row follows.
    assert rows.get_string(dialog.images_row.get_selected()) == "Unchanged"


def test_the_night_mode_group_has_no_explanation(dialog: "PenfoldPreferencesDialog") -> None:
    group = dialog.pages_row.get_ancestor(Adw.PreferencesGroup)
    assert isinstance(group, Adw.PreferencesGroup)
    assert (group.get_title(), group.get_description()) == ("Night Mode", "")


def groups(dialog: "PenfoldPreferencesDialog") -> list[Adw.PreferencesGroup]:
    """The groups of the dialogue's page, in order (the dialogue has others of its own, for searching)."""
    found = []

    def walk(widget: Gtk.Widget) -> None:
        if isinstance(widget, Adw.PreferencesGroup):
            found.append(widget)
            return
        child = widget.get_first_child()
        while child is not None:
            walk(child)
            child = child.get_next_sibling()

    page = dialog.documents_row.get_ancestor(Adw.PreferencesPage)
    assert page is not None
    walk(page)
    return found


def test_the_history_comes_last_with_the_number_first(dialog: "PenfoldPreferencesDialog") -> None:
    assert [group.get_title() for group in groups(dialog)] == ["Annotations", "Documents", "Night Mode", "History"]
    rows = dialog.documents_row.get_parent()
    assert isinstance(rows, Gtk.ListBox)
    assert [rows.get_row_at_index(index) for index in range(3)] == [
        dialog.documents_row,
        dialog.position_row,
        dialog.last_document_row,
    ]
    assert dialog.permissions_row.get_next_sibling() is None  # Alone in Documents, for now.


def test_ten_documents_are_remembered_by_default_from_zero_to_twenty(
    dialog: "PenfoldPreferencesDialog", settings: Gio.Settings
) -> None:
    row = dialog.documents_row
    adjustment = row.get_adjustment()
    assert (row.get_value(), adjustment.get_lower(), adjustment.get_upper()) == (10, 0, 20)
    assert (row.get_title(), row.get_subtitle()) == ("Documents to Remember", "Set to 0 to remember none")
    row.set_value(3)
    assert settings.get_int("remembered-documents") == 3
    settings.set_int("remembered-documents", 15)  # From another window: the row follows.
    assert row.get_value() == 15


def history_options(dialog: "PenfoldPreferencesDialog") -> list[tuple[bool, bool]]:
    """Whether each option under the number can be used, and whether it is shown on."""
    return [(row.get_sensitive(), row.get_active()) for row in (dialog.position_row, dialog.last_document_row)]


def test_with_zero_documents_the_options_under_the_number_are_greyed_out_and_off(
    dialog: "PenfoldPreferencesDialog", settings: Gio.Settings
) -> None:
    settings.set_boolean("open-last-document", True)
    assert history_options(dialog) == [(True, True), (True, True)]
    dialog.documents_row.set_value(0)
    assert history_options(dialog) == [(False, False), (False, False)]
    # Their settings keep their values, and show again when the number goes up.
    assert (settings.get_boolean("remember-position"), settings.get_boolean("open-last-document")) == (True, True)
    dialog.documents_row.set_value(1)
    assert history_options(dialog) == [(True, True), (True, True)]
    settings.set_boolean("open-last-document", False)  # Off, as in all tests (conftest).
