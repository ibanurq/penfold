"""Editing pages from the side panel: the counter, the Delete key and the notice to undo."""

import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw, Gdk, Gtk

from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import make_pdf
from tests.test_sidebar import open_and_wait

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.document.document import OpenDocument
    from penfold.document.encryption import AesCbc
    from penfold.document.saving import SavePlan
    from penfold.ui.window import PenfoldWindow


@pytest.fixture
def window(application: "PenfoldApplication", tmp_path: Path) -> Iterator["PenfoldWindow"]:
    from penfold.ui.window import PenfoldWindow

    new_window = PenfoldWindow(application)
    new_window.set_default_size(1100, 750)
    new_window.present()
    open_and_wait(new_window, make_pdf(tmp_path / "five.pdf", page_count=5))
    yield new_window
    new_window.destroy()
    process_pending_events()


def select(window: "PenfoldWindow", *positions: int) -> None:
    selected = Gtk.Bitset.new_empty()
    for position in positions:
        selected.add(position)
    pages = window.pages_view
    pages.selection.set_selection(selected, Gtk.Bitset.new_range(0, pages.pages.get_n_items()))


def enabled(window: "PenfoldWindow", name: str) -> bool:
    action = window.lookup_action(name)
    assert action is not None
    return bool(action.get_enabled())


def test_the_counter_appears_with_pages_selected(window: "PenfoldWindow") -> None:
    pages = window.pages_view
    assert not pages.counter.get_visible()
    assert not enabled(window, "rotate-pages-left")
    select(window, 1, 3)
    assert (pages.counter.get_visible(), pages.counter.get_label()) == (True, "2 selected")
    assert not pages.counter.get_can_target()  # Clicks go through it to the thumbnails.
    assert enabled(window, "rotate-pages-left")
    assert enabled(window, "delete-pages")


def test_every_page_cannot_be_deleted(window: "PenfoldWindow") -> None:
    select(window, 0, 1, 2, 3, 4)
    assert enabled(window, "rotate-pages-right")
    assert not enabled(window, "delete-pages")


def test_turning_keeps_the_selection(window: "PenfoldWindow") -> None:
    document = window.document
    assert document is not None
    select(window, 1, 3)
    window.activate_action("win.rotate-pages-right", None)
    window.activate_action("win.rotate-pages-right", None)
    window.activate_action("win.rotate-pages-left", None)
    assert [page.rotation for page in document.pages] == [0, 90, 0, 90, 0]
    assert window.pages_view.selected_pages() == [1, 3]
    assert document.is_modified


def test_moved_pages_stay_selected(window: "PenfoldWindow") -> None:
    from penfold.document.commands.pages import MovePages

    document = window.document
    assert document is not None
    select(window, 3)
    document.execute(MovePages(document, [3], 0))
    assert window.pages_view.selected_pages() == [0]


def test_deleting_shows_a_notice_that_undoes_it(window: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch) -> None:
    toasts: list[Adw.Toast] = []
    monkeypatch.setattr(window.toast_overlay, "add_toast", toasts.append)
    document = window.document
    assert document is not None
    select(window, 0, 4)
    window.activate_action("win.delete-pages", None)
    assert document.page_count == 3
    assert window.pages_view.pages.get_n_items() == 3
    assert window.pages_view.selected_pages() == []
    assert not window.pages_view.counter.get_visible()
    assert toasts[0].get_title() == "2 pages deleted"
    toasts[0].emit("button-clicked")
    assert document.page_count == 5


def _focused_page(window: "PenfoldWindow") -> int | None:
    from penfold.ui.sidebar.pages_view import PageCell

    focus = window.get_focus()
    cell = focus.get_first_child() if focus is not None else None
    return cell.thumbnail.page if isinstance(cell, PageCell) else None


@pytest.mark.parametrize(("deleted", "focused"), [(4, 3), (2, 2)])
def test_deleting_the_focused_thumbnail_keeps_the_focus_there(
    window: "PenfoldWindow", deleted: int, focused: int
) -> None:
    pages = window.pages_view
    select(window, deleted)
    row = pages._cells[deleted].get_parent()
    assert row is not None
    row.grab_focus()  # as a click on the thumbnail does
    assert pages.has_focus_within
    window.activate_action("win.delete-pages", None)
    process_pending_events()
    assert _focused_page(window) == focused  # not the first, as GTK would do, scrolling up to it


def test_the_notice_goes_away_once_its_edit_is_undone(window: "PenfoldWindow") -> None:
    dismissed: list[bool] = []
    select(window, 0)
    window.activate_action("win.delete-pages", None)
    notice = window._edit_toast
    assert notice is not None
    notice[0].connect("dismissed", lambda _toast: dismissed.append(True))
    window.activate_action("win.undo", None)
    process_pending_events()
    assert window._edit_toast is None
    assert dismissed == [True]


def test_the_notice_does_not_undo_a_later_edit(window: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch) -> None:
    toasts: list[Adw.Toast] = []
    monkeypatch.setattr(window.toast_overlay, "add_toast", toasts.append)
    document = window.document
    assert document is not None
    select(window, 0)
    window.activate_action("win.delete-pages", None)
    assert toasts[0].get_title() == "Page deleted"
    select(window, 0)
    window.activate_action("win.rotate-pages-right", None)
    toasts[0].emit("button-clicked")
    assert (document.page_count, document.pages[0].rotation) == (4, 90)


def test_the_delete_key_deletes_the_selected_pages(window: "PenfoldWindow") -> None:
    document = window.document
    assert document is not None
    select(window, 2)
    assert window.sidebar_control._on_delete_key(window, None)
    assert document.page_count == 4
    assert not window.sidebar_control._on_delete_key(window, None)  # nothing selected any more


def test_the_delete_key_belongs_to_the_view_shown(window: "PenfoldWindow") -> None:
    from penfold.ui.sidebar import sidebar as sidebar_views

    document = window.document
    assert document is not None
    select(window, 2)
    window.sidebar.show_view(sidebar_views.BOOKMARKS)
    assert not window.sidebar_control._on_delete_key(window, None)
    assert document.page_count == 5


# Two rows of two thumbnails, 100 wide and 150 high, with gaps of 20 between them.
CELLS: dict[int, tuple[float, float, float, float]] = {
    0: (10, 10, 100, 150),
    1: (130, 10, 100, 150),
    2: (10, 180, 100, 150),
    3: (130, 180, 100, 150),
}


@pytest.mark.parametrize(
    ("x", "y", "expected"),
    [
        (20, 50, (0, True)),  # left half of the first thumbnail
        (100, 50, (0, False)),  # its right half
        (125, 50, (1, True)),  # the gap between the two: next to the nearer one
        (115, 50, (0, False)),
        (180, 170, (1, False)),  # between the rows, nearer the first one
        (180, 400, (3, False)),  # below the last thumbnail: after it
        (0, 250, (2, True)),  # to the left of a row: before its first thumbnail
    ],
)
def test_pages_dropped_anywhere_go_next_to_the_nearest_thumbnail(
    x: float, y: float, expected: tuple[int, bool]
) -> None:
    from penfold.ui.sidebar.pages_view import drop_place

    assert drop_place(CELLS, x, y) == expected


@pytest.mark.parametrize(
    ("page", "before", "expected"), [(1, True, 120), (0, False, 120), (0, True, 2), (1, False, 238), (2, True, 2)]
)
def test_the_line_goes_halfway_between_neighbours(page: int, before: bool, expected: float) -> None:
    from penfold.ui.sidebar.pages_view import drop_line_x

    assert drop_line_x(CELLS, page, before) == expected


def test_with_no_thumbnail_shown_there_is_nowhere_to_drop() -> None:
    from penfold.ui.sidebar.pages_view import drop_place

    assert drop_place({}, 10, 10) is None


def test_dropped_thumbnails_move_their_pages(window: "PenfoldWindow") -> None:
    document = window.document
    assert document is not None
    select(window, 0, 1)
    window.pages_view.emit("move-requested", [0, 1], 5)
    assert [page.source_index for page in document.pages] == [2, 3, 4, 0, 1]
    assert window.pages_view.selected_pages() == [3, 4]
    window.pages_view.emit("move-requested", [3], 3)
    assert not document.can_redo
    document.undo()
    assert [page.source_index for page in document.pages] == [0, 1, 2, 3, 4]
    assert not document.can_undo


def test_changes_are_marked_and_saving_clears_the_mark(window: "PenfoldWindow") -> None:
    import pikepdf

    from tests.gtk_helpers import wait_until

    document = window.document
    assert document is not None
    assert window.get_title() == "five.pdf — Penfold"
    select(window, 0)
    window.activate_action("win.rotate-pages-right", None)
    assert window.get_title() == "• five.pdf — Penfold"
    assert window.document_header.title_widget.get_title() == "• five.pdf"
    window.activate_action("win.save", None)
    wait_until(lambda: not document.is_modified)
    assert window.get_title() == "five.pdf — Penfold"
    with pikepdf.open(document.path) as pdf:
        assert pdf.pages[0].obj.Rotate == 90
    window.activate_action("win.undo", None)
    assert window.get_title() == "• five.pdf — Penfold"


def test_saving_to_another_file_makes_it_the_document(window: "PenfoldWindow", tmp_path: Path) -> None:
    from tests.gtk_helpers import wait_until

    document = window.document
    assert document is not None
    saved: list[bool] = []
    window.document_saving._write(document.save_plan(tmp_path / "copy.pdf"), saved.append)
    wait_until(lambda: bool(saved))
    assert saved == [True]
    assert window.get_title() == "copy.pdf — Penfold"


def test_a_failed_save_is_reported_and_keeps_the_changes(window: "PenfoldWindow", tmp_path: Path) -> None:
    from tests.gtk_helpers import wait_until

    document = window.document
    assert document is not None
    select(window, 0)
    window.activate_action("win.rotate-pages-right", None)
    saved: list[bool] = []
    window.document_saving._write(document.save_plan(tmp_path / "missing" / "copy.pdf"), saved.append)
    wait_until(lambda: bool(saved))
    assert saved == [False]
    assert document.is_modified
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, Adw.AlertDialog)
    assert dialog.get_heading() == "Could not save the file"
    dialog.force_close()


def test_an_unexpected_error_while_saving_is_reported_and_saving_can_be_tried_again(
    window: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.gtk_helpers import wait_until

    def broken(*_arguments: object) -> None:
        raise RuntimeError("unexpected")

    monkeypatch.setattr("penfold.document.saving._write_labels", broken)
    document = window.document
    assert document is not None
    select(window, 0)
    window.activate_action("win.rotate-pages-right", None)
    saved: list[bool] = []
    window.document_saving._write(document.save_plan(), saved.append)
    wait_until(lambda: bool(saved))
    assert saved == [False]
    assert document.is_modified
    assert (enabled(window, "save"), enabled(window, "save-as"), enabled(window, "print")) == (True, True, True)
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, Adw.AlertDialog)
    assert (dialog.get_heading(), dialog.get_body()) == ("Could not save the file", "")
    dialog.force_close()


def test_saving_over_a_file_another_program_has_open_says_what_to_do(
    window: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Windows, while another program has it open: closing it there remedies it."""
    from penfold.errors import FileInUseError
    from penfold.system import files
    from tests.gtk_helpers import wait_until

    def in_use(_new: Path, target: Path) -> None:
        raise FileInUseError(str(target))

    monkeypatch.setattr(files, "replace_file", in_use)
    document = window.document
    assert document is not None
    select(window, 0)
    window.activate_action("win.rotate-pages-right", None)
    saved: list[bool] = []
    window.document_saving._write(document.save_plan(), saved.append)
    wait_until(lambda: bool(saved))
    assert saved == [False]
    assert document.is_modified
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, Adw.AlertDialog)
    assert (dialog.get_heading(), dialog.get_body()) == (
        "Could not save the file",
        "Another program has it open. Close it in that program and save again.",
    )
    dialog.force_close()


def test_pdfs_that_deny_assembling_can_be_saved_but_not_rearranged(
    application: "PenfoldApplication", tmp_path: Path
) -> None:
    from penfold.ui.window import PenfoldWindow

    new_window = PenfoldWindow(application)
    new_window.present()
    open_and_wait(new_window, make_pdf(tmp_path / "locked.pdf", passwords=("owner", "")))
    assert enabled(new_window, "save")
    assert enabled(new_window, "save-as")
    assert not enabled(new_window, "add-pages")
    dialog = new_window.get_visible_dialog()
    if dialog is not None:
        dialog.force_close()
    new_window.destroy()
    process_pending_events()


def unsaved_question(window: "PenfoldWindow") -> Adw.AlertDialog:
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, Adw.AlertDialog)
    assert dialog.get_heading() == "Save Changes?"
    return dialog


def answer(question: Adw.AlertDialog, response: str) -> None:
    """Answer a question as its buttons do: the response, then the question closes."""
    question.emit("response", response)
    question.close()
    process_pending_events()


def make_change(window: "PenfoldWindow") -> None:
    select(window, 0)
    window.activate_action("win.rotate-pages-right", None)


def test_closing_without_changes_asks_nothing(application: "PenfoldApplication", tmp_path: Path) -> None:
    from penfold.ui.window import PenfoldWindow

    new_window = PenfoldWindow(application)
    new_window.present()
    open_and_wait(new_window, make_pdf(tmp_path / "plain.pdf"))
    new_window.close()
    process_pending_events()
    assert new_window not in application.get_windows()


def test_closing_with_changes_asks_and_cancel_keeps_the_window(window: "PenfoldWindow") -> None:
    make_change(window)
    window.close()
    answer(unsaved_question(window), "cancel")
    assert window.get_visible()
    assert window.document is not None
    assert window.document.is_modified


def test_discarding_closes_the_window_without_saving(window: "PenfoldWindow") -> None:
    document = window.document
    assert document is not None
    before = document.path.read_bytes()
    make_change(window)
    window.close()
    answer(unsaved_question(window), "discard")
    assert not window.get_visible()
    assert document.path.read_bytes() == before


def test_saving_from_the_question_saves_then_closes(window: "PenfoldWindow") -> None:
    import pikepdf

    from tests.gtk_helpers import wait_until

    path = window.document.path if window.document is not None else None
    assert path is not None
    make_change(window)
    window.close()
    answer(unsaved_question(window), "save")
    wait_until(lambda: not window.get_visible())
    with pikepdf.open(path) as pdf:
        assert pdf.pages[0].obj.Rotate == 90


class HeldSave:
    """The window's saves, held back until released (a big PDF takes a while), counting how many write at once.

    Also what is written as saving does: pages extracted, and the PDF to print.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Hold back the saves of every window until release is set."""
        from penfold.ui import document_saving, extraction, printing

        self._save = document_saving.save
        self._lock = threading.Lock()
        self.running = 0
        self.most_at_once = 0
        self.release = threading.Event()
        for module in (document_saving, extraction, printing):
            monkeypatch.setattr(module, "save", self._held)

    def _held(self, plan: "SavePlan", aes: "AesCbc | None" = None) -> int:
        with self._lock:
            self.running += 1
            self.most_at_once = max(self.most_at_once, self.running)
        try:
            self.release.wait(10)
            return self._save(plan, aes)
        finally:
            with self._lock:
                self.running -= 1


@pytest.fixture
def held_save(monkeypatch: pytest.MonkeyPatch) -> Iterator[HeldSave]:
    held = HeldSave(monkeypatch)
    yield held
    held.release.set()


def start_saving(window: "PenfoldWindow", held_save: HeldSave) -> None:
    """Ctrl+S, the save still writing."""
    window.activate_action("win.save", None)
    wait_until(lambda: held_save.running == 1)


def test_closing_while_saving_waits_for_the_save_and_asks_nothing(window: "PenfoldWindow", held_save: HeldSave) -> None:
    import pikepdf

    path = window.document.path if window.document is not None else None
    assert path is not None
    make_change(window)
    start_saving(window, held_save)
    window.close()
    process_pending_events()
    assert window.get_visible_dialog() is None
    assert window.get_visible()
    held_save.release.set()
    wait_until(lambda: not window.get_visible())
    assert held_save.most_at_once == 1
    with pikepdf.open(path) as pdf:
        assert pdf.pages[0].obj.Rotate == 90


def test_closing_while_saving_asks_once_saved_about_what_changed_meanwhile(
    window: "PenfoldWindow", held_save: HeldSave
) -> None:
    make_change(window)
    start_saving(window, held_save)
    make_change(window)
    window.close()
    process_pending_events()
    assert window.get_visible_dialog() is None
    held_save.release.set()
    wait_until(lambda: held_save.running == 0 and window.get_visible_dialog() is not None)
    answer(unsaved_question(window), "cancel")
    assert window.get_visible()
    assert held_save.most_at_once == 1


def test_closing_while_a_save_fails_says_so_and_keeps_the_window(
    window: "PenfoldWindow", held_save: HeldSave, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As when Save in the question fails: closing again asks."""

    def broken(*_arguments: object) -> None:
        raise RuntimeError("unexpected")

    monkeypatch.setattr("penfold.document.saving._write_labels", broken)
    make_change(window)
    start_saving(window, held_save)
    window.close()
    process_pending_events()
    assert window.get_visible_dialog() is None
    held_save.release.set()
    wait_until(lambda: window.get_visible_dialog() is not None)
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, Adw.AlertDialog)
    assert dialog.get_heading() == "Could not save the file"
    dialog.force_close()
    process_pending_events()
    assert window.get_visible()
    assert window.get_visible_dialog() is None


def test_closing_while_saving_a_copy_waits_for_it(window: "PenfoldWindow", held_save: HeldSave, tmp_path: Path) -> None:
    """Without changes, too: the copy (Save As) is being written."""
    document = window.document
    assert document is not None
    window.document_saving._write(document.save_plan(tmp_path / "copy.pdf"), None)
    wait_until(lambda: held_save.running == 1)
    window.close()
    process_pending_events()
    assert window.get_visible()
    held_save.release.set()
    wait_until(lambda: not window.get_visible())
    assert (tmp_path / "copy.pdf").exists()


def test_quitting_while_saving_waits_for_the_save(window: "PenfoldWindow", held_save: HeldSave) -> None:
    application = window.get_application()
    assert application is not None
    make_change(window)
    start_saving(window, held_save)
    application.activate_action("quit", None)
    process_pending_events()
    assert window.get_visible_dialog() is None
    assert window.get_visible()
    held_save.release.set()
    wait_until(lambda: not window.get_visible())
    assert held_save.most_at_once == 1


def test_asked_twice_while_saving_only_the_last_goes_on(window: "PenfoldWindow", held_save: HeldSave) -> None:
    """Opening another PDF, then closing the window, for example: the window closes."""
    answers: list[str] = []
    make_change(window)
    start_saving(window, held_save)
    window.document_saving.confirm_discard(lambda proceed: answers.append(f"first {proceed}"))
    window.document_saving.confirm_discard(lambda proceed: answers.append(f"last {proceed}"))
    process_pending_events()
    assert answers == ["first False"]
    assert window.get_visible_dialog() is None
    held_save.release.set()
    wait_until(lambda: len(answers) == 2)
    assert answers == ["first False", "last True"]


def close_and_save_from_the_question(window: "PenfoldWindow", held_save: HeldSave) -> None:
    """Ctrl+W with a change, and Save in the question: the save still writing."""
    make_change(window)
    window.close()
    answer(unsaved_question(window), "save")
    wait_until(lambda: held_save.running == 1)


def test_asked_while_the_question_saves_only_the_last_goes_on(
    window: "PenfoldWindow", held_save: HeldSave, tmp_path: Path
) -> None:
    """What Save in the question went on to waits for the save as the rest: a PDF dropped meanwhile replaces it."""
    from gi.repository import Gdk, Gio

    other = make_pdf(tmp_path / "other.pdf", page_count=2)
    close_and_save_from_the_question(window, held_save)
    files = Gdk.FileList.new_from_list([Gio.File.new_for_path(str(other))])
    assert window.document_opening._on_drop(Gtk.DropTarget(), files, 0, 0)
    process_pending_events()
    assert window.document is not None
    assert window.document.file_name == "five.pdf"
    held_save.release.set()
    wait_until(lambda: window.document is not None and window.document.file_name == "other.pdf")
    assert window.get_visible()


def test_quitting_again_while_the_question_saves_goes_on_quitting(
    window: "PenfoldWindow", held_save: HeldSave, tmp_path: Path
) -> None:
    """Ctrl+Q, Save in the first window, and Ctrl+Q again while it is written: the second window asks, as usual."""
    from penfold.ui.window import PenfoldWindow

    application = window.get_application()
    assert application is not None
    other = PenfoldWindow(application)
    other.present()
    open_and_wait(other, make_pdf(tmp_path / "other.pdf"))
    make_change(window)
    make_change(other)
    first, last = (each for each in application.get_windows() if isinstance(each, PenfoldWindow))
    application.activate_action("quit", None)
    process_pending_events()
    answer(unsaved_question(first), "save")
    wait_until(lambda: held_save.running == 1)
    application.activate_action("quit", None)
    process_pending_events()
    held_save.release.set()
    wait_until(lambda: not first.get_visible())
    process_pending_events()
    answer(unsaved_question(last), "discard")
    assert not last.get_visible()
    other.destroy()


def test_changed_while_the_question_saves_asks_again_once_saved(window: "PenfoldWindow", held_save: HeldSave) -> None:
    """A page turned while Save in the question writes is not lost: closing asks about it."""
    close_and_save_from_the_question(window, held_save)
    make_change(window)
    held_save.release.set()
    wait_until(lambda: window.get_visible_dialog() is not None or not window.get_visible())
    assert window.get_visible()
    answer(unsaved_question(window), "cancel")
    assert window.get_visible()
    assert window.document is not None
    assert window.document.is_modified


def test_quitting_asks_in_each_window_with_changes_and_cancel_stops(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.ui.window import PenfoldWindow

    application = window.get_application()
    assert application is not None
    other = PenfoldWindow(application)
    other.present()
    open_and_wait(other, make_pdf(tmp_path / "other.pdf"))
    make_change(window)
    application.activate_action("quit", None)
    process_pending_events()
    answer(unsaved_question(window), "cancel")
    assert window.get_visible()
    application.activate_action("quit", None)
    process_pending_events()
    answer(unsaved_question(window), "discard")
    assert not window.get_visible()
    assert not other.get_visible()


def test_quitting_with_a_dialogue_open_closes_the_dialogue_and_the_window_stays(window: "PenfoldWindow") -> None:
    """As closing the window does with libadwaita: the dialogue closes as Esc closes it, keeping what was chosen."""
    from penfold.ui.dialogs.properties_dialog import PenfoldPropertiesDialog
    from tests.gtk_helpers import wait_until

    application = window.get_application()
    document = window.document
    assert application is not None
    assert document is not None
    window.activate_action("win.properties", None)
    process_pending_events()
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldPropertiesDialog)
    dialog.document_group._entries["title"].set_text("New title")
    application.activate_action("quit", None)
    wait_until(lambda: window.get_visible_dialog() is None)
    assert window.get_visible()
    assert (document.title, document.is_modified) == ("New title", True)
    application.activate_action("quit", None)
    process_pending_events()
    answer(unsaved_question(window), "cancel")
    assert window.get_visible()


def properties_with_a_title(window: "PenfoldWindow") -> Adw.Dialog:
    """Properties open, with a title written in it: it becomes a change of the document when the dialogue closes."""
    from penfold.ui.dialogs.properties_dialog import PenfoldPropertiesDialog

    window.activate_action("win.properties", None)
    process_pending_events()
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldPropertiesDialog)
    dialog.document_group._entries["title"].set_text("New title")
    return dialog


def title_kept_unsaved(window: "PenfoldWindow", document: "OpenDocument") -> None:
    """The window still shows the document, with the title written in Properties as a change, and nothing asked."""
    wait_until(lambda: window.get_visible_dialog() is None)
    process_pending_events()
    assert window.get_visible()
    assert window.get_visible_dialog() is None
    assert window.document is document
    assert (document.title, document.is_modified) == ("New title", True)


def test_a_pdf_dropped_with_a_dialogue_open_closes_the_dialogue_and_the_document_stays(
    window: "PenfoldWindow", tmp_path: Path
) -> None:
    """As closing the window does: the dialogue closes, keeping what was written in it; dropping again asks."""
    from gi.repository import Gdk, Gio

    document = window.document
    assert document is not None
    other = make_pdf(tmp_path / "other.pdf", page_count=2)
    files = Gdk.FileList.new_from_list([Gio.File.new_for_path(str(other))])
    properties_with_a_title(window)
    assert window.document_opening._on_drop(Gtk.DropTarget(), files, 0, 0)
    assert window.document is document
    title_kept_unsaved(window, document)
    assert window.document_opening._on_drop(Gtk.DropTarget(), files, 0, 0)
    answer(unsaved_question(window), "cancel")
    assert window.document is document


def test_open_with_a_dialogue_open_closes_the_dialogue_and_chooses_nothing(
    application: "PenfoldApplication", window: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ctrl+O reaches the window while Properties has no cursor: as above, and Open… again asks first."""
    from tests.test_open_windows import Chooser

    shown: list[str] = []
    monkeypatch.setattr("penfold.application.pdf_file_dialog", lambda _title: Chooser(shown))
    monkeypatch.setattr(application, "get_active_window", lambda: window)
    document = window.document
    assert document is not None
    properties_with_a_title(window)
    application.activate_action("open", None)
    process_pending_events()
    assert shown == []
    title_kept_unsaved(window, document)
    application.activate_action("open", None)
    process_pending_events()
    answer(unsaved_question(window), "cancel")
    assert shown == []


def saved_with_properties_open(window: "PenfoldWindow", held_save: HeldSave) -> Adw.Dialog:
    """Properties opened, and a title written, while the save is written; then the save ends."""
    dialog = properties_with_a_title(window)
    held_save.release.set()
    wait_until(lambda: window.document is not None and not window.document.is_modified)
    process_pending_events()
    return dialog


def test_closing_while_saving_does_not_close_over_a_dialogue_opened_meanwhile(
    window: "PenfoldWindow", held_save: HeldSave
) -> None:
    """Ctrl+S, Ctrl+W (it waits), then Properties: once saved, the window stays, and the dialogue; closing asks."""
    document = window.document
    assert document is not None
    make_change(window)
    start_saving(window, held_save)
    window.close()
    process_pending_events()
    dialog = saved_with_properties_open(window, held_save)
    assert window.get_visible()
    assert window.get_visible_dialog() is dialog
    dialog.close()
    title_kept_unsaved(window, document)
    window.close()
    process_pending_events()
    answer(unsaved_question(window), "cancel")
    assert window.get_visible()


def test_save_in_the_question_does_not_close_over_a_dialogue_opened_meanwhile(
    window: "PenfoldWindow", held_save: HeldSave
) -> None:
    document = window.document
    assert document is not None
    close_and_save_from_the_question(window, held_save)
    wait_until(lambda: window.get_visible_dialog() is None)
    dialog = saved_with_properties_open(window, held_save)
    assert window.get_visible_dialog() is dialog
    dialog.close()
    title_kept_unsaved(window, document)


def test_quitting_while_saving_stops_at_a_dialogue_opened_meanwhile(
    window: "PenfoldWindow", held_save: HeldSave, tmp_path: Path
) -> None:
    """As Cancel in the question: quitting stops, and the next window is not asked."""
    from penfold.ui.window import PenfoldWindow

    application = window.get_application()
    assert application is not None
    other = PenfoldWindow(application)
    other.present()
    open_and_wait(other, make_pdf(tmp_path / "other.pdf"))
    first, last = (each for each in application.get_windows() if isinstance(each, PenfoldWindow))
    document = first.document
    assert document is not None
    make_change(first)
    make_change(last)
    start_saving(first, held_save)
    application.activate_action("quit", None)
    process_pending_events()
    dialog = saved_with_properties_open(first, held_save)
    assert first.get_visible_dialog() is dialog
    dialog.close()
    title_kept_unsaved(first, document)
    assert last.get_visible()
    assert last.get_visible_dialog() is None
    other.destroy()


def extracting(window: "PenfoldWindow", held_save: HeldSave, monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
    """Pages 1 and 2 extracted, and deleted after, into a folder (chosen at once): the file still being written."""
    from penfold.ui.dialogs.extract_pages_dialog import PagesToExtract
    from penfold.ui.extraction import PageExtraction

    monkeypatch.setattr(PageExtraction, "start", lambda job: job.extract_into(folder))
    window.page_actions.extract_pages(PagesToExtract([0, 1], separate=False, delete_after=True))
    wait_until(lambda: held_save.running == 1)


def test_closing_while_extracting_pages_waits_for_the_file_and_asks_about_the_pages_deleted(
    window: "PenfoldWindow", held_save: HeldSave, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """As for a save: closing at once left the file unwritten, and the pages to delete after were not deleted."""
    extracting(window, held_save, monkeypatch, tmp_path)
    window.close()
    process_pending_events()
    assert window.get_visible()
    assert window.get_visible_dialog() is None
    held_save.release.set()
    wait_until(lambda: window.get_visible_dialog() is not None or not window.get_visible())
    answer(unsaved_question(window), "cancel")
    assert window.get_visible()
    assert window.document is not None
    assert window.document.page_count == 3
    assert (tmp_path / "five_extracted.pdf").exists()


def test_closing_while_extracting_pages_that_cannot_be_written_says_so_and_keeps_the_window(
    window: "PenfoldWindow", held_save: HeldSave, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def broken(*_arguments: object) -> None:
        raise RuntimeError("unexpected")

    monkeypatch.setattr("penfold.document.saving._write_labels", broken)
    extracting(window, held_save, monkeypatch, tmp_path)
    window.close()
    process_pending_events()
    assert window.get_visible()
    held_save.release.set()
    wait_until(lambda: window.get_visible_dialog() is not None)
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, Adw.AlertDialog)
    assert dialog.get_heading() == "Could not extract the pages"
    dialog.force_close()
    process_pending_events()
    assert window.get_visible()
    assert window.document is not None
    assert window.document.page_count == 5


def test_closing_while_printing_waits_for_the_printing(
    window: "PenfoldWindow", held_save: HeldSave, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Closing at once closed what the PDF to print was read from: the print dialogue never came, without a word."""
    from penfold.ui.printing import DocumentPrinting

    printings: list[DocumentPrinting] = []
    monkeypatch.setattr(DocumentPrinting, "_show_print_dialog", lambda printing, _path: printings.append(printing))
    window.activate_action("win.print", None)  # Without annotations nothing is asked: the PDF is prepared at once
    wait_until(lambda: held_save.running == 1)
    window.close()
    process_pending_events()
    assert window.get_visible()
    held_save.release.set()
    wait_until(lambda: bool(printings))
    process_pending_events()
    assert window.get_visible()  # The print dialogue is open
    printings[0]._on_done(Gtk.PrintOperation(), Gtk.PrintOperationResult.APPLY)
    wait_until(lambda: not window.get_visible())


@pytest.mark.parametrize("failing", ["folder", "plan"])
def test_closing_after_a_print_that_could_not_start_closes(
    window: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    """The folder for the PDF to print not made (a full disk), or the PDF not taken: closing waited for ever for it."""
    import errno
    import tempfile

    from penfold.document.document import OpenDocument

    def fails(*_arguments: object, **_keywords: object) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    if failing == "folder":
        monkeypatch.setattr(tempfile, "mkdtemp", fails)
    else:
        monkeypatch.setattr(OpenDocument, "print_plan", fails)
    with pytest.raises(OSError, match="No space"):
        window.document_saving.open_print_dialog()  # As Print does: it only logs the error.
    monkeypatch.undo()
    window.close()
    process_pending_events()
    assert not window.get_visible()


def reader_acts(window: "PenfoldWindow", kind: Gdk.EventType = Gdk.EventType.BUTTON_PRESS) -> None:
    """A click (or a key pressed…) in the window, as the window sees it first, before anything in it answers it."""
    event = SimpleNamespace(get_event_type=lambda: kind)
    watching = SimpleNamespace(get_current_event=lambda: event)  # As the window's controller gives it.
    window.document_saving._on_event(watching, None)  # type: ignore[arg-type]


def test_the_window_sees_every_key_and_click_before_anything_in_it(window: "PenfoldWindow") -> None:
    assert any(
        isinstance(controller, Gtk.EventControllerLegacy)
        and controller.get_propagation_phase() == Gtk.PropagationPhase.CAPTURE
        for controller in window.observe_controllers()
    )


def saved(window: "PenfoldWindow", held_save: HeldSave) -> None:
    """The save held back ends, and the window has heard it."""
    held_save.release.set()
    wait_until(lambda: window.document is not None and not window.document.is_modified)
    process_pending_events()


def test_closing_while_saving_does_not_close_over_a_comment_being_written(
    window: "PenfoldWindow", held_save: HeldSave
) -> None:
    """Ctrl+S, Ctrl+W (it waits), then a click with Comment and a note being written: once saved, the window stays."""
    from gi.repository import GLib

    from penfold.ui.annotation_toolbar import Tool
    from tests.test_comments import click

    make_change(window)
    start_saving(window, held_save)
    window.close()
    process_pending_events()
    window.activate_action("win.annotation-tool", GLib.Variant.new_string(Tool.COMMENT.value))
    reader_acts(window)
    popover = click(window, 0, 200, 300)
    popover.text_view.get_buffer().set_text("A note being written")
    saved(window, held_save)
    assert window.get_visible()
    assert popover.get_visible()


def test_closing_while_saving_does_not_close_over_a_folder_being_chosen(
    window: "PenfoldWindow", held_save: HeldSave, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Ctrl+S, Ctrl+W (it waits), then Extract Pages…: once saved, the window stays; the folder chosen after gets them.

    Closing went on with the folder chooser open: the pages were never written, and the error went to the closed window.
    """
    from penfold.ui.dialogs.extract_pages_dialog import PagesToExtract
    from penfold.ui.extraction import PageExtraction

    jobs: list[PageExtraction] = []

    def choosing(job: PageExtraction) -> None:
        jobs.append(job)  # The folder chooser is open.

    monkeypatch.setattr(PageExtraction, "start", choosing)
    make_change(window)
    start_saving(window, held_save)
    window.close()
    process_pending_events()
    reader_acts(window)  # The click on Extract Pages…
    window.page_actions.extract_pages(PagesToExtract([0, 1], separate=False, delete_after=False))
    saved(window, held_save)
    assert window.get_visible()
    jobs[0].extract_into(tmp_path)
    wait_until((tmp_path / "five_extracted.pdf").exists)


def test_quitting_while_saving_stops_once_the_reader_acts_in_the_window(
    window: "PenfoldWindow", held_save: HeldSave, tmp_path: Path
) -> None:
    """As Cancel in the question: the window stays, and the next one is not asked."""
    from penfold.ui.window import PenfoldWindow

    application = window.get_application()
    assert application is not None
    other = PenfoldWindow(application)
    other.present()
    open_and_wait(other, make_pdf(tmp_path / "other.pdf"))
    first, last = (each for each in application.get_windows() if isinstance(each, PenfoldWindow))
    make_change(first)
    make_change(last)
    start_saving(first, held_save)
    application.activate_action("quit", None)
    process_pending_events()
    reader_acts(first, Gdk.EventType.KEY_PRESS)
    saved(first, held_save)
    assert first.get_visible()
    assert first.get_visible_dialog() is None
    assert last.get_visible()
    assert last.get_visible_dialog() is None
    other.destroy()


def test_closing_while_saving_goes_on_over_what_is_not_the_reader_acting(
    window: "PenfoldWindow", held_save: HeldSave
) -> None:
    """A click before Ctrl+W, a key or a button released, the pointer moved, the wheel: once saved, it closes."""
    make_change(window)
    start_saving(window, held_save)
    reader_acts(window)
    window.close()
    process_pending_events()
    for kind in (
        Gdk.EventType.KEY_RELEASE,
        Gdk.EventType.BUTTON_RELEASE,
        Gdk.EventType.MOTION_NOTIFY,
        Gdk.EventType.SCROLL,
    ):
        reader_acts(window, kind)
    held_save.release.set()
    wait_until(lambda: not window.get_visible())


def test_a_pdf_dropped_on_a_changed_document_asks_first(window: "PenfoldWindow", tmp_path: Path) -> None:
    from gi.repository import Gdk, Gio

    other = make_pdf(tmp_path / "other.pdf", page_count=2)
    make_change(window)
    files = Gdk.FileList.new_from_list([Gio.File.new_for_path(str(other))])
    assert window.document_opening._on_drop(Gtk.DropTarget(), files, 0, 0)
    answer(unsaved_question(window), "discard")
    assert window.document is not None
    assert window.document.file_name == "other.pdf"
