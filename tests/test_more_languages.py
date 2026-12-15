"""Downloading more languages for recognizing text: the downloads, and the "More Languages" page of the dialogue.

The downloads are fake: the tests never connect (penfold/network/ has its own tests, with a server of their own).
"""

import contextlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw, GLib, Gtk

from penfold.recognition.models import Accuracy, Models, model_file
from tests.gtk_helpers import process_pending_events, wait_until, wait_until_stable
from tests.model_files import FakeDownload

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.dialogs.more_languages_page import PenfoldMoreLanguagesPage, _LanguageRow
    from penfold.ui.dialogs.recognize_text_dialog import PenfoldRecognizeTextDialog
    from penfold.ui.language_downloads import LanguageDownloads


def place(models_folder: Path, language: str, accuracy: Accuracy, size: int = 5) -> None:
    path = models_folder / accuracy.value / f"{language}.traineddata"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


# The downloads.


def downloads() -> "LanguageDownloads":
    from penfold.ui.language_downloads import LanguageDownloads

    return LanguageDownloads(Models())


def test_a_download_says_how_it_goes_and_ends(fake_downloads: list[FakeDownload], models_folder: Path) -> None:
    going = downloads()
    changes: list[tuple[str, str]] = []
    going.connect("changed", lambda _downloads, language, accuracy: changes.append((language, accuracy)))

    going.start("cat", Accuracy.NORMAL)
    going.start("cat", Accuracy.NORMAL)  # already going: not again
    [download] = fake_downloads
    assert download.started
    assert download.remote.url == model_file("cat", Accuracy.NORMAL).url
    assert download.destination == models_folder / "fast" / "cat.traineddata"
    assert going.progress("cat", Accuracy.NORMAL) == (0, 1_146_012)

    download.go_on(500_000)
    assert going.progress("cat", Accuracy.NORMAL) == (500_000, 1_146_012)
    download.arrive()
    assert going.progress("cat", Accuracy.NORMAL) is None
    assert not going.failed("cat", Accuracy.NORMAL)
    assert changes == [("cat", "fast")] * 3


def test_a_download_that_fails_is_known_until_started_again(fake_downloads: list[FakeDownload]) -> None:
    going = downloads()
    going.start("spa", Accuracy.HIGH)
    fake_downloads[0].fail()
    assert going.failed("spa", Accuracy.HIGH)
    assert going.progress("spa", Accuracy.HIGH) is None
    going.start("spa", Accuracy.HIGH)
    assert not going.failed("spa", Accuracy.HIGH)


def test_downloads_are_cancelled_one_or_all(fake_downloads: list[FakeDownload]) -> None:
    going = downloads()
    for language in ("cat", "eus", "glg"):
        going.start(language, Accuracy.NORMAL)
    going.cancel("cat", Accuracy.NORMAL)
    assert [download.cancelled for download in fake_downloads] == [True, False, False]
    going.cancel_all()
    assert all(download.cancelled for download in fake_downloads)
    assert going.progress("eus", Accuracy.NORMAL) is None


# The page.


@pytest.fixture
def make_dialog(application: "PenfoldApplication") -> Callable[[], "PenfoldRecognizeTextDialog"]:  # noqa: ARG001
    """Make the dialogue, with the files of the languages there are when it is made."""

    def make() -> "PenfoldRecognizeTextDialog":
        from penfold.ui.dialogs.recognize_text_dialog import PenfoldRecognizeTextDialog
        from penfold.ui.language_downloads import LanguageDownloads

        models = Models()
        return PenfoldRecognizeTextDialog(1, None, models, LanguageDownloads(models), "spa")

    return make


def search(page: "PenfoldMoreLanguagesPage", text: str) -> None:
    """Write in the search, and wait until it searches (it waits for the user to stop typing)."""
    searched: list[bool] = []
    # Emptied on the way (set_text deletes, then writes), it searches at once: wait for the search of the text.
    handler = page.search_entry.connect("search-changed", lambda entry: searched.append(entry.get_text() == text))
    page.search_entry.set_text(text)
    wait_until(lambda: any(searched))
    page.search_entry.disconnect(handler)


def open_languages(dialog: "PenfoldRecognizeTextDialog") -> "PenfoldMoreLanguagesPage":
    dialog._on_more_languages_clicked(Gtk.Button())
    page = dialog._more_languages
    assert page is not None
    return page


def rows_of(group: Adw.PreferencesGroup) -> list[Adw.ActionRow]:
    rows: list[Adw.ActionRow] = []

    def walk(widget: Gtk.Widget) -> None:
        child = widget.get_first_child()
        while child is not None:
            if isinstance(child, Adw.ActionRow):
                rows.append(child)
            else:
                walk(child)
            child = child.get_next_sibling()

    walk(group)
    return rows


def names(group: Adw.PreferencesGroup, *, shown_only: bool = True) -> list[str]:
    return [row.get_title() for row in rows_of(group) if row.get_visible() or not shown_only]


def row_named(group: Adw.PreferencesGroup, name: str) -> Adw.ActionRow:
    return next(row for row in rows_of(group) if row.get_title() == name)


def language_row(row: Adw.ActionRow) -> "_LanguageRow":
    from penfold.ui.dialogs.more_languages_page import _LanguageRow

    assert isinstance(row, _LanguageRow)
    return row


def shown_buttons(any_row: Adw.ActionRow) -> list[str]:
    row = language_row(any_row)
    widgets = {"download": row.download_button, "progress": row.progress_bar, "cancel": row.cancel_button}
    widgets["remove"] = row.remove_button
    return [name for name, widget in widgets.items() if widget.get_visible()]


def languages_offered(dialog: "PenfoldRecognizeTextDialog") -> list[str]:
    model = dialog.language_row.get_model()
    assert isinstance(model, Gtk.StringList)
    return [model.get_string(index) or "" for index in range(model.get_n_items())]


@pytest.fixture
def in_english(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGUAGE", "en")


@pytest.mark.usefixtures("in_english")
def test_penfolds_languages_are_downloaded_and_the_others_available(
    make_dialog: Callable[[], "PenfoldRecognizeTextDialog"], models_folder: Path
) -> None:
    place(models_folder, "eus", Accuracy.NORMAL, 3)
    place(models_folder, "eus", Accuracy.HIGH, 4)
    page = open_languages(make_dialog())
    assert names(page.downloaded_group) == ["Basque", "English", "Spanish"]
    assert row_named(page.downloaded_group, "English").get_subtitle() == "Included"
    assert shown_buttons(row_named(page.downloaded_group, "English")) == []
    assert row_named(page.downloaded_group, "Basque").get_subtitle() == "7 bytes"  # both files
    assert shown_buttons(row_named(page.downloaded_group, "Basque")) == ["remove"]
    available = names(page.available_group)
    assert len(available) == 120
    assert available[:3] == ["Afrikaans", "Albanian", "Amharic"]
    assert page.available_group.get_description() == "120 languages."
    catalan = row_named(page.available_group, "Catalan")
    assert catalan.get_subtitle() == GLib.format_size(1_146_012)
    assert shown_buttons(catalan) == ["download"]


@pytest.mark.usefixtures("in_english")
def test_the_high_accuracy_file_of_an_included_language_can_be_removed_alone(
    make_dialog: Callable[[], "PenfoldRecognizeTextDialog"], models_folder: Path
) -> None:
    place(models_folder, "spa", Accuracy.HIGH, 9)
    dialog = make_dialog()
    page = open_languages(dialog)
    spanish = row_named(page.downloaded_group, "Spanish")
    assert spanish.get_subtitle() == "Included · High accuracy, 9 bytes"
    assert shown_buttons(spanish) == ["remove"]

    page.remove("spa")

    assert not (models_folder / "best" / "spa.traineddata").exists()
    assert spanish.get_subtitle() == "Included"
    assert "Spanish" in languages_offered(dialog)


@pytest.mark.usefixtures("in_english")
def test_removing_a_language_makes_it_available_and_no_longer_offered(
    make_dialog: Callable[[], "PenfoldRecognizeTextDialog"], models_folder: Path
) -> None:
    place(models_folder, "cat", Accuracy.NORMAL)
    place(models_folder, "cat", Accuracy.HIGH)
    dialog = make_dialog()
    page = open_languages(dialog)
    dialog.language_row.set_selected(languages_offered(dialog).index("Catalan"))

    page.remove("cat")

    assert not any((models_folder / accuracy.value / "cat.traineddata").exists() for accuracy in Accuracy)
    assert "Catalan" in names(page.available_group)
    assert "Catalan" not in names(page.downloaded_group)
    assert languages_offered(dialog) == ["English", "Spanish"]
    assert languages_offered(dialog)[dialog.language_row.get_selected()] == "Spanish"  # the one it started with


@pytest.mark.usefixtures("in_english")
def test_downloading_a_language_shows_how_far_it_went_and_offers_it_once_downloaded(
    make_dialog: Callable[[], "PenfoldRecognizeTextDialog"], fake_downloads: list[FakeDownload]
) -> None:
    dialog = make_dialog()
    page = open_languages(dialog)
    dialog.language_row.set_selected(languages_offered(dialog).index("English"))
    catalan = row_named(page.available_group, "Catalan")

    page.download("cat")
    [download] = fake_downloads
    assert shown_buttons(catalan) == ["progress", "cancel"]
    download.go_on(573_006)
    assert language_row(catalan).progress_bar.get_fraction() == pytest.approx(0.5)

    download.arrive()
    assert "Catalan" in names(page.downloaded_group)
    assert shown_buttons(catalan) == ["remove"]
    assert languages_offered(dialog) == ["Catalan", "English", "Spanish"]
    assert languages_offered(dialog)[dialog.language_row.get_selected()] == "English"  # still the one chosen
    assert page.available_group.get_description() == "120 languages."


@pytest.mark.usefixtures("in_english")
def test_a_download_that_fails_says_so_in_red_and_can_be_tried_again(
    make_dialog: Callable[[], "PenfoldRecognizeTextDialog"], fake_downloads: list[FakeDownload]
) -> None:
    dialog = make_dialog()
    page = open_languages(dialog)
    galician = row_named(page.available_group, "Galician")
    page.download("glg")
    fake_downloads[0].fail()
    assert galician.get_subtitle() == "Could not download. Check the internet connection."
    assert galician.has_css_class("download-failed")
    assert shown_buttons(galician) == ["download"]

    page.download("glg")
    assert galician.get_subtitle() == GLib.format_size(model_file("glg", Accuracy.NORMAL).size)
    assert not galician.has_css_class("download-failed")


@pytest.mark.usefixtures("in_english")
def test_the_file_for_high_accuracy_of_an_included_language_appears_in_its_row_once_downloaded(
    make_dialog: Callable[[], "PenfoldRecognizeTextDialog"], fake_downloads: list[FakeDownload]
) -> None:
    dialog = make_dialog()
    page = open_languages(dialog)
    dialog._downloads.start("spa", Accuracy.HIGH)
    fake_downloads[0].arrive(b"model")
    assert row_named(page.downloaded_group, "Spanish").get_subtitle() == "Included · High accuracy, 5 bytes"


@pytest.mark.usefixtures("in_english")
def test_a_download_cancelled_leaves_the_language_available(
    make_dialog: Callable[[], "PenfoldRecognizeTextDialog"], fake_downloads: list[FakeDownload]
) -> None:
    dialog = make_dialog()
    page = open_languages(dialog)
    page.download("cat")
    page.cancel("cat")
    assert fake_downloads[0].cancelled
    assert shown_buttons(row_named(page.available_group, "Catalan")) == ["download"]


@pytest.mark.usefixtures("in_english")
def test_the_search_shows_the_languages_whose_names_have_it(
    make_dialog: Callable[[], "PenfoldRecognizeTextDialog"],
) -> None:
    page = open_languages(make_dialog())
    search(page, "GAL")
    assert names(page.available_group) == ["Bengali", "Galician"]
    assert not page.downloaded_group.get_visible()
    assert page.available_group.get_description() == "2 languages."

    search(page, "panish")
    assert names(page.downloaded_group) == ["Spanish"]
    assert names(page.available_group) == ["Old Spanish"]

    search(page, "xyz")
    assert page.views.get_visible_child_name() == "nothing-found"


@pytest.mark.usefixtures("penfold_translations")
def test_the_search_leaves_accents_aside(
    make_dialog: Callable[[], "PenfoldRecognizeTextDialog"], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LANGUAGE", "es")
    page = open_languages(make_dialog())
    search(page, "arabe")
    assert names(page.available_group) == ["Árabe"]


def test_more_languages_has_a_size_of_its_own_and_back_the_options_follow_theirs(
    make_dialog: Callable[[], "PenfoldRecognizeTextDialog"],
) -> None:
    dialog = make_dialog()
    window = Gtk.Window()
    window.set_default_size(1000, 900)
    window.present()
    dialog.present(window)
    assert dialog.get_follows_content_size()
    open_languages(dialog)
    assert not dialog.get_follows_content_size()
    assert (dialog.get_content_width(), dialog.get_content_height()) == (440, 640)
    dialog.navigation.pop()
    wait_until(dialog.get_follows_content_size)  # once the page went, at the end of its animation
    dialog.force_close()
    window.destroy()


@pytest.fixture
def shown_page(
    make_dialog: Callable[[], "PenfoldRecognizeTextDialog"],
) -> Iterator[tuple["PenfoldMoreLanguagesPage", Gtk.Adjustment]]:
    """The page, shown in a window, scrolled to the middle of the list; and the position of the list."""
    dialog = make_dialog()
    window = Gtk.Window()
    window.set_default_size(1000, 900)
    window.present()
    dialog.present(window)
    page = open_languages(dialog)
    scrolled = scrolled_window(page)
    position = scrolled.get_vadjustment()
    wait_until_stable(position.get_upper)
    position.set_value(position.get_upper() // 2)  # whole pixels, as GTK leaves it
    wait_until_stable(position.get_value)
    yield page, position
    dialog.force_close()
    window.destroy()
    process_pending_events()


def scrolled_window(widget: Gtk.Widget) -> Gtk.ScrolledWindow:
    child = widget.get_first_child()
    while child is not None:
        if isinstance(child, Gtk.ScrolledWindow):
            return child
        with contextlib.suppress(LookupError):
            return scrolled_window(child)
        child = child.get_next_sibling()
    raise LookupError


def row_in_sight(page: "PenfoldMoreLanguagesPage", position: Gtk.Adjustment) -> "_LanguageRow":
    """An available language whose row is in the middle of what is seen."""
    middle = position.get_page_size() / 2  # in the scrolled window's view
    content = scrolled_window(page).get_child()
    assert content is not None
    for row in rows_of(page.available_group):
        found, bounds = row.compute_bounds(content)
        if found and bounds.get_y() <= middle <= bounds.get_y() + bounds.get_height():
            return language_row(row)
    raise LookupError


def click(button: Gtk.Button) -> None:
    """As a click: the button takes the focus, then acts."""
    button.grab_focus()
    button.emit("clicked")
    process_pending_events()


@pytest.mark.usefixtures("in_english")
def test_downloading_leaves_the_list_where_it_was_and_the_focus_in_the_row(
    shown_page: tuple["PenfoldMoreLanguagesPage", Gtk.Adjustment], fake_downloads: list[FakeDownload]
) -> None:
    page, position = shown_page
    before = position.get_value()
    row = row_in_sight(page, position)
    root = page.get_root()
    assert root is not None

    click(row.download_button)
    assert root.get_focus() is row.cancel_button
    fake_downloads[0].fail()
    process_pending_events()
    wait_until_stable(position.get_value)
    assert position.get_value() == before  # the error can be read where it was asked for
    assert root.get_focus() is row.download_button

    click(row.download_button)
    click(row.cancel_button)
    wait_until_stable(position.get_value)
    assert position.get_value() == before
    assert root.get_focus() is row.download_button


@pytest.mark.usefixtures("in_english")
def test_a_language_downloaded_leaves_the_list_where_it_was_and_the_focus_on_its_neighbour(
    shown_page: tuple["PenfoldMoreLanguagesPage", Gtk.Adjustment], fake_downloads: list[FakeDownload]
) -> None:
    page, position = shown_page
    before = position.get_value()
    row = row_in_sight(page, position)
    available = rows_of(page.available_group)
    neighbour = available[available.index(row) + 1]
    root = page.get_root()
    assert root is not None

    click(row.download_button)
    fake_downloads[0].arrive()
    process_pending_events()
    wait_until_stable(position.get_value)
    assert row.get_title() in names(page.downloaded_group)
    assert position.get_value() == before
    assert root.get_focus() is neighbour


@pytest.mark.usefixtures("in_english")
def test_removing_the_last_language_shown_gives_the_focus_to_the_one_before(
    shown_page: tuple["PenfoldMoreLanguagesPage", Gtk.Adjustment], models_folder: Path
) -> None:
    page, _position = shown_page
    place(models_folder, "ukr", Accuracy.NORMAL)
    place(models_folder, "yid", Accuracy.NORMAL)
    page._place_rows()
    search(page, "an")  # English and Yiddish, around them, left out
    assert names(page.downloaded_group) == ["Spanish", "Ukrainian"]
    ukrainian = language_row(row_named(page.downloaded_group, "Ukrainian"))
    root = page.get_root()
    assert root is not None

    click(ukrainian.remove_button)
    assert "Ukrainian" in names(page.available_group)
    assert root.get_focus() is row_named(page.downloaded_group, "Spanish")
