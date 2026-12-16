"""Recognizing text from the window: the dialogue, the reading in the background and the edit at the end.

The languages offered are those Penfold has (English and Spanish) and those downloaded. The dialogue opens with the
language of the document, if the PDF says it and Penfold has it; else that of the interface, if Penfold has it; else
English. When "Recognize" is pressed, Penfold first makes sure Tesseract and that language are there (only Penfold run
from its code may lack them), then reads the pages without text while the dialogue shows how far it went (with high
accuracy, with the file for it, which the dialogue downloads first if need be). When it ends,
the text of the pages read is put on the document as one edit, with a notice and Undo; cancelled, the pages read are
kept all the same. If every page had text already, a notice says so.
"""

import logging
from collections.abc import Callable
from gettext import gettext as _
from gettext import ngettext

from gi.repository import GLib, Gtk

from penfold.document.commands.text import AddTextLayers
from penfold.document.document import OpenDocument
from penfold.document.history import Command
from penfold.network.permission import may_connect
from penfold.recognition.models import Models
from penfold.recognition.recognition import Outcome, PageToRead, TextRecognition
from penfold.recognition.tesseract import (
    LanguageMissingError,
    RecognitionError,
    TesseractMissingError,
    check_language,
)
from penfold.ui.dialogs.recognize_text_dialog import PenfoldRecognizeTextDialog, TextToRecognize
from penfold.ui.language_downloads import LanguageDownloads
from penfold.ui.languages import interface_language, recognized_language_name, three_letter_code

logger = logging.getLogger(__name__)

ENGLISH = "eng"
# How long the bar shows full once every page is read, before the dialogue closes: else it never looked full (and
# with a single page, it never moved).
FULL_BAR_MILLISECONDS = 500


def first_language(document_language: str | None, languages: list[str]) -> str:
    """The language chosen when the dialogue opens: the document's, the interface's or English, the first Penfold has.

    document_language is the tag the PDF says its text is in ("es-ES"), if any.
    """
    for tag in (document_language, interface_language()):
        code = None if tag is None else three_letter_code(tag)
        if code in languages:
            return code
    return ENGLISH


class TextRecognizing:
    """Recognizing the text of a document's pages from its window."""

    def __init__(
        self,
        window: Gtk.Window,
        document: OpenDocument,
        show_message: Callable[[str, str], None],
        show_toast: Callable[[str, Command | None], None],
    ) -> None:
        """Prepare to recognize text in a document shown in a window, which shows the messages and notices."""
        self._models = Models()
        self._downloads = LanguageDownloads(self._models)
        self._window = window
        self._document = document
        self._show_message = show_message
        self._show_toast = show_toast
        self._recognition: TextRecognition | None = None
        self._dialog: PenfoldRecognizeTextDialog | None = None
        self._chosen: list[int] = []
        self._document_closed = False

    def open_dialog(self, selected_pages: list[int] | None) -> None:
        """Ask which pages to recognize: the selected ones (positions), or the whole document if None."""
        self._models.clear_leftovers()
        self._downloads = LanguageDownloads(self._models)
        dialog = PenfoldRecognizeTextDialog(
            self._document.page_count,
            selected_pages,
            self._models,
            self._downloads,
            first_language(self._document.language, self._models.readable()),
            has_page_labels=self._document.has_page_labels,
            can_download=may_connect(),
        )
        dialog.connect("recognize-requested", self._on_recognize_requested)
        dialog.connect("cancel-requested", lambda _dialog: self.cancel())
        dialog.connect("closed", self._on_dialog_closed)
        self._dialog = dialog
        dialog.present(self._window)

    def cancel(self) -> None:
        """Stop reading, if it is reading: the pages read are kept."""
        if self._recognition is not None:
            self._recognition.cancel()

    def stop(self) -> None:
        """The document is being closed: stop reading, and put nothing on it."""
        self._document_closed = True
        self.cancel()

    def _on_recognize_requested(self, dialog: PenfoldRecognizeTextDialog, request: TextToRecognize) -> None:
        data_folder = self._models.data_folder(request.language, request.accuracy)
        try:
            program = check_language(request.language, data_folder)
        except TesseractMissingError:
            dialog.finish()
            body = _("Tesseract, the program that recognizes text, is not installed.")
            self._show_message(_("Could not recognize the text"), body)
            return
        except LanguageMissingError:
            dialog.finish()
            name = recognized_language_name(request.language)
            body = _("Tesseract does not have the language “{language}” installed.").format(language=name)
            self._show_message(_("Could not recognize the text"), body)
            return
        except RecognitionError:
            logger.exception("Tesseract does not say which languages it reads")
            dialog.finish()
            self._show_message(_("Could not recognize the text"), "")
            return
        pages = self._document.pages
        self._chosen = request.positions
        self._recognition = TextRecognition(
            program,
            self._document.sources.spans,
            [PageToRead(pages[position].source_index, pages[position].rotation) for position in request.positions],
            request.language,
            data_folder=data_folder,
            progress=dialog.show_progress,
            finished=self._on_finished,
        )
        self._recognition.start()

    def _on_dialog_closed(self, _dialog: PenfoldRecognizeTextDialog) -> None:
        """The dialogue went (also with the window): stop reading and downloading, if it was."""
        self._dialog = None
        self._downloads.cancel_all()
        self.cancel()

    def _on_finished(self, outcome: Outcome) -> None:
        """Every page read, show the bar full a moment; then put what was read on the document."""
        self._recognition = None
        if self._dialog is not None and _all_read(outcome):
            self._dialog.show_done()
            GLib.timeout_add(FULL_BAR_MILLISECONDS, self._put_on_document, outcome)
            return
        self._put_on_document(outcome)

    def _put_on_document(self, outcome: Outcome) -> bool:
        """Close the dialogue, put what was read on the document as one edit, and say how it went."""
        if self._dialog is not None:
            self._dialog.finish()
        if self._document_closed:
            for version in outcome.versions.values():
                version.close()
            return GLib.SOURCE_REMOVE
        command = None
        if outcome.versions:
            command = AddTextLayers(self._document, outcome.versions, outcome.recognized, outcome.turned)
            self._document.execute(command)
        if outcome.error is not None:
            logger.error("Could not recognize the text: %s", outcome.error)
            if outcome.recognized:
                self._show_toast(_failed_notice(outcome), command)
            else:
                self._show_message(_("Could not recognize the text"), "")
        elif not outcome.to_read:
            count = len(self._chosen)
            self._show_toast(ngettext("The page already had text", "The pages already had text", count), None)
        elif outcome.recognized:
            self._show_toast(_notice(outcome), command)
        # Cancelled before any page was read: nothing to say.
        return GLib.SOURCE_REMOVE


def _all_read(outcome: Outcome) -> bool:
    """Whether the reading read every page it had to: not cancelled, without an error, with some page to read."""
    return not outcome.cancelled and outcome.error is None and outcome.to_read > 0


def _notice(outcome: Outcome) -> str:
    """What the notice says once the pages are read, or once the reading is cancelled."""
    done, count = outcome.recognized, outcome.to_read
    if outcome.cancelled:
        message = ngettext("{done} of {count} pages was recognized", "{done} of {count} pages were recognized", done)
        return message.format(done=done, count=count)
    return ngettext("The text of {done} page was recognized", "The text of {done} pages was recognized", done).format(
        done=done
    )


def _failed_notice(outcome: Outcome) -> str:
    """What the notice says when the reading stopped on a page it could not read, with pages read before."""
    done, count = outcome.recognized, outcome.to_read
    message = ngettext(
        "{done} of {count} pages was recognized; the rest could not be",
        "{done} of {count} pages were recognized; the rest could not be",
        done,
    )
    return message.format(done=done, count=count)
