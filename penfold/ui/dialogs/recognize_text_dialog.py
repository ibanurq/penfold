"""The "Recognize Text" dialogue: which pages, in what language and how accurately; then, while read, how far it went.

Opened from the document menu, it starts with the whole document and a line saying the pages can be chosen in the
thumbnails; opened from the thumbnails, with the pages selected written as a list, as Extract Pages does. A list that
cannot be read is explained under it, and the dialogue stays open until the list is right. The button beside the
language opens "More Languages" over the options (more_languages_page.py); the languages downloaded there can be chosen
at once.

"Normal" accuracy reads with the files Penfold has or downloaded there; "High", with a file of its own for each
language, downloaded when "Recognize" is pressed if it is not yet (a blue line under the group says so, with its size).
That download is shown first in the progress view, with how much came, and Cancel (or Esc) stops it and closes the
dialogue, recognizing nothing; if it fails, the options come back with the error under the group. Without permission
to connect (only in the Flatpak), "High" is greyed out for the languages without its file, and a line says why; "More
Languages" greys out those available.

While the pages are read it shows the page being read, a bar and Cancel (Esc cancels too). Whoever reads them closes it
(finish) once they are read or the reading stopped.
"""

from dataclasses import dataclass
from gettext import gettext as _
from typing import ClassVar

from gi.repository import Adw, GLib, GObject, Gtk

from penfold import config
from penfold.document.extracting import PageRangeError, format_page_ranges, parse_page_ranges
from penfold.document.names import plain
from penfold.recognition.models import Accuracy, Models, model_file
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
    """What the user chose: the positions of the pages, the language of their text and how accurately to read it.

    The language is Tesseract's code ("spa"); the file for that accuracy is there.
    """

    positions: list[int]
    language: str
    accuracy: Accuracy = Accuracy.NORMAL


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
    normal_check: Gtk.CheckButton = Gtk.Template.Child()
    high_check: Gtk.CheckButton = Gtk.Template.Child()
    high_row: Adw.ActionRow = Gtk.Template.Child()
    download_note: Gtk.Label = Gtk.Template.Child()
    permission_note: Gtk.Label = Gtk.Template.Child()
    accuracy_error: Gtk.Label = Gtk.Template.Child()
    page_label: Gtk.Label = Gtk.Template.Child()
    progress_bar: Gtk.ProgressBar = Gtk.Template.Child()
    size_label: Gtk.Label = Gtk.Template.Child()
    kept_note: Gtk.Label = Gtk.Template.Child()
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
        can_download: bool = True,
    ) -> None:
        """Prepare the dialogue for a document of page_count pages.

        Args:
            page_count: how many pages the document has.
            selected_pages: the pages selected in the thumbnails (positions from 0), to start with them; None when
                opened from the document menu, to start with the whole document.
            models: the files of the languages; those it can read can be chosen, by their names in alphabetical order.
            downloads: to download more of them, and the file for high accuracy.
            language: the one chosen at first (one that can be read), also when the one chosen is removed.
            has_page_labels: whether the PDF has page labels, so a line says the numbers are positions.
            can_download: whether Penfold may connect to the internet.
        """
        super().__init__()
        self._page_count = page_count
        self._models = models
        self._downloads = downloads
        self._first_language = language
        self._can_download = can_download
        self._languages: list[str] = []
        self._show_languages(language)
        self._more_languages: PenfoldMoreLanguagesPage | None = None
        # What is asked while the file for high accuracy is downloaded, to recognize once it is.
        self._waiting: TextToRecognize | None = None
        self._downloads.connect("changed", self._on_download_changed)
        self.language_row.connect("notify::selected", lambda _row, _value: self._hide_accuracy_error())
        self._show_accuracy()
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
        accuracy = Accuracy.HIGH if self.high_check.get_active() else Accuracy.NORMAL
        return TextToRecognize(positions, self._language(), accuracy)

    def _language(self) -> str:
        return self._languages[self.language_row.get_selected()]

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
        self._show_languages(self._language())
        self._show_accuracy()  # its file for high accuracy may have been removed

    def _show_accuracy(self) -> None:
        """Say, under the group, if the file for high accuracy is to be downloaded, and how big it is."""
        language = self._language()
        has_file = self._models.has(language, Accuracy.HIGH)
        high_possible = has_file or self._can_download
        self.high_row.set_sensitive(high_possible)
        self.permission_note.set_visible(not high_possible)
        if not high_possible and self.high_check.get_active():
            self.normal_check.set_active(True)  # which shows it again
            return
        to_download = self.high_check.get_active() and not has_file
        if self.accuracy_error.get_visible():
            to_download = False  # the error says it instead, until something changes
        if to_download:
            size = GLib.format_size(model_file(language, Accuracy.HIGH).size)
            # Translators: under "High" accuracy, when the file it needs for the language is not downloaded yet.
            note = _("The file needed will be downloaded when recognition starts ({size}).").format(size=size)
            self.download_note.set_label(note)
        self.download_note.set_visible(to_download)

    def show_progress(self, number: int, count: int) -> None:
        """Show the progress view, with the page being read (from 1) of how many are read."""
        self.views.set_visible_child_name(PROGRESS)
        self.page_label.set_label(_("Page {number} of {count}").format(number=number, count=count))
        self.progress_bar.set_fraction((number - 1) / count)
        self.size_label.set_visible(False)
        self.kept_note.set_visible(True)

    def _show_download(self, received: int, size: int) -> None:
        """Show the progress view with the download of the file for high accuracy: how much came of how much."""
        self.views.set_visible_child_name(PROGRESS)
        self.page_label.set_label(_("Downloading the file needed"))
        self.progress_bar.set_fraction(received / size if size else 0.0)
        self.size_label.set_label(_received_of(received, size))
        self.size_label.set_visible(True)
        self.kept_note.set_visible(False)  # nothing is recognized yet, nothing is kept

    def show_done(self) -> None:
        """Show the bar full: every page is read, and there is nothing left to cancel."""
        self.progress_bar.set_fraction(1.0)
        self._cancelling = True  # Cancel and Esc do nothing now
        self.cancel_button.set_sensitive(False)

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
        if self._waiting is not None:
            # Downloading the file for high accuracy: stop, and recognize nothing.
            waiting, self._waiting = self._waiting, None
            self._downloads.cancel(waiting.language, waiting.accuracy)
            self.force_close()
            return
        self._cancel_reading()

    @Gtk.Template.Callback()
    def _on_accuracy_toggled(self, _button: Gtk.CheckButton) -> None:
        self._hide_accuracy_error()

    def _hide_accuracy_error(self) -> None:
        self.accuracy_error.set_visible(False)
        self._show_accuracy()

    def _on_download_changed(self, _downloads: LanguageDownloads, language: str, accuracy: str) -> None:
        waiting = self._waiting
        if waiting is None or (language, accuracy) != (waiting.language, waiting.accuracy.value):
            return
        progress = self._downloads.progress(waiting.language, waiting.accuracy)
        if progress is not None:
            self._show_download(*progress)
            return
        self._waiting = None
        if self._models.has(waiting.language, waiting.accuracy):
            self.emit("recognize-requested", waiting)
        elif self._downloads.failed(waiting.language, waiting.accuracy):
            # Back to the options, with the error under the accuracy.
            self.views.set_visible_child_name("options")
            self.accuracy_error.set_visible(True)
            self._show_accuracy()
            self.recognize_button.set_sensitive(True)
            self.set_can_close(True)

    @Gtk.Template.Callback()
    def _on_more_languages_clicked(self, _button: Gtk.Button) -> None:
        if self._more_languages is None:
            self._more_languages = PenfoldMoreLanguagesPage(
                self._models, self._downloads, can_download=self._can_download
            )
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
        self.accuracy_error.set_visible(False)
        self.recognize_button.set_sensitive(False)
        self.set_can_close(False)
        if not self._models.has(request.language, request.accuracy):
            # The file for high accuracy, first.
            self._waiting = request
            self._downloads.start(request.language, request.accuracy)
            self._show_download(0, model_file(request.language, request.accuracy).size)
            return
        self.emit("recognize-requested", request)


def _received_of(received: int, size: int) -> str:
    """How much of a file came, "6.2 of 13.6 MB": the unit once, if both are in the same one."""
    received_text, size_text = GLib.format_size(received), GLib.format_size(size)
    received_parts, size_parts = received_text.split("\xa0"), size_text.split("\xa0")
    if len(received_parts) == len(size_parts) == 2 and received_parts[1] == size_parts[1]:  # noqa: PLR2004
        received_text = received_parts[0]
    # Translators: while a file is downloaded, how much came of its size: "6.2 of 13.6 MB", or "650.0 kB of 13.6 MB".
    return _("{received} of {size}").format(received=received_text, size=size_text)
