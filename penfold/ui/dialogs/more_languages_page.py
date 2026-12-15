"""The "More Languages" page of the "Recognize Text" dialogue: the languages downloaded and those to download.

"Downloaded" has English and Spanish, which Penfold includes ("Included"; with the size of the file for high accuracy,
and a bin to remove it, if downloaded), and the languages downloaded, with what they take and a bin. "Available" has the
others, with the size of their file and a button to download it; while it downloads, a bar and a button to cancel; if
it fails, why, in red, and the button again. The search above shows only the languages whose names have what is
written, accents and case aside. Without permission to connect to the internet, the languages available are greyed
out and a line says why.

A download that starts, fails or is cancelled leaves the list where it was, and the focus in its row (on the button
that took the place of the one pressed); a language that changes group moves alone, and the focus goes to the row that
takes its place. Rebuilding the lists, the focus fell on a whole list and the page scrolled away from the row.
"""

import logging
from collections.abc import Callable
from gettext import gettext as _
from gettext import ngettext
from typing import ClassVar

from gi.repository import Adw, GLib, GObject, Gtk

from penfold import config
from penfold.document.names import plain
from penfold.recognition.models import BUILT_IN, Accuracy, Models, languages, model_file
from penfold.ui.language_downloads import LanguageDownloads
from penfold.ui.languages import recognized_language_name

logger = logging.getLogger(__name__)

DOWNLOAD_ICON = "folder-download-symbolic"
REMOVE_ICON = "user-trash-symbolic"
CANCEL_ICON = "window-close-symbolic"
FAILED = "download-failed"
NOTHING_FOUND = "nothing-found"
LANGUAGES = "languages"


def _button(icon: str, tooltip: str, clicked: Callable[[], None]) -> Gtk.Button:
    """A round flat button with an icon, its tooltip as its name for screen readers."""
    button = Gtk.Button(icon_name=icon, tooltip_text=tooltip, valign=Gtk.Align.CENTER)
    button.add_css_class("flat")
    button.add_css_class("circular")
    button.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
    button.connect("clicked", lambda _button: clicked())
    return button


class _LanguageRow(Adw.ActionRow):
    """A language in the page: its name, what its files take, and its buttons, shown as it is now."""

    def __init__(self, page: "PenfoldMoreLanguagesPage", language: str) -> None:
        """Make the row of a language; its buttons act through the page."""
        super().__init__(title=recognized_language_name(language))
        self.language = language
        self.sort_key = plain(self.get_title())
        self.download_button = _button(DOWNLOAD_ICON, _("Download"), lambda: page.download(language))
        self.progress_bar = Gtk.ProgressBar(valign=Gtk.Align.CENTER, width_request=150)
        self.cancel_button = _button(CANCEL_ICON, _("Cancel Download"), lambda: page.cancel(language))
        self.remove_button = _button(REMOVE_ICON, _("Remove"), lambda: page.remove(language))
        for suffix in (self.progress_bar, self.cancel_button, self.download_button, self.remove_button):
            self.add_suffix(suffix)

    def display(self, subtitle: str, buttons: tuple[Gtk.Widget, ...], *, failed: bool = False) -> None:
        """Show a subtitle (in red if the download failed) and these of the row's buttons and bar.

        If a button of the row that goes had the focus, the one shown in its place takes it (or the row, if none).
        """
        root = self.get_root()
        focus = root.get_focus() if root is not None else None
        self.set_subtitle(subtitle)
        for suffix in (self.progress_bar, self.cancel_button, self.download_button, self.remove_button):
            suffix.set_visible(suffix in buttons)
        if failed:
            self.add_css_class(FAILED)
        else:
            self.remove_css_class(FAILED)
        if focus in (self.cancel_button, self.download_button, self.remove_button) and not focus.get_visible():
            shown = [button for button in buttons if isinstance(button, Gtk.Button)]
            (shown[0] if shown else self).grab_focus()

    def has_focus_within(self) -> bool:
        """Whether the row or one of its buttons has the focus."""
        root = self.get_root()
        focus = root.get_focus() if root is not None else None
        return focus is not None and (focus is self or focus.is_ancestor(self))


@Gtk.Template(resource_path=f"{config.RESOURCE_BASE_PATH}/ui/dialogs/more_languages_page.ui")
class PenfoldMoreLanguagesPage(Adw.NavigationPage):
    """The languages downloaded and those that can be downloaded.

    "languages-changed" is emitted when a language is downloaded or removed.
    """

    __gtype_name__ = "PenfoldMoreLanguagesPage"
    __gsignals__: ClassVar = {"languages-changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    search_entry: Gtk.SearchEntry = Gtk.Template.Child()
    views: Gtk.Stack = Gtk.Template.Child()
    downloaded_group: Adw.PreferencesGroup = Gtk.Template.Child()
    available_group: Adw.PreferencesGroup = Gtk.Template.Child()
    downloaded_list: Gtk.ListBox = Gtk.Template.Child()
    available_list: Gtk.ListBox = Gtk.Template.Child()

    def __init__(self, models: Models, downloads: LanguageDownloads, *, can_download: bool = True) -> None:
        """Show the languages of these models, downloading them with these downloads (if Penfold may connect)."""
        super().__init__()
        self._models = models
        self._downloads = downloads
        self._can_download = can_download
        self._rows = sorted((_LanguageRow(self, language) for language in languages()), key=lambda row: row.sort_key)
        self._group_of = {self.downloaded_list: self.downloaded_group, self.available_list: self.available_group}
        for listed in self._group_of:
            listed.set_sort_func(_by_name)
        self._placed: dict[str, Gtk.ListBox] = {}
        self._place_rows()
        self._downloads.connect("changed", self._on_download_changed)

    def download(self, language: str) -> None:
        """Download a language, for normal accuracy."""
        self._downloads.start(language, Accuracy.NORMAL)

    def cancel(self, language: str) -> None:
        """Stop downloading a language."""
        self._downloads.cancel(language, Accuracy.NORMAL)

    def remove(self, language: str) -> None:
        """Remove what was downloaded for a language: its two files, or the high accuracy one if Penfold includes it."""
        try:
            self._models.remove(language, Accuracy.HIGH if language in BUILT_IN else None)
        except OSError:
            logger.warning("Could not remove the files of %s", language, exc_info=True)
        self._place_rows()
        self.emit("languages-changed")

    def _on_download_changed(self, _downloads: LanguageDownloads, language: str, accuracy: str) -> None:
        if accuracy != Accuracy.NORMAL.value:
            self._show_row(self._row(language))  # the file for high accuracy of a language Penfold includes
            return
        if self._downloads.progress(language, Accuracy.NORMAL) is not None:
            self._show_row(self._row(language))  # how far it went
            return
        # It ended, failed or was cancelled.
        self._place_rows()
        if self._models.has(language, Accuracy.NORMAL):
            self.emit("languages-changed")

    def _row(self, language: str) -> _LanguageRow:
        return next(row for row in self._rows if row.language == language)

    def _place_rows(self) -> None:
        """Put each row, as it is now, in its group (downloaded or available); only those that change group move."""
        for row in self._rows:
            listed = self.downloaded_list if self._models.has(row.language, Accuracy.NORMAL) else self.available_list
            placed = self._placed.get(row.language)
            if placed is not listed:
                if placed is not None:
                    if row.has_focus_within():
                        self._focus_neighbour(row, placed)
                    placed.remove(row)
                listed.append(row)  # in its place, by the sort function
                self._placed[row.language] = listed
            self._show_row(row)
        self._filter()

    def _focus_neighbour(self, row: _LanguageRow, listed: Gtk.ListBox) -> None:
        """Give the focus to the row shown after this one in its list (or before it), which takes its place."""
        for step in (1, -1):
            index = row.get_index() + step
            neighbour = listed.get_row_at_index(index)
            while neighbour is not None and not neighbour.get_visible():  # left out by the search
                index += step
                neighbour = listed.get_row_at_index(index)
            if neighbour is not None:
                neighbour.grab_focus()
                return
        self.search_entry.grab_focus()  # the list is left empty

    def _show_row(self, row: _LanguageRow) -> None:
        language = row.language
        if self._models.has(language, Accuracy.NORMAL):
            self._show_downloaded(row)
            return
        progress = self._downloads.progress(language, Accuracy.NORMAL)
        size = GLib.format_size(model_file(language, Accuracy.NORMAL).size)
        if progress is not None:
            received, total = progress
            row.progress_bar.set_fraction(received / total if total else 0.0)
            row.display(size, (row.progress_bar, row.cancel_button))
        elif self._downloads.failed(language, Accuracy.NORMAL):
            row.display(_("Could not download. Check the internet connection."), (row.download_button,), failed=True)
        else:
            row.display(size, (row.download_button,))
        row.set_sensitive(self._can_download)

    def _show_downloaded(self, row: _LanguageRow) -> None:
        row.set_sensitive(True)
        taken = self._models.downloaded(row.language)
        if row.language not in BUILT_IN:
            row.display(GLib.format_size(taken), (row.remove_button,))
        elif taken:
            # Translators: a language Penfold includes, with the file for high accuracy downloaded and its size.
            included = _("Included · High accuracy, {size}").format(size=GLib.format_size(taken))
            row.display(included, (row.remove_button,))
        else:
            row.display(_("Included"), ())

    def _filter(self) -> None:
        """Show only the languages whose names have what is searched, and how many of those available there are."""
        searched = plain(self.search_entry.get_text().strip())
        shown = dict.fromkeys((self.downloaded_group, self.available_group), 0)
        for row in self._rows:
            visible = searched in row.sort_key
            row.set_visible(visible)
            shown[self._group_of[self._placed[row.language]]] += visible
        for group, count in shown.items():
            group.set_visible(count > 0)
        available = shown[self.available_group]
        if self._can_download:
            description = ngettext("{count} language.", "{count} languages.", available).format(count=available)
        else:
            description = _("Penfold does not have permission to connect to the internet.")
        self.available_group.set_description(description)
        self.views.set_visible_child_name(LANGUAGES if any(shown.values()) else NOTHING_FOUND)

    @Gtk.Template.Callback()
    def _on_search_changed(self, _entry: Gtk.SearchEntry) -> None:
        self._filter()


def _by_name(first: Gtk.ListBoxRow, second: Gtk.ListBoxRow) -> int:
    """The order of two rows of a list: alphabetical, accents and case aside."""
    assert isinstance(first, _LanguageRow)
    assert isinstance(second, _LanguageRow)
    return (first.sort_key > second.sort_key) - (first.sort_key < second.sort_key)
