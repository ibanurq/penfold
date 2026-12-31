"""The Preferences dialogue: where it opens from, and every change kept at once."""

from collections.abc import Iterator
from pathlib import Path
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
        "respect-initial-view",
        "open-in-new-windows",
        "allow-invalidating-signatures",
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


@pytest.fixture
def main_menu_actions(application: "PenfoldApplication") -> list[str]:  # noqa: ARG001 (it loads the interface files)
    """The actions of the main menu ☰, in order: read from the interface files, which the application loads."""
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


def test_preferences_come_before_the_keyboard_shortcuts_in_the_main_menu(main_menu_actions: list[str]) -> None:
    assert main_menu_actions[main_menu_actions.index("app.preferences") + 1] == "app.shortcuts"


def test_donate_comes_just_before_about_which_is_last_in_the_main_menu(main_menu_actions: list[str]) -> None:
    assert main_menu_actions[-2:] == ["app.donate", "app.about"]  # Donate, then About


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
    # Sepia is left out for now: it does not look well with the dark interface.
    assert [rows.get_string(row) for row in range(rows.get_n_items())] == ["Black", "Dark Gray"]
    assert rows.get_string(dialog.pages_row.get_selected()) == "Dark Gray"
    dialog.pages_row.set_selected(0)
    assert settings.get_string("dark-pages") == "black"
    settings.set_string("dark-pages", "dark-gray")  # From another window: the row follows.
    assert rows.get_string(dialog.pages_row.get_selected()) == "Dark Gray"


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
    titles = [group.get_title() for group in groups(dialog)]
    assert titles == ["Annotations", "Documents", "Night Mode", "History", ""]  # Then Clear History, apart.
    rows = dialog.documents_row.get_parent()
    assert isinstance(rows, Gtk.ListBox)
    assert [rows.get_row_at_index(index) for index in range(3)] == [
        dialog.documents_row,
        dialog.position_row,
        dialog.last_document_row,
    ]
    assert dialog.invalidate_signatures_row.get_next_sibling() is None  # The last one of Documents.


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


@pytest.fixture
def forgotten(history_file: Path) -> Iterator[Path]:
    """Remember nothing (asked for before the dialogue, before Preferences open), and nothing afterwards either."""
    history_file.unlink(missing_ok=True)
    yield history_file
    history_file.unlink(missing_ok=True)


@pytest.fixture
def remembered(history_file: Path) -> Iterator[Path]:
    """Remember one document (asked for before the dialogue, before Preferences open); nothing is remembered after."""
    from penfold.ui.recent_documents import recent_documents

    history_file.unlink(missing_ok=True)
    recent_documents(Gio.Settings(schema_id=config.APP_ID)).remember(Path("/report.pdf"))
    yield history_file
    history_file.unlink(missing_ok=True)


def test_clear_history_is_greyed_out_while_nothing_is_remembered(
    forgotten: Path,  # noqa: ARG001
    dialog: "PenfoldPreferencesDialog",
) -> None:
    row = dialog.clear_history_row
    assert (row.get_title(), row.has_css_class("destructive-action"), row.get_sensitive()) == (
        "Clear History",
        True,
        False,
    )


def test_clear_history_follows_the_history_while_the_dialogue_is_open(
    forgotten: Path,  # noqa: ARG001
    dialog: "PenfoldPreferencesDialog",
    settings: Gio.Settings,
) -> None:
    from penfold.ui.recent_documents import recent_documents

    assert not dialog.clear_history_row.get_sensitive()
    recent_documents(settings).remember(Path("/report.pdf"))  # From another window.
    wait_until(dialog.clear_history_row.get_sensitive)
    dialog.documents_row.set_value(0)  # Forgets every document at once.
    wait_until(lambda: not dialog.clear_history_row.get_sensitive())
    settings.reset("remembered-documents")


def clear_history_question(dialog: "PenfoldPreferencesDialog") -> Adw.AlertDialog:
    """Press Clear History and return the question it asks."""
    dialog.clear_history_row.emit("activated")
    process_pending_events()
    window = dialog.get_root()
    assert isinstance(window, Adw.ApplicationWindow)
    question = window.get_visible_dialog()
    assert isinstance(question, Adw.AlertDialog)
    return question


def test_clear_history_asks_first(remembered: Path, dialog: "PenfoldPreferencesDialog") -> None:
    question = clear_history_question(dialog)
    responses = [question.get_response_label(response) for response in ("cancel", "clear")]
    assert (question.get_heading(), question.get_body(), responses) == (
        "Clear History?",
        "This cannot be undone",
        ["_Cancel", "_Clear"],
    )
    assert question.get_response_appearance("clear") == Adw.ResponseAppearance.DESTRUCTIVE
    assert (question.get_default_response(), question.get_close_response()) == ("cancel", "cancel")
    question.emit("response", "cancel")
    question.force_close()
    assert remembered.exists()
    assert dialog.clear_history_row.get_sensitive()


def test_clear_history_forgets_every_document_and_greys_out(
    remembered: Path, dialog: "PenfoldPreferencesDialog"
) -> None:
    question = clear_history_question(dialog)
    question.emit("response", "clear")
    question.force_close()
    assert not remembered.exists()
    assert not dialog.clear_history_row.get_sensitive()


def test_respect_initial_view_is_off_and_just_under_respect_permissions(
    dialog: "PenfoldPreferencesDialog", settings: Gio.Settings
) -> None:
    assert (settings.get_boolean("respect-initial-view"), dialog.initial_view_row.get_active()) == (False, False)
    assert dialog.permissions_row.get_next_sibling() is dialog.initial_view_row
    assert dialog.initial_view_row.get_title() == "Respect Initial View"
    assert not dialog.initial_view_row.get_subtitle()
    dialog.initial_view_row.set_active(True)
    assert settings.get_boolean("respect-initial-view")


def test_open_documents_in_new_windows_is_off_and_just_under_respect_initial_view(
    dialog: "PenfoldPreferencesDialog", settings: Gio.Settings
) -> None:
    assert (settings.get_boolean("open-in-new-windows"), dialog.new_windows_row.get_active()) == (False, False)
    assert dialog.initial_view_row.get_next_sibling() is dialog.new_windows_row
    assert dialog.new_windows_row.get_title() == "Open Them in New Windows"
    dialog.new_windows_row.set_active(True)
    assert settings.get_boolean("open-in-new-windows")


def test_changes_that_invalidate_signatures_are_not_allowed_and_it_says_what_they_are(
    dialog: "PenfoldPreferencesDialog", settings: Gio.Settings
) -> None:
    row = dialog.invalidate_signatures_row
    assert (settings.get_boolean("allow-invalidating-signatures"), row.get_active()) == (False, False)
    assert dialog.new_windows_row.get_next_sibling() is row
    assert row.get_title() == "Allow Changes That Invalidate the Digital Signature"
    assert (row.get_subtitle() or "").split("\n") == [
        "Add bookmarks and/or annotate even if the signature does not allow it.",
        "The signed file can be recovered from the signatures panel.",
    ]
    row.set_active(True)
    assert settings.get_boolean("allow-invalidating-signatures")
