"""The "Recognize Text" dialogue and recognizing text from the window, with Tesseract."""

import gettext
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw, GLib, Gtk, Poppler

from penfold import config
from penfold.recognition import tesseract
from penfold.recognition.models import Accuracy, model_file
from penfold.system import programs
from tests.gtk_helpers import process_pending_events, wait_until
from tests.model_files import TAKING_LONG, FakeDownload, english_as, fake_tesseract
from tests.sample_pdfs import (
    make_pdf,
    make_pdf_with_permissions,
    make_scanned_pdf,
    make_signed_pdf,
    make_text_only_pdf,
)
from tests.test_document_window import action_enabled, open_and_wait
from tests.test_open_windows import toasts_of
from tests.test_page_editing import select
from tests.test_recognition import LINES, text_of
from tests.test_shape_drawing import FakeDrag, widget_point

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.dialogs.recognize_text_dialog import PenfoldRecognizeTextDialog, TextToRecognize
    from penfold.ui.window import PenfoldWindow

# Tesseract reads a page in a couple of seconds; the first time, it loads its language first.
READING_TIME = 60


@pytest.fixture
def window(application: "PenfoldApplication") -> Iterator["PenfoldWindow"]:
    from penfold.ui.window import PenfoldWindow

    new_window = PenfoldWindow(application)
    new_window.set_default_size(1100, 750)
    new_window.present()
    yield new_window
    dialog = new_window.get_visible_dialog()
    if dialog is not None:
        dialog.force_close()
    new_window.destroy()
    process_pending_events()


def make_dialog(
    page_count: int, selected: list[int] | None, language: str = "spa", *, can_download: bool = True
) -> "PenfoldRecognizeTextDialog":
    from penfold.recognition.models import Models
    from penfold.ui.dialogs.recognize_text_dialog import PenfoldRecognizeTextDialog
    from penfold.ui.language_downloads import LanguageDownloads

    models = Models()
    downloads = LanguageDownloads(models)
    return PenfoldRecognizeTextDialog(page_count, selected, models, downloads, language, can_download=can_download)


def requests_of(dialog: "PenfoldRecognizeTextDialog") -> list["TextToRecognize"]:
    requests: list[TextToRecognize] = []
    dialog.connect("recognize-requested", lambda _dialog, request: requests.append(request))
    return requests


def languages_shown(dialog: "PenfoldRecognizeTextDialog") -> list[str]:
    model = dialog.language_row.get_model()
    assert isinstance(model, Gtk.StringList)
    return [model.get_string(index) or "" for index in range(model.get_n_items())]


def test_from_the_document_menu_it_starts_with_the_whole_document(application: "PenfoldApplication") -> None:  # noqa: ARG001
    dialog = make_dialog(5, None)
    assert dialog.whole_check.get_active()
    assert not dialog.pages_entry.get_sensitive()
    assert dialog.thumbnails_note.get_visible()  # it says the pages can be chosen in the thumbnails
    requests = requests_of(dialog)
    dialog.recognize_button.emit("clicked")
    [request] = requests
    assert (request.positions, request.language) == ([0, 1, 2, 3, 4], "spa")


def test_from_the_thumbnails_it_starts_with_the_selected_pages(application: "PenfoldApplication") -> None:  # noqa: ARG001
    dialog = make_dialog(20, [0, 4, 9, 10, 11], language="eng")
    assert dialog.pages_check.get_active()
    assert dialog.pages_entry.get_sensitive()
    assert dialog.pages_entry.get_text() == "1, 5, 10-12"
    assert not dialog.thumbnails_note.get_visible()
    requests = requests_of(dialog)
    dialog.recognize_button.emit("clicked")
    [request] = requests
    assert (request.positions, request.language) == ([0, 4, 9, 10, 11], "eng")


def test_a_wrong_list_is_explained_and_nothing_is_recognized(application: "PenfoldApplication") -> None:  # noqa: ARG001
    dialog = make_dialog(20, [])
    requests = requests_of(dialog)
    dialog.pages_entry.set_text("4-30")
    dialog.recognize_button.emit("clicked")
    assert requests == []
    assert dialog.error_label.get_visible()
    assert dialog.error_label.get_label() == "Page 30 does not exist (the document has 20)."
    assert dialog.recognize_button.get_sensitive()  # it can be corrected and tried again
    dialog.pages_entry.set_text("4")
    assert not dialog.error_label.get_visible()
    dialog.whole_check.set_active(True)
    assert not dialog.pages_entry.get_sensitive()


def place_high(models_folder: Path, language: str) -> None:
    """The file for high accuracy of a language, as if downloaded."""
    (models_folder / "best").mkdir(parents=True, exist_ok=True)
    (models_folder / "best" / f"{language}.traineddata").write_bytes(b"model")


def choose(dialog: "PenfoldRecognizeTextDialog", name: str) -> None:
    dialog.language_row.set_selected(languages_shown(dialog).index(name))


@pytest.mark.usefixtures("application")
def test_high_accuracy_says_its_file_will_be_downloaded_and_how_big_it_is(models_folder: Path) -> None:
    place_high(models_folder, "spa")
    dialog = make_dialog(1, None, language="eng")
    assert dialog.normal_check.get_active()
    assert not dialog.download_note.get_visible()
    dialog.high_check.set_active(True)
    assert dialog.download_note.get_visible()
    size = GLib.format_size(model_file("eng", Accuracy.HIGH).size)
    assert dialog.download_note.get_label() == f"The file needed will be downloaded when recognition starts ({size})."
    choose(dialog, "Spanish")  # downloaded already
    assert not dialog.download_note.get_visible()
    choose(dialog, "English")
    assert dialog.download_note.get_visible()
    dialog.normal_check.set_active(True)
    assert not dialog.download_note.get_visible()


@pytest.mark.usefixtures("application")
def test_with_high_accuracy_downloaded_it_is_recognized_at_once(models_folder: Path) -> None:
    place_high(models_folder, "spa")
    dialog = make_dialog(2, None, language="spa")
    requests = requests_of(dialog)
    dialog.high_check.set_active(True)
    dialog.recognize_button.emit("clicked")
    [request] = requests
    assert (request.positions, request.language, request.accuracy) == ([0, 1], "spa", Accuracy.HIGH)


@pytest.mark.usefixtures("application")
def test_the_file_for_high_accuracy_is_downloaded_first_showing_how_much_came(
    fake_downloads: list[FakeDownload], models_folder: Path
) -> None:
    dialog = make_dialog(3, None, language="eng")
    requests = requests_of(dialog)
    dialog.high_check.set_active(True)
    dialog.recognize_button.emit("clicked")

    [download] = fake_downloads
    assert download.destination == models_folder / "best" / "eng.traineddata"
    assert requests == []
    assert dialog.views.get_visible_child_name() == "progress"
    assert dialog.page_label.get_label() == "Downloading the file needed"
    assert dialog.size_label.get_visible()
    assert not dialog.kept_note.get_visible()  # nothing is recognized yet
    size = download.remote.size
    download.go_on(size // 2)
    assert dialog.progress_bar.get_fraction() == pytest.approx(0.5, abs=0.01)
    assert dialog.size_label.get_label() == received_of(size // 2, size)

    download.arrive()
    [request] = requests
    assert (request.positions, request.language, request.accuracy) == ([0, 1, 2], "eng", Accuracy.HIGH)
    dialog.show_progress(1, 3)
    assert not dialog.size_label.get_visible()
    assert dialog.kept_note.get_visible()


def received_of(received: int, size: int) -> str:
    """How much came of how much, as the dialogue says it: the unit once, if both are in the same one."""
    received_text, size_text = GLib.format_size(received), GLib.format_size(size)
    unit = size_text.split("\xa0")[1]
    return f"{received_text.removesuffix(chr(0xA0) + unit)} of {size_text}"


@pytest.mark.usefixtures("application")
@pytest.mark.parametrize("received", [6_200_000, 650_000, 0])
def test_how_much_came_says_the_unit_once_if_both_are_in_the_same_one(received: int) -> None:
    from penfold.ui.dialogs.recognize_text_dialog import _received_of

    assert _received_of(received, 13_600_000) == received_of(received, 13_600_000)
    assert _received_of(6_200_000, 13_600_000).count("MB") == 1
    assert _received_of(650_000, 13_600_000).count("B") == 2  # kB and MB


@pytest.mark.usefixtures("application")
def test_a_download_that_fails_brings_back_the_options_with_the_error(fake_downloads: list[FakeDownload]) -> None:
    dialog = make_dialog(1, None, language="eng")
    requests = requests_of(dialog)
    dialog.high_check.set_active(True)
    dialog.recognize_button.emit("clicked")
    fake_downloads[0].fail()

    assert requests == []
    assert dialog.views.get_visible_child_name() == "options"
    assert dialog.accuracy_error.get_visible()
    assert dialog.accuracy_error.get_label() == "Could not download. Check the internet connection."
    assert not dialog.download_note.get_visible()  # the error says it instead
    assert dialog.recognize_button.get_sensitive()
    assert dialog.get_can_close()

    dialog.normal_check.set_active(True)
    assert not dialog.accuracy_error.get_visible()
    dialog.high_check.set_active(True)
    assert dialog.download_note.get_visible()


@pytest.mark.usefixtures("application")
def test_removing_the_file_for_high_accuracy_says_again_it_will_be_downloaded(models_folder: Path) -> None:
    place_high(models_folder, "spa")
    dialog = make_dialog(1, None, language="spa")
    dialog.high_check.set_active(True)
    assert not dialog.download_note.get_visible()
    dialog._on_more_languages_clicked(Gtk.Button())
    assert dialog._more_languages is not None
    dialog._more_languages.remove("spa")
    assert dialog.download_note.get_visible()


@pytest.mark.usefixtures("application")
def test_without_permission_to_connect_high_accuracy_needs_its_file_downloaded(models_folder: Path) -> None:
    place_high(models_folder, "spa")
    dialog = make_dialog(1, None, language="spa", can_download=False)
    assert dialog.high_row.get_sensitive()  # it has the file
    assert not dialog.permission_note.get_visible()
    dialog.high_check.set_active(True)
    assert not dialog.download_note.get_visible()

    choose(dialog, "English")
    assert not dialog.high_row.get_sensitive()
    assert dialog.normal_check.get_active()  # chosen instead
    assert dialog.permission_note.get_visible()
    assert dialog.permission_note.get_label() == (
        "Penfold does not have permission to connect to the internet and download the file needed for high accuracy."
    )
    assert not dialog.download_note.get_visible()

    choose(dialog, "Spanish")
    assert dialog.high_row.get_sensitive()
    assert not dialog.permission_note.get_visible()


@pytest.mark.usefixtures("application")
def test_without_permission_to_connect_more_languages_greys_out_those_available(models_folder: Path) -> None:
    from penfold.ui.dialogs.more_languages_page import PenfoldMoreLanguagesPage

    (models_folder / "fast").mkdir(parents=True)
    (models_folder / "fast" / "eus.traineddata").write_bytes(b"model")
    dialog = make_dialog(1, None, can_download=False)
    dialog._on_more_languages_clicked(Gtk.Button())
    page = dialog._more_languages
    assert isinstance(page, PenfoldMoreLanguagesPage)
    assert page.available_group.get_description() == "Penfold does not have permission to connect to the internet."
    assert page.downloaded_group.get_sensitive()
    rows = page._rows
    assert all(row.get_sensitive() == (row.language in {"eng", "spa", "eus"}) for row in rows)
    page.remove("eus")  # what was downloaded can still be removed
    assert not (models_folder / "fast" / "eus.traineddata").exists()
    assert not next(row for row in rows if row.language == "eus").get_sensitive()


@pytest.mark.usefixtures("application", "penfold_translations")
@pytest.mark.parametrize(("language", "names"), [("en", ["English", "Spanish"]), ("es", ["Español", "Inglés"])])
def test_the_languages_are_named_in_the_language_of_the_interface(
    monkeypatch: pytest.MonkeyPatch,
    language: str,
    names: list[str],
) -> None:
    monkeypatch.setenv("LANGUAGE", language)
    dialog = make_dialog(1, None, language="spa")
    assert languages_shown(dialog) == names
    assert dialog.language_row.get_selected() == names.index("Spanish" if language == "en" else "Español")


@pytest.mark.usefixtures("application")  # Its module needs the interface files, which the application loads.
@pytest.mark.parametrize(
    ("document_language", "interface", "expected"),
    [
        ("es-ES", "en", "spa"),  # the document's, first
        ("en-GB", "es", "eng"),
        ("fr", "es", "spa"),  # Penfold does not read French: the interface's
        (None, "es", "spa"),
        ("fr", "de", "eng"),  # neither: English
        (None, "en", "eng"),
    ],
)
def test_the_first_language_is_the_documents_then_the_interfaces_then_english(
    monkeypatch: pytest.MonkeyPatch, document_language: str | None, interface: str, expected: str
) -> None:
    from penfold.ui import text_recognizing

    monkeypatch.setattr(text_recognizing, "interface_language", lambda: interface)
    assert text_recognizing.first_language(document_language, ["eng", "spa"]) == expected


@pytest.fixture
def translations(tmp_path: Path) -> Iterator[Path]:
    """A folder of translations with Penfold's in Spanish, bound for the tests' time."""
    catalogue = tmp_path / "es" / "LC_MESSAGES" / f"{config.GETTEXT_DOMAIN}.mo"
    catalogue.parent.mkdir(parents=True)
    catalogue.write_bytes(b"")
    previous = gettext.bindtextdomain(config.GETTEXT_DOMAIN)
    gettext.bindtextdomain(config.GETTEXT_DOMAIN, str(tmp_path))
    yield tmp_path
    gettext.bindtextdomain(config.GETTEXT_DOMAIN, previous)


@pytest.mark.parametrize(
    ("environment", "expected"),
    [
        ({"LANGUAGE": "es"}, "es"),
        ({"LANGUAGE": "fr:es"}, "es"),  # the first with a translation
        ({"LANGUAGE": "", "LC_ALL": "", "LC_MESSAGES": "", "LANG": "es_ES.UTF-8"}, "es"),
        ({"LANGUAGE": "de"}, "en"),  # no translation: Penfold's own texts, in English
    ],
)
def test_the_interface_language_is_that_of_the_translation_in_use(
    translations: Path,  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
    environment: dict[str, str],
    expected: str,
) -> None:
    from penfold.ui.languages import interface_language

    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    assert interface_language() == expected


def test_while_reading_cancel_and_esc_ask_to_stop_once(window: "PenfoldWindow") -> None:
    dialog = make_dialog(5, None)
    dialog.present(window)
    cancels: list[bool] = []
    dialog.connect("cancel-requested", lambda _dialog: cancels.append(True))
    dialog.recognize_button.emit("clicked")
    assert not dialog.recognize_button.get_sensitive()  # it cannot start twice
    dialog.show_progress(3, 5)
    assert dialog.views.get_visible_child_name() == "progress"
    assert dialog.page_label.get_label() == "Page 3 of 5"
    assert dialog.progress_bar.get_fraction() == pytest.approx(0.4)
    dialog.close()  # as Esc does
    assert cancels == [True]
    assert window.get_visible_dialog() is dialog  # it stays until the reading stops
    dialog.cancel_button.emit("clicked")
    assert cancels == [True]
    assert not dialog.cancel_button.get_sensitive()
    dialog.finish()
    assert window.get_visible_dialog() is None


# From the window, with Tesseract.


def page_text(window: "PenfoldWindow", position: int) -> str:
    """The text of a page of the document shown, read from its source as it is now."""
    assert window.document is not None
    source_index = window.document.pages[position].source_index
    [span] = [
        span for span in window.document.sources.spans if span.start <= source_index < span.start + span.page_count
    ]
    return text_of(span.path, source_index - span.start)


def recognize_dialog(window: "PenfoldWindow", action: str = "recognize-text") -> "PenfoldRecognizeTextDialog":
    from penfold.ui.dialogs.recognize_text_dialog import PenfoldRecognizeTextDialog

    window.activate_action(f"win.{action}")
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldRecognizeTextDialog)
    return dialog


def recognize(window: "PenfoldWindow", action: str = "recognize-text") -> None:
    """Recognize with what the dialogue starts with, and wait until it closes."""
    recognize_dialog(window, action).recognize_button.emit("clicked")
    wait_until(lambda: window.get_visible_dialog() is None, timeout=READING_TIME)


def message_shown(window: "PenfoldWindow") -> tuple[str, str]:
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, Adw.AlertDialog)
    return dialog.get_heading() or "", dialog.get_body()


def test_the_text_of_scanned_pages_is_recognized_and_undone_at_once(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_and_wait(window, make_scanned_pdf(tmp_path / "scan.pdf", [LINES, ["A second page"]]))
    toasts = toasts_of(monkeypatch, window)
    recognize(window)
    assert "Penfold reads scanned pages" in page_text(window, 0)
    assert "second page" in page_text(window, 1)
    [toast] = toasts
    assert (toast.get_title(), toast.get_button_label()) == ("The text of 2 pages was recognized", "_Undo")
    assert window.document is not None
    assert window.document.is_modified
    toast.emit("button-clicked")  # Undo: both pages at once
    assert page_text(window, 0).strip() == ""
    assert page_text(window, 1).strip() == ""
    assert not window.document.is_modified


def test_once_every_page_is_read_the_bar_shows_full_before_the_dialogue_closes(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_and_wait(window, make_scanned_pdf(tmp_path / "scan.pdf", [LINES]))
    toasts = toasts_of(monkeypatch, window)
    dialog = recognize_dialog(window)
    dialog.recognize_button.emit("clicked")
    wait_until(lambda: dialog.progress_bar.get_fraction() == 1, timeout=READING_TIME)  # with one page, it moved
    assert window.get_visible_dialog() is dialog
    assert not dialog.cancel_button.get_sensitive()
    cancels: list[bool] = []
    dialog.connect("cancel-requested", lambda _dialog: cancels.append(True))
    dialog.close()  # as Esc does: nothing is left to cancel
    assert cancels == []
    assert toasts == []  # nothing is on the document yet
    assert page_text(window, 0).strip() == ""
    wait_until(lambda: window.get_visible_dialog() is None)
    assert "Penfold reads scanned pages" in page_text(window, 0)
    assert [toast.get_title() for toast in toasts] == ["The text of 1 page was recognized"]


def test_from_the_thumbnails_only_the_selected_pages_are_recognized(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_and_wait(window, make_scanned_pdf(tmp_path / "scan.pdf", [["First page"], LINES, ["Third page"]]))
    select(window, 1)
    toasts = toasts_of(monkeypatch, window)
    dialog = recognize_dialog(window, "recognize-pages-text")
    assert dialog.pages_entry.get_text() == "2"
    dialog.recognize_button.emit("clicked")
    wait_until(lambda: window.get_visible_dialog() is None, timeout=READING_TIME)
    assert "Penfold reads scanned pages" in page_text(window, 1)
    assert page_text(window, 0).strip() == page_text(window, 2).strip() == ""
    assert [toast.get_title() for toast in toasts] == ["The text of 1 page was recognized"]


def test_a_page_turned_upright_to_be_read_has_its_text_selected_in_order(
    window: "PenfoldWindow", tmp_path: Path
) -> None:
    # Scanned on its side and turned upright in Penfold. Poppler selects badly text that is turned within its page: once
    # read, the page has the turn as its own, and a drag from the first word to the last selects all the text.
    open_and_wait(window, make_scanned_pdf(tmp_path / "scan.pdf", [LINES], turn=270))
    select(window, 0)
    window.activate_action("win.rotate-pages-right")
    document, view = window.document, window.document_view
    assert document is not None
    assert view.renderer is not None
    size = view.renderer.page_sizes[0]
    recognize(window)
    assert (document.own_rotation(0), document.pages[0].rotation) == (90, 0)
    assert view.renderer.page_sizes[0] == size  # It looks the same.
    [span] = document.sources.spans
    page = Poppler.Document.new_from_file(GLib.filename_to_uri(str(span.path), None), None).get_page(0)
    text = page.get_text()
    found, boxes = page.get_text_layout()
    assert found
    shown = view.renderer.layout[0]
    first = shown.from_source(box_of(boxes[text.index("Penfold")]))
    last = shown.from_source(box_of(boxes[text.index("words") + 4]))
    drag_to_select(window, middle_of(first), middle_of(last))
    selected = view.selected_text()
    assert selected is not None
    assert selected[0].split() == " ".join(LINES).split()


def drag_to_select(window: "PenfoldWindow", start: tuple[float, float], end: tuple[float, float]) -> None:
    """Drag from a point of the first page as shown to another, selecting text, as the mouse does."""
    view = window.document_view
    start_x, start_y = widget_point(window, 0, *start)
    end_x, end_y = widget_point(window, 0, *end)
    gesture = FakeDrag(start_x, start_y)
    view.view_pointer._on_pressed(None, 1, start_x, start_y)  # type: ignore[arg-type]
    view.view_pointer._on_drag_update(gesture, end_x - start_x, end_y - start_y)  # type: ignore[arg-type]
    view.view_pointer._on_drag_end(gesture, end_x - start_x, end_y - start_y)  # type: ignore[arg-type]


def box_of(box: Poppler.Rectangle) -> tuple[float, float, float, float]:
    return box.x1, box.y1, box.x2, box.y2


def middle_of(box: tuple[float, float, float, float]) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def test_pages_with_text_are_left_as_they_are(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_and_wait(window, make_text_only_pdf(tmp_path / "typed.pdf", (595, 842), "Typed", (72, 72)))
    toasts = toasts_of(monkeypatch, window)
    recognize(window)
    [toast] = toasts
    assert (toast.get_title(), toast.get_button_label()) == ("The page already had text", None)
    assert window.document is not None
    assert not window.document.is_modified


def slow_tesseract(tmp_path: Path, slow_page: int) -> Path:
    """Tesseract, but it never ends reading a page (counted from 1): to cancel while it reads."""
    code = f"""{TAKING_LONG}
import subprocess
import sys

if sys.argv[1].endswith("page-{slow_page}.ppm"):
    take_long()
sys.exit(subprocess.run(["tesseract", *sys.argv[1:]], check=False).returncode)
"""
    return fake_tesseract(tmp_path, "slow-tesseract", code)


def test_cancelling_keeps_the_pages_read(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tesseract, "PROGRAM", str(slow_tesseract(tmp_path, slow_page=2)))
    open_and_wait(window, make_scanned_pdf(tmp_path / "scan.pdf", [LINES, ["A second page"], ["A third page"]]))
    toasts = toasts_of(monkeypatch, window)
    dialog = recognize_dialog(window)
    dialog.recognize_button.emit("clicked")
    wait_until(lambda: dialog.page_label.get_label() == "Page 2 of 3", timeout=READING_TIME)
    dialog.cancel_button.emit("clicked")
    wait_until(lambda: window.get_visible_dialog() is None)
    assert "Penfold reads scanned pages" in page_text(window, 0)
    assert page_text(window, 1).strip() == ""
    [toast] = toasts
    assert (toast.get_title(), toast.get_button_label()) == ("1 of 3 pages was recognized", "_Undo")


def test_closing_the_document_while_reading_stops_it(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tesseract, "PROGRAM", str(slow_tesseract(tmp_path, slow_page=1)))
    open_and_wait(window, make_scanned_pdf(tmp_path / "scan.pdf", [LINES]))
    dialog = recognize_dialog(window)
    recognizing = window.page_actions._text_recognizing
    assert recognizing is not None
    toasts = toasts_of(monkeypatch, window)
    dialog.recognize_button.emit("clicked")
    wait_until(lambda: dialog.page_label.get_label() == "Page 1 of 1", timeout=READING_TIME)
    open_and_wait(window, make_pdf(tmp_path / "other.pdf"))  # the scan is closed
    wait_until(lambda: recognizing._recognition is None)
    process_pending_events()
    assert toasts == []
    assert window.document is not None
    assert not window.document.is_modified


def test_without_tesseract_a_message_says_so(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(programs, "find_program", lambda _name: None)
    open_and_wait(window, make_scanned_pdf(tmp_path / "scan.pdf", [LINES]))
    recognize_dialog(window).recognize_button.emit("clicked")
    assert message_shown(window) == (
        "Could not recognize the text",
        "Tesseract, the program that recognizes text, is not installed.",
    )


def test_the_languages_downloaded_are_offered_too(
    window: "PenfoldWindow", tmp_path: Path, models_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LANGUAGE", "en")
    (models_folder / "fast").mkdir()
    (models_folder / "fast" / "chi_sim.traineddata").write_bytes(b"model")
    (models_folder / "best" / "eus.traineddata").parent.mkdir()
    (models_folder / "best" / "eus.traineddata").write_bytes(b"model")  # high accuracy alone: not offered
    open_and_wait(window, make_scanned_pdf(tmp_path / "scan.pdf", [LINES]))
    assert languages_shown(recognize_dialog(window)) == ["Chinese (Simplified)", "English", "Spanish"]


def test_a_language_downloaded_is_read_with_its_file(
    window: "PenfoldWindow", tmp_path: Path, models_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LANGUAGE", "en")
    english_as(models_folder / "fast", "cat")  # read as Catalan, with the file of English
    open_and_wait(window, make_scanned_pdf(tmp_path / "scan.pdf", [LINES]))
    dialog = recognize_dialog(window)
    dialog.language_row.set_selected(languages_shown(dialog).index("Catalan"))
    dialog.recognize_button.emit("clicked")
    wait_until(lambda: window.get_visible_dialog() is None, timeout=READING_TIME)
    assert "Penfold reads scanned pages" in page_text(window, 0)


def test_closing_the_dialogue_cancels_the_downloads(
    window: "PenfoldWindow", tmp_path: Path, fake_downloads: list[FakeDownload]
) -> None:
    open_and_wait(window, make_scanned_pdf(tmp_path / "scan.pdf", [LINES]))
    dialog = recognize_dialog(window)
    dialog._on_more_languages_clicked(Gtk.Button())
    assert dialog._more_languages is not None
    dialog._more_languages.download("cat")
    dialog._more_languages.download("eus")
    dialog.close()
    process_pending_events()
    assert window.get_visible_dialog() is None
    assert [download.cancelled for download in fake_downloads] == [True, True]


def test_cancelling_the_download_for_high_accuracy_recognizes_nothing(
    window: "PenfoldWindow", tmp_path: Path, fake_downloads: list[FakeDownload]
) -> None:
    open_and_wait(window, make_scanned_pdf(tmp_path / "scan.pdf", [LINES]))
    dialog = recognize_dialog(window)
    choose(dialog, "English")
    dialog.high_check.set_active(True)
    dialog.recognize_button.emit("clicked")
    assert not dialog.get_can_close()
    dialog.cancel_button.emit("clicked")
    process_pending_events()
    assert window.get_visible_dialog() is None
    assert fake_downloads[0].cancelled
    assert page_text(window, 0) == ""


def test_with_high_accuracy_the_text_is_read_with_its_file(
    window: "PenfoldWindow",
    tmp_path: Path,
    models_folder: Path,
    fake_downloads: list[FakeDownload],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from penfold.ui import text_recognizing

    folders: list[Path | None] = []
    recognition = text_recognizing.TextRecognition

    def spied(*arguments: object, **keywords: object) -> object:
        folders.append(keywords["data_folder"])  # type: ignore[arg-type]
        return recognition(*arguments, **keywords)  # type: ignore[arg-type]

    monkeypatch.setattr(text_recognizing, "TextRecognition", spied)
    english = english_as(tmp_path / "tesseract", "eng") / "eng.traineddata"
    open_and_wait(window, make_scanned_pdf(tmp_path / "scan.pdf", [LINES]))
    dialog = recognize_dialog(window)
    choose(dialog, "English")
    dialog.high_check.set_active(True)
    dialog.recognize_button.emit("clicked")
    fake_downloads[0].arrive(english.read_bytes())  # Tesseract's own, as if it were that of high accuracy
    wait_until(lambda: window.get_visible_dialog() is None, timeout=READING_TIME)
    assert folders == [models_folder / "best"]
    assert "Penfold reads scanned pages" in page_text(window, 0)


def test_the_dialogue_knows_whether_penfold_may_connect(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from penfold.ui import text_recognizing

    monkeypatch.setattr(text_recognizing, "may_connect", lambda: False)
    open_and_wait(window, make_scanned_pdf(tmp_path / "scan.pdf", [LINES]))
    dialog = recognize_dialog(window)
    choose(dialog, "English")
    assert not dialog.high_row.get_sensitive()


def test_without_the_language_a_message_says_so(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tesseract, "installed_languages", lambda _program: {"eng"})
    monkeypatch.setenv("LANGUAGE", "en")  # the names of the languages, in English
    open_and_wait(window, make_scanned_pdf(tmp_path / "scan.pdf", [LINES]))
    dialog = recognize_dialog(window)
    dialog.language_row.set_selected(languages_shown(dialog).index("Spanish"))
    dialog.recognize_button.emit("clicked")
    assert message_shown(window) == (
        "Could not recognize the text",
        "Tesseract does not have the language “Spanish” installed.",
    )


def test_recognizing_is_off_where_the_pages_cannot_be_changed(window: "PenfoldWindow", tmp_path: Path) -> None:
    open_and_wait(window, make_scanned_pdf(tmp_path / "scan.pdf", [LINES]))
    assert action_enabled(window, "recognize-text")
    assert not action_enabled(window, "recognize-pages-text")  # no page selected in the thumbnails
    select(window, 0)
    assert action_enabled(window, "recognize-pages-text")
    open_and_wait(window, make_pdf_with_permissions(tmp_path / "locked.pdf", "extract", "modify_annotation"))
    assert not action_enabled(window, "recognize-text")
    assert not action_enabled(window, "recognize-pages-text")
    open_and_wait(window, make_signed_pdf(tmp_path / "signed.pdf"))
    assert not action_enabled(window, "recognize-text")
