"""The Preferences dialogue: annotations, documents, how the pages look in night mode and the history.

Each row is bound to its setting, so a change is kept as soon as it is made; there is nothing to accept or cancel.
"""

from collections.abc import Iterable
from enum import StrEnum
from gettext import gettext as _
from gettext import pgettext

from gi.repository import Adw, Gio, Gtk

from penfold import config
from penfold.document.annotations import DEFAULT_AUTHOR
from penfold.ui.dark_pages import IMAGES_KEY, PAGES_KEY, ImageLook, PageLook
from penfold.ui.recent_documents import REMEMBERED_DOCUMENTS_KEY, recent_documents

AUTHOR_NAME_KEY = "author-name"
SHOW_ANNOTATION_BAR_KEY = "show-annotation-bar"
RESPECT_PERMISSIONS_KEY = "respect-permissions"
RESPECT_INITIAL_VIEW_KEY = "respect-initial-view"
OPEN_IN_NEW_WINDOWS_KEY = "open-in-new-windows"
INVALIDATE_SIGNATURES_KEY = "allow-invalidating-signatures"
REMEMBER_POSITION_KEY = "remember-position"
OPEN_LAST_DOCUMENT_KEY = "open-last-document"

# The looks of the pages offered, in the order of their rows. Sepia is left out for now: it does not look well with the
# dark interface of night mode.
SHOWN_PAGE_LOOKS = (PageLook.BLACK, PageLook.DARK_GRAY)

# The answers of the question before clearing the history.
RESPONSE_CANCEL = "cancel"
RESPONSE_CLEAR = "clear"

# The author entry's icon: a pencil while it is empty, and a button that empties it once it has text.
EMPTY_AUTHOR_ICON = "document-edit-symbolic"
CLEAR_AUTHOR_ICON = "edit-clear-symbolic"


@Gtk.Template(resource_path=f"{config.RESOURCE_BASE_PATH}/ui/preferences_dialog.ui")
class PenfoldPreferencesDialog(Adw.PreferencesDialog):
    """Shows Penfold's preferences and keeps every change in its settings."""

    __gtype_name__ = "PenfoldPreferencesDialog"

    author_row: Adw.PreferencesRow = Gtk.Template.Child()
    author_entry: Gtk.Entry = Gtk.Template.Child()
    annotation_bar_row: Adw.SwitchRow = Gtk.Template.Child()
    permissions_row: Adw.SwitchRow = Gtk.Template.Child()
    initial_view_row: Adw.SwitchRow = Gtk.Template.Child()
    new_windows_row: Adw.SwitchRow = Gtk.Template.Child()
    invalidate_signatures_row: Adw.SwitchRow = Gtk.Template.Child()
    pages_row: Adw.ComboRow = Gtk.Template.Child()
    images_row: Adw.ComboRow = Gtk.Template.Child()
    history_group: Adw.PreferencesGroup = Gtk.Template.Child()
    documents_row: Adw.SpinRow = Gtk.Template.Child()
    position_row: Adw.SwitchRow = Gtk.Template.Child()
    last_document_row: Adw.SwitchRow = Gtk.Template.Child()
    clear_history_row: Adw.ButtonRow = Gtk.Template.Child()

    def __init__(self) -> None:
        """Create the dialogue showing the current settings."""
        super().__init__()
        # The hint is the name annotations really get when the entry is left empty.
        self.author_entry.set_placeholder_text(DEFAULT_AUTHOR)
        self.author_entry.connect("notify::text", self._on_author_changed)
        self.author_entry.connect("icon-press", self._on_author_icon_pressed)
        # The row takes the focus when the dialogue opens, so that the name is not selected to be typed over; a click
        # on its title, or Enter on it, puts the cursor in the entry.
        rows = self.author_row.get_parent()
        assert isinstance(rows, Gtk.ListBox)
        rows.connect("row-activated", self._on_row_activated)
        self._settings = Gio.Settings(schema_id=config.APP_ID)
        self._settings.bind(AUTHOR_NAME_KEY, self.author_entry, "text", Gio.SettingsBindFlags.DEFAULT)
        self._settings.bind(SHOW_ANNOTATION_BAR_KEY, self.annotation_bar_row, "active", Gio.SettingsBindFlags.DEFAULT)
        self._settings.bind(RESPECT_PERMISSIONS_KEY, self.permissions_row, "active", Gio.SettingsBindFlags.DEFAULT)
        self._settings.bind(RESPECT_INITIAL_VIEW_KEY, self.initial_view_row, "active", Gio.SettingsBindFlags.DEFAULT)
        self._settings.bind(OPEN_IN_NEW_WINDOWS_KEY, self.new_windows_row, "active", Gio.SettingsBindFlags.DEFAULT)
        self._settings.bind(
            INVALIDATE_SIGNATURES_KEY, self.invalidate_signatures_row, "active", Gio.SettingsBindFlags.DEFAULT
        )
        self._bind_choice(self.pages_row, PAGES_KEY, SHOWN_PAGE_LOOKS)
        self._bind_choice(self.images_row, IMAGES_KEY, ImageLook)
        self._history = recent_documents(self._settings)
        self._show_history_access()
        self._bind_history_option(self.position_row, REMEMBER_POSITION_KEY)
        self._bind_history_option(self.last_document_row, OPEN_LAST_DOCUMENT_KEY)
        # The history may change while the dialogue is open (lowering the number, another window): the button follows
        # its file.
        self._history_monitor = self._history.watch(self._show_clear_history)
        self.connect("closed", lambda _dialog: self._history_monitor.cancel())
        self.clear_history_row.connect("activated", self._on_clear_history_activated)
        self._show_clear_history()
        self._on_author_changed()

    def _bind_choice(self, row: Adw.ComboRow, key: str, choices: Iterable[StrEnum]) -> None:
        """Keep a drop-down list and a setting the same: its rows are the values of choices, in order."""
        values = [str(choice) for choice in choices]

        def show(*_args: object) -> None:
            row.set_selected(values.index(self._settings.get_string(key)))

        def keep(*_args: object) -> None:
            if self._settings.get_string(key) != values[row.get_selected()]:
                self._settings.set_string(key, values[row.get_selected()])

        show()
        self._settings.connect(f"changed::{key}", show)
        row.connect("notify::selected", keep)

    def _show_history_access(self) -> None:
        """Bind "Documents to Remember" to its setting; without access to the home folder, grey it out at 0 instead.

        Then the history cannot open the documents again after a restart, and the group says why. The setting keeps
        its value, for when the access comes back.
        """
        if self._history.reopens:
            self._settings.bind(REMEMBERED_DOCUMENTS_KEY, self.documents_row, "value", Gio.SettingsBindFlags.DEFAULT)
            return
        self.history_group.set_description(_("Penfold has no access to your home folder"))
        self.documents_row.set_value(0)
        self.documents_row.set_sensitive(False)

    def _bind_history_option(self, row: Adw.SwitchRow, key: str) -> None:
        """Keep a switch of the history and its setting the same, while there are documents to remember.

        With "Documents to Remember" at 0, or without access to the home folder, the switch is greyed out and shown
        off, as nothing is remembered, but its setting keeps its value: it shows again when the number goes up.
        """

        def show(*_args: object) -> None:
            remembering = self._history.reopens and self._settings.get_int(REMEMBERED_DOCUMENTS_KEY) > 0
            row.set_sensitive(remembering)  # First, so that keep() leaves the setting alone while it is greyed out.
            row.set_active(remembering and self._settings.get_boolean(key))

        def keep(*_args: object) -> None:
            if row.get_sensitive() and self._settings.get_boolean(key) != row.get_active():
                self._settings.set_boolean(key, row.get_active())

        show()
        self._settings.connect(f"changed::{key}", show)
        self._settings.connect(f"changed::{REMEMBERED_DOCUMENTS_KEY}", show)
        row.connect("notify::active", keep)

    def _show_clear_history(self) -> None:
        """Grey out "Clear History" while nothing is remembered (even without access to the home folder)."""
        self.clear_history_row.set_sensitive(self._history.remembers_anything())

    def _on_clear_history_activated(self, _row: Adw.ButtonRow) -> None:
        """Ask before clearing the history, as it cannot be undone."""
        dialog = Adw.AlertDialog(
            heading=_("Clear History?"),
            body=_("This cannot be undone"),
            close_response=RESPONSE_CANCEL,
            default_response=RESPONSE_CANCEL,
        )
        dialog.add_response(RESPONSE_CANCEL, _("_Cancel"))
        dialog.add_response(RESPONSE_CLEAR, pgettext("history", "_Clear"))
        dialog.set_response_appearance(RESPONSE_CLEAR, Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", self._on_clear_history_answered)
        dialog.present(self)

    def _on_clear_history_answered(self, dialog: Adw.AlertDialog, response: str) -> None:
        # Only the first answer counts: closing the dialogue afterwards could answer again.
        dialog.disconnect_by_func(self._on_clear_history_answered)
        if response == RESPONSE_CLEAR:
            self._history.clear()
            self._show_clear_history()

    def _on_author_changed(self, *_args: object) -> None:
        """Show the pencil while the author is empty, and the button that empties it otherwise."""
        has_text = bool(self.author_entry.get_text())
        position = Gtk.EntryIconPosition.SECONDARY
        self.author_entry.set_icon_from_icon_name(position, CLEAR_AUTHOR_ICON if has_text else EMPTY_AUTHOR_ICON)
        self.author_entry.set_icon_activatable(position, has_text)
        self.author_entry.set_icon_tooltip_text(position, _("Clear") if has_text else None)

    def _on_row_activated(self, _rows: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        if row is self.author_row:
            self.author_entry.grab_focus()

    def _on_author_icon_pressed(self, entry: Gtk.Entry, _position: Gtk.EntryIconPosition) -> None:
        """Empty the author when its clear button is pressed (the pencil is not a button)."""
        entry.set_text("")
