"""The "Recognize Text" dialogue: which pages and in what language; then, while they are read, how far it went.

Opened from the document menu, it starts with the whole document and a line saying the pages can be chosen in the
thumbnails; opened from the thumbnails, with the pages selected written as a list, as Extract Pages does. A list that
cannot be read is explained under it, and the dialogue stays open until the list is right. The button beside the
language opens "More Languages" over the options (more_languages_page.py); the languages downloaded there can be chosen
at once.

While the pages are read it shows the page being read, a bar and Cancel (Esc cancels too). Whoever reads them closes it
(finish) once they are read or the reading stopped.
"""

from dataclasses import dataclass
from gettext import gettext as _
from typing import ClassVar

from gi.repository import Adw, GObject, Gtk

from penfold import config
from penfold.document.extracting import PageRangeError, format_page_ranges, parse_page_ranges
from penfold.document.names import plain
from penfold.recognition.models import Models
from penfold.ui.dialogs.extract_pages_dialog import describe
from penfold.ui.dialogs.more_languages_page import PenfoldMoreLanguagesPage
from penfold.ui.language_downloads import LanguageDownloads
from penfold.ui.languages import recognized_language_name

PROGRESS = "progress"
# The size of the dialogue while it shows "More Languages", whatever is found: as wide as the options, and tall enough
# for a good part of the list (less if the window is smaller).
LANGUAGES_WIDTH = 440
LANGUAGES_HEIGHT = 640


@dataclass(frozen=True)
class TextToRecognize:
    """What the user chose: the positions of the pages, and the language of their text (Tesseract's code, "spa")."""

    positions: list[int]
    language: str


@Gtk.Template(resource_path=f"{config.RESOURCE_BASE_PATH}/ui/dialogs/recognize_text_dialog.ui")
class PenfoldRecognizeTextDialog(Adw.Dialog):
    """Asks which pages to recognize and in what language, then shows the progress.

    "recognize-requested" is emitted with a TextToRecognize; "cancel-requested", when the reading is to stop.
    """

    __gtype_name__ = "PenfoldRecognizeTextDialog"
    __gsignals__: ClassVar = {
        "recognize-requested": (GObject.SignalFlags.RUN_FIRST, None, (GObject.TYPE_PYOBJECT,)),
        "cancel-requested": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    views: Gtk.Stack = Gtk.Template.Child()
    navigation: Adw.NavigationView = Gtk.Template.Child()
    whole_check: Gtk.CheckButton = Gtk.Template.Child()
    pages_check: Gtk.CheckButton = Gtk.Template.Child()
    pages_entry: Gtk.Entry = Gtk.Template.Child()
    thumbnails_note: Gtk.Label = Gtk.Template.Child()
    positions_note: Gtk.Label = Gtk.Template.Child()
    error_label: Gtk.Label = Gtk.Template.Child()
    language_row: Adw.ComboRow = Gtk.Template.Child()
    page_label: Gtk.Label = Gtk.Template.Child()
    progress_bar: Gtk.ProgressBar = Gtk.Template.Child()
    cancel_button: Gtk.Button = Gtk.Template.Child()
    recognize_button: Gtk.Button = Gtk.Template.Child()

    def __init__(  # noqa: PLR0913 (what the document has, and the languages)
        self,
        page_count: int,
        selected_pages: list[int] | None,
        models: Models,
        downloads: LanguageDownloads,
        language: str,
        *,
        has_page_labels: bool = False,
    ) -> None:
        """Prepare the dialogue for a document of page_count pages.

        Args:
            page_count: how many pages the document has.
            selected_pages: the pages selected in the thumbnails (positions from 0), to start with them; None when
                opened from the document menu, to start with the whole document.
            models: the files of the languages; those it can read can be chosen, by their names in alphabetical order.
            downloads: to download more of them.
            language: the one chosen at first (one that can be read), also when the one chosen is removed.
            has_page_labels: whether the PDF has page labels, so a line says the numbers are positions.
        """
        super().__init__()
        self._page_count = page_count
        self._models = models
        self._downloads = downloads
        self._first_language = language
        self._languages: list[str] = []
        self._show_languages(language)
        self._more_languages: PenfoldMoreLanguagesPage | None = None
        self.thumbnails_note.set_visible(selected_pages is None)
        self.positions_note.set_visible(has_page_labels)
        if selected_pages is not None:
            self.pages_entry.set_text(format_page_ranges(selected_pages))
            self.pages_check.set_active(True)
        self._cancelling = False

    def request(self) -> TextToRecognize:
        """What is chosen now.

        Raises:
            PageRangeError: the list of pages cannot be read.
        """
        if self.whole_check.get_active():
            positions = list(range(self._page_count))
        else:
            positions = parse_page_ranges(self.pages_entry.get_text(), self._page_count)
        return TextToRecognize(positions, self._languages[self.language_row.get_selected()])

    def _show_languages(self, chosen: str) -> None:
        """List the languages that can be read now, with one chosen: this one, if it can still be read."""
        readable = self._models.readable()
        self._languages = sorted(readable, key=lambda code: plain(recognized_language_name(code)))
        self.language_row.set_model(Gtk.StringList.new([recognized_language_name(code) for code in self._languages]))
        for language in (chosen, self._first_language):
            if language in self._languages:
                self.language_row.set_selected(self._languages.index(language))
                return

    def _on_languages_changed(self, _page: PenfoldMoreLanguagesPage) -> None:
        self._show_languages(self._languages[self.language_row.get_selected()])

    def show_progress(self, number: int, count: int) -> None:
        """Show the progress view, with the page being read (from 1) of how many are read."""
        self.views.set_visible_child_name(PROGRESS)
        self.page_label.set_label(_("Page {number} of {count}").format(number=number, count=count))
        self.progress_bar.set_fraction((number - 1) / count)

    def finish(self) -> None:
        """Close the dialogue: the pages are read, or the reading stopped."""
        self.force_close()

    def _show_error(self, message: str) -> None:
        self.error_label.set_label(message)
        self.error_label.set_visible(True)
        self.pages_entry.add_css_class("error")

    def _cancel_reading(self) -> None:
        """Ask to stop reading, once."""
        if not self._cancelling:
            self._cancelling = True
            self.cancel_button.set_sensitive(False)
            self.emit("cancel-requested")

    @Gtk.Template.Callback()
    def _on_choice_toggled(self, _button: Gtk.CheckButton) -> None:
        self.pages_entry.set_sensitive(self.pages_check.get_active())
        self._on_pages_changed(self.pages_entry)

    @Gtk.Template.Callback()
    def _on_pages_changed(self, _entry: Gtk.Entry) -> None:
        self.error_label.set_visible(False)
        self.pages_entry.remove_css_class("error")

    @Gtk.Template.Callback()
    def _on_cancel_clicked(self, _button: Gtk.Button) -> None:
        # While reading, the dialogue cannot close: closing it asks to cancel (close-attempt).
        self.close()

    @Gtk.Template.Callback()
    def _on_close_attempt(self, _dialog: Adw.Dialog) -> None:
        self._cancel_reading()

    @Gtk.Template.Callback()
    def _on_more_languages_clicked(self, _button: Gtk.Button) -> None:
        if self._more_languages is None:
            self._more_languages = PenfoldMoreLanguagesPage(self._models, self._downloads)
            self._more_languages.connect("languages-changed", self._on_languages_changed)
            self._more_languages.connect("hidden", self._on_languages_hidden)
        # A size of its own: following the list, it would grow and shrink with every letter searched.
        self.set_content_width(LANGUAGES_WIDTH)
        self.set_content_height(LANGUAGES_HEIGHT)
        self.set_follows_content_size(False)
        self.navigation.push(self._more_languages)

    def _on_languages_hidden(self, _page: PenfoldMoreLanguagesPage) -> None:
        """Back to the options: the dialogue follows their size again."""
        self.set_follows_content_size(True)

    @Gtk.Template.Callback()
    def _on_recognize_clicked(self, _button: Gtk.Button) -> None:
        try:
            request = self.request()
        except PageRangeError as error:
            self._show_error(describe(error))
            return
        # From now on it is reading: Recognize cannot be pressed again, and Esc and Cancel ask to stop (even before the
        # progress is shown, while the pages with text are looked for).
        self.recognize_button.set_sensitive(False)
        self.set_can_close(False)
        self.emit("recognize-requested", request)
