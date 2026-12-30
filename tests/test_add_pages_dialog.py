"""The "Add Pages" dialogue and adding pages from the window."""

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw

from penfold.document.commands.pages import RotatePages
from penfold.document.pages import PaperSize
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import make_pdf
from tests.test_document_window import action_enabled, open_and_wait
from tests.test_image_files import picture, written
from tests.test_image_pages import pdf_of
from tests.test_merge_dialog import SlowPages, scan

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.dialogs.add_pages_dialog import PenfoldAddPagesDialog
    from penfold.ui.window import PenfoldWindow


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
    page_count: int, current_page: int, selected: list[int], page_label: Callable[[int], str] | None = None
) -> "PenfoldAddPagesDialog":
    from penfold.ui.dialogs.add_pages_dialog import PenfoldAddPagesDialog

    return PenfoldAddPagesDialog(page_count, current_page, selected, page_label)


def test_without_selection_it_proposes_the_end(application: "PenfoldApplication") -> None:  # noqa: ARG001
    dialog = make_dialog(10, 3, [])
    assert dialog.end_check.get_active()
    assert dialog.page_spin.get_value_as_int() == 4  # the page being read
    assert not dialog.add_button.get_sensitive()  # no file chosen yet
    dialog.blank_check.set_active(True)
    assert dialog.add_button.get_sensitive()
    assert dialog.choice.position == 10
    assert dialog.choice.source is PaperSize.A4


def test_with_pages_selected_it_proposes_after_the_last_one(application: "PenfoldApplication") -> None:  # noqa: ARG001
    dialog = make_dialog(10, 0, [2, 7, 4])
    assert dialog.after_check.get_active()
    assert dialog.page_spin.get_value_as_int() == 8
    dialog.choose_file(Path("/some/where/other.pdf"))
    assert dialog.choice.position == 8  # before the page after the eighth
    assert dialog.choice.source == Path("/some/where/other.pdf")
    assert dialog.file_row.get_subtitle() == "other.pdf"


def test_an_image_can_be_chosen(window: "PenfoldWindow", tmp_path: Path) -> None:
    """It is one by its content; chosen before, it is not what is added if it is a blank page."""
    path = written(tmp_path, picture(), "photo.jpg").rename(tmp_path / "photo")
    dialog = make_dialog(10, 0, [])
    dialog.present(window)
    dialog.choose_file(path)
    assert dialog.add_button.get_sensitive()
    assert (dialog.choice.source, dialog.choice.is_image) == (path, True)
    assert dialog.file_row.get_subtitle() == "photo"
    dialog.blank_check.set_active(True)
    assert (dialog.choice.source, dialog.choice.is_image) == (PaperSize.A4, False)
    dialog.choose_file(make_pdf(tmp_path / "plain.pdf"))
    assert not dialog.choice.is_image


def test_choosing_a_size_or_a_page_chooses_its_option(application: "PenfoldApplication") -> None:  # noqa: ARG001
    dialog = make_dialog(5, 0, [])
    dialog.size_dropdown.set_selected(1)
    assert dialog.blank_check.get_active()
    assert dialog.choice.source is PaperSize.LETTER
    dialog.page_spin.set_value(2)
    assert dialog.after_check.get_active()
    dialog.start_check.set_active(True)
    assert dialog.choice.position == 0


def test_the_window_adds_the_chosen_pages(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.ui.dialogs.add_pages_dialog import PagesToAdd

    open_and_wait(window, make_pdf(tmp_path / "plain.pdf", page_count=3))
    document = window.document
    assert document is not None
    assert action_enabled(window, "add-pages")
    window.page_actions.add_pages(PagesToAdd(make_pdf(tmp_path / "two.pdf", page_count=2), 1))
    assert document.page_count == 5
    assert window.document_view.current_page == 1
    window.page_actions.add_pages(PagesToAdd(PaperSize.A5, 5))
    assert document.page_count == 6
    notice = window._edit_toast
    assert notice is not None
    assert notice[0].get_title() == "Blank page added"
    dismissed: list[bool] = []
    notice[0].connect("dismissed", lambda _toast: dismissed.append(True))
    window.activate_action("win.undo", None)
    process_pending_events()
    assert document.page_count == 5
    assert (window._edit_toast, dismissed) == (None, [True])  # The notice goes away with what it announced.


@pytest.mark.parametrize(
    ("name", "heading", "body"),
    [
        ("locked.pdf", "Could not add the pages", "The user access permissions of “locked.pdf” do not allow it."),
        ("missing.pdf", "Could not read the file", "It no longer exists or has been moved."),
        ("notes.pdf", "This file is not a PDF", ""),
    ],
)
def test_the_window_says_why_pages_cannot_be_added(
    window: "PenfoldWindow", tmp_path: Path, name: str, heading: str, body: str
) -> None:
    """In a heading short enough for one line, without the name of the file, which the user has just chosen."""
    from penfold.ui.dialogs.add_pages_dialog import PagesToAdd

    open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    if name == "locked.pdf":
        make_pdf(tmp_path / name, passwords=("owner", ""))
    elif name == "notes.pdf":
        (tmp_path / name).write_text("Notes, saved with the name of a PDF")
    window.page_actions.add_pages(PagesToAdd(tmp_path / name, 0))
    assert window.document is not None
    assert window.document.page_count == 3
    message = window.get_visible_dialog()
    assert isinstance(message, Adw.AlertDialog)
    assert (message.get_heading(), message.get_body()) == (heading, body)


def test_a_pdf_whose_pages_cannot_be_prepared_for_drawing_is_not_added(window: "PenfoldWindow", tmp_path: Path) -> None:
    """As when Poppler counts fewer pages than pikepdf: nothing of it is left behind to fail later."""
    from penfold.ui.dialogs.add_pages_dialog import PagesToAdd
    from tests.sample_pdfs import make_miscounted_pdf

    open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    document = window.document
    assert document is not None
    window.page_actions.add_pages(PagesToAdd(make_miscounted_pdf(tmp_path / "short.pdf", 3, counted=2), 0))
    assert (document.page_count, document.is_modified) == (3, False)
    message = window.get_visible_dialog()
    assert isinstance(message, Adw.AlertDialog)
    assert message.get_heading() == "This PDF is damaged"
    message.force_close()
    window.page_actions.add_pages(PagesToAdd(make_pdf(tmp_path / "two.pdf", page_count=2), 3))
    assert document.page_count == 5


def adding_dialog(window: "PenfoldWindow", path: Path) -> "PenfoldAddPagesDialog":
    """The dialogue open in the window, with a file chosen."""
    from penfold.ui.dialogs.add_pages_dialog import PenfoldAddPagesDialog

    window.activate_action("win.add-pages", None)
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldAddPagesDialog)
    dialog.choose_file(path)
    return dialog


@pytest.mark.parametrize(("position", "size"), [(0, (595, 420)), (1, (595, 420)), (2, (842, 595))])
def test_an_image_is_a_page_as_big_as_the_one_before(
    window: "PenfoldWindow", tmp_path: Path, position: int, size: tuple[int, int]
) -> None:
    """At the start, as the first; as it is shown, turned in the document too."""
    from penfold.document.page_frame import PageFrame

    path = pdf_of(tmp_path / "sizes.pdf", PaperSize.A5.value, PaperSize.A4.value)
    assert open_and_wait(window, path)
    document = window.document
    assert document is not None
    document.execute(RotatePages(document, [0], 90))
    dialog = adding_dialog(window, written(tmp_path, picture(), "photo.jpg"))
    if position == 0:
        dialog.start_check.set_active(True)
    else:
        dialog.after_check.set_active(True)
        dialog.page_spin.set_value(position)
    dialog.add_button.emit("clicked")
    assert not dialog.add_button.get_sensitive()  # Asked once.
    wait_until(lambda: document.page_count == 3)
    page = PageFrame.of(document.sources.pdf(1).pages[0])
    assert (round(page.size[0]), round(page.size[1])) == size
    assert document.pages[position].source_index == 2
    assert window.document_view.current_page == position
    assert [bookmark.title for bookmark in document.bookmarks] == ["photo"]
    assert window._edit_toast is not None
    assert window._edit_toast[0].get_title() == "1 page added"
    assert window.get_visible_dialog() is None
    window.activate_action("win.undo", None)
    assert document.page_count == 2


def test_an_image_that_takes_a_moment_can_be_cancelled(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages = SlowPages(monkeypatch)
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    dialog = adding_dialog(window, scan(tmp_path / "scan.tif"))
    dialog.add_button.emit("clicked")
    wait_until(lambda: dialog.views.get_visible_child_name() == "progress")
    wait_until(lambda: dialog.progress.image_label.get_label() == "Image 1 of 2")
    dialog.progress.cancel_button.emit("clicked")
    wait_until(lambda: window.get_visible_dialog() is None)
    pages.go_on.release(2)
    wait_until(lambda: pages.ended.is_set() and pages.folder is not None and not pages.folder.exists())
    assert window.document is not None
    assert (window.document.page_count, window.document.is_modified) == (3, False)


def test_the_window_says_that_an_image_cannot_be_added(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    path = written(tmp_path, picture(), "photo.png")
    path.write_bytes(path.read_bytes()[:80])  # It starts as an image, so it can be chosen.

    def message_on_adding() -> tuple[str | None, str | None]:
        adding_dialog(window, path).add_button.emit("clicked")
        wait_until(lambda: isinstance(window.get_visible_dialog(), Adw.AlertDialog))
        message = window.get_visible_dialog()
        assert isinstance(message, Adw.AlertDialog)
        message.force_close()
        return message.get_heading(), message.get_body()

    assert message_on_adding() == ("Could not read the file", "")

    def fail(*_arguments: object, **_options: object) -> None:
        message = "no space left"
        raise OSError(message)

    monkeypatch.setattr("penfold.ui.image_converting.make_image_pages", fail)
    assert message_on_adding() == ("Could not add the pages", "")


def test_pages_cannot_be_added_to_a_protected_pdf(window: "PenfoldWindow", tmp_path: Path) -> None:
    open_and_wait(window, make_pdf(tmp_path / "locked.pdf", passwords=("owner", "")))
    assert not action_enabled(window, "add-pages")


def test_with_page_labels_the_label_of_the_page_is_shown(application: "PenfoldApplication") -> None:  # noqa: ARG001
    labels = ["i", "ii", "1", "2", "3"]
    dialog = make_dialog(5, 0, [3], labels.__getitem__)
    assert dialog.after_row.get_subtitle() == "Page 2 (4 of 5)"
    dialog.page_spin.set_value(1)
    assert dialog.after_row.get_subtitle() == "Page i (1 of 5)"
    assert make_dialog(5, 0, [3]).after_row.get_subtitle() in {None, ""}  # nothing without labels
