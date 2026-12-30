"""The "Merge Files" dialogue and merging from the window."""

import threading
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from gi.repository import Adw, Gdk, Gio, GObject, Gtk

from penfold.document.commands.pages import RotatePages
from penfold.document.image_files import read_picture
from penfold.document.image_pages import make_image_pages
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import make_pdf
from tests.test_adding_pages import outlined_pdf
from tests.test_document_window import open_and_wait
from tests.test_image_files import picture, tiff_of, written

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.document.document import MergeOrder
    from penfold.ui.dialogs.merge_dialog import PenfoldMergeDialog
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


def files(tmp_path: Path) -> list[Path]:
    return [
        make_pdf(tmp_path / "one.pdf", page_count=2),
        make_pdf(tmp_path / "locked.pdf", passwords=("owner", "")),
        make_pdf(tmp_path / "two.pdf", page_count=3),
    ]


def names(dialog: "PenfoldMergeDialog") -> list[str]:
    return [file.path.name for file in dialog.files]


def test_the_list_shows_the_pdfs_and_which_cannot_be_merged(
    application: "PenfoldApplication",  # noqa: ARG001
    tmp_path: Path,
) -> None:
    from penfold.ui.dialogs.merge_dialog import PenfoldMergeDialog

    dialog = PenfoldMergeDialog()
    assert not dialog.merge_button.get_sensitive()
    dialog.add_files(files(tmp_path))
    assert names(dialog) == ["one.pdf", "locked.pdf", "two.pdf"]
    rows = [dialog.file_list.get_row_at_index(index) for index in range(3)]
    assert [row.get_subtitle() for row in rows if isinstance(row, Adw.ActionRow)] == [
        "2 pages",
        "Cannot be merged",
        "3 pages",
    ]
    assert dialog.total_label.get_label() == "2 files · 5 pages in total"
    assert dialog.merge_button.get_sensitive()
    request = dialog.request
    assert [file.path.name for file in request.files] == ["one.pdf", "two.pdf"]  # the protected one is left out
    assert request.proposed == tmp_path / "merged.pdf"
    assert (request.bookmark_per_file, request.keep_bookmarks) == (True, True)


def test_the_pdfs_that_cannot_be_read_are_told_of_together_each_with_why(
    window: "PenfoldWindow", tmp_path: Path
) -> None:
    """In one message, whose heading counts them, short enough for one line; each by its name in the body."""
    from penfold.ui.dialogs.merge_dialog import PenfoldMergeDialog

    (tmp_path / "empty.pdf").write_bytes(b"")
    (tmp_path / "page.pdf").write_text("<html><body>Not found</body></html>")
    (tmp_path / "broken.pdf").write_bytes(b"%PDF-1.7\nnothing else")
    dialog = PenfoldMergeDialog()
    dialog.present(window)
    unreadable = [tmp_path / name for name in ("empty.pdf", "page.pdf", "broken.pdf")]
    dialog.add_files([make_pdf(tmp_path / "one.pdf"), *unreadable])
    assert names(dialog) == ["one.pdf"]
    message = window.get_visible_dialog()
    assert isinstance(message, Adw.AlertDialog)
    assert message.get_heading() == "Could not add 3 files"
    assert message.get_body().splitlines() == [
        "“empty.pdf”: it is empty",
        "“page.pdf”: it is neither a PDF nor an image that Penfold can read",
        "“broken.pdf”: it is damaged",
    ]


def test_the_files_that_are_neither_pdfs_nor_images_are_told_of_too(window: "PenfoldWindow", tmp_path: Path) -> None:
    """None is left out in silence, among many others; one is a PDF by how it starts, whatever its name."""
    from penfold.ui.dialogs.merge_dialog import PenfoldMergeDialog

    (tmp_path / "photo.jpg").write_bytes(b"\xff\xd8\xff")
    (tmp_path / "budget.pdf.lnk").write_bytes(b"L\0\0\0")  # A shortcut to a PDF, on Windows.
    (tmp_path / "folder").mkdir()
    scan = make_pdf(tmp_path / "scan.pdf").rename(tmp_path / "scan")
    capitals = make_pdf(tmp_path / "CAPITALS.PDF")
    given = [tmp_path / "photo.jpg", scan, tmp_path / "budget.pdf.lnk", capitals, tmp_path / "folder"]
    dropped = [Gio.File.new_for_path(str(path)) for path in given] + [Gio.File.new_for_uri("https://example.com/a.pdf")]
    dialog = PenfoldMergeDialog()
    dialog.present(window)
    assert dialog._on_files_dropped(None, Gdk.FileList.new_from_list(dropped), 0, 0)  # type: ignore[arg-type]
    assert names(dialog) == ["scan", "CAPITALS.PDF"]
    message = window.get_visible_dialog()
    assert isinstance(message, Adw.AlertDialog)
    assert message.get_heading() == "Could not add 4 files"
    reason = "it is neither a PDF nor an image that Penfold can read"
    assert message.get_body().splitlines() == [
        "“a.pdf”: it could not be read",
        f"“photo.jpg”: {reason}",
        f"“budget.pdf.lnk”: {reason}",
        f"“folder”: {reason}",
    ]


def test_files_are_reordered_and_removed(application: "PenfoldApplication", tmp_path: Path) -> None:  # noqa: ARG001
    from penfold.ui.dialogs.merge_dialog import PenfoldMergeDialog

    dialog = PenfoldMergeDialog()
    dialog.add_files(files(tmp_path))
    dialog.move_file(0, 3)  # to the end
    assert names(dialog) == ["locked.pdf", "two.pdf", "one.pdf"]
    dialog.move_file(2, 0)
    assert names(dialog) == ["one.pdf", "locked.pdf", "two.pdf"]
    dialog.remove_file(2)
    assert names(dialog) == ["one.pdf", "locked.pdf"]
    assert not dialog.merge_button.get_sensitive()  # merging needs two files that can be merged


def order(dialog: "PenfoldMergeDialog") -> "MergeOrder":
    return dialog.request.order


def two_sides(tmp_path: Path, fronts: int = 3, backs: int = 3) -> list[Path]:
    return [
        make_pdf(tmp_path / "fronts.pdf", page_count=fronts),
        make_pdf(tmp_path / "backs.pdf", page_count=backs),
    ]


def test_the_pages_of_two_files_can_alternate_the_second_backwards(
    application: "PenfoldApplication",  # noqa: ARG001
    tmp_path: Path,
) -> None:
    from penfold.document.document import MergeOrder
    from penfold.ui.dialogs.merge_dialog import PenfoldMergeDialog

    dialog = PenfoldMergeDialog()
    assert not dialog.alternate_row.get_sensitive()
    dialog.add_files(two_sides(tmp_path))
    assert dialog.alternate_row.get_sensitive()
    # Off until it is asked for: the files go one after another, each with its bookmark.
    assert not dialog.alternate_row.get_active()
    assert not dialog.reverse_row.get_sensitive()
    assert dialog.bookmark_per_file_row.get_sensitive()
    assert (dialog.request.order, dialog.request.bookmark_per_file) == (MergeOrder.ONE_AFTER_ANOTHER, True)
    dialog.alternate_row.set_active(True)
    assert dialog.reverse_row.get_sensitive()
    assert not dialog.bookmark_per_file_row.get_sensitive()
    assert order(dialog) is MergeOrder.ALTERNATING_REVERSED
    # No file has a place of its own to lead to, whatever its switch says; their own bookmarks can be kept.
    assert dialog.bookmark_per_file_row.get_active()
    assert (dialog.request.bookmark_per_file, dialog.request.keep_bookmarks) == (False, True)
    dialog.reverse_row.set_active(False)
    assert order(dialog) is MergeOrder.ALTERNATING


def test_only_two_files_alternate_and_the_choice_comes_back_with_them(
    application: "PenfoldApplication",  # noqa: ARG001
    tmp_path: Path,
) -> None:
    """With one or with three it is off, whatever was chosen; a file that cannot be merged does not count."""
    from penfold.document.document import MergeOrder
    from penfold.ui.dialogs.merge_dialog import PenfoldMergeDialog

    dialog = PenfoldMergeDialog()
    dialog.add_files([*two_sides(tmp_path), make_pdf(tmp_path / "locked.pdf", passwords=("owner", ""))])
    assert dialog.alternate_row.get_sensitive()
    dialog.alternate_row.set_active(True)
    dialog.add_files([make_pdf(tmp_path / "third.pdf")])
    assert not dialog.alternate_row.get_sensitive()
    assert not dialog.alternate_row.get_active()
    assert dialog.bookmark_per_file_row.get_sensitive()
    assert order(dialog) is MergeOrder.ONE_AFTER_ANOTHER
    dialog.remove_file(3)
    assert dialog.alternate_row.get_active()
    dialog.remove_file(1)  # The backs were the wrong file…
    assert not dialog.alternate_row.get_active()
    dialog.add_files([make_pdf(tmp_path / "right.pdf")])  # …and the right one takes its place.
    assert order(dialog) is MergeOrder.ALTERNATING_REVERSED
    # Switched off by hand, it stays off.
    dialog.alternate_row.set_active(False)
    dialog.move_file(0, 2)
    assert not dialog.alternate_row.get_active()


def test_two_files_with_different_pages_are_told_of_only_if_they_alternate(
    window: "PenfoldWindow", tmp_path: Path
) -> None:
    """In the color of a warning, not dimmed as a description is: that takes names from inside libadwaita."""
    from penfold.ui.dialogs.merge_dialog import PenfoldMergeDialog

    dialog = PenfoldMergeDialog()
    dialog.present(window)
    dialog.add_files(two_sides(tmp_path, fronts=3, backs=2))
    assert not dialog.pages_group.get_description()
    dialog.alternate_row.set_active(True)
    warning = "The files do not have the same number of pages"
    assert dialog.pages_group.get_description() == warning
    assert dialog.merge_button.get_sensitive()  # they can be merged all the same
    [label] = [label for label in labels_in(dialog.pages_group) if label.get_label() == warning]
    assert "dimmed" in label.get_css_classes()
    parent = label.get_parent()
    assert parent is not None
    assert "labels" in parent.get_css_classes()
    dialog.remove_file(1)
    assert not dialog.pages_group.get_description()
    dialog.add_files([make_pdf(tmp_path / "all.pdf", page_count=3)])
    assert dialog.alternate_row.get_active()
    assert not dialog.pages_group.get_description()


def labels_in(widget: Gtk.Widget) -> Iterator[Gtk.Label]:
    """The labels inside a widget, however deep."""
    child = widget.get_first_child()
    while child is not None:
        if isinstance(child, Gtk.Label):
            yield child
        yield from labels_in(child)
        child = child.get_next_sibling()


@pytest.mark.parametrize(("backwards", "expected"), [(True, [0, 5, 1, 4, 2, 3]), (False, [0, 3, 1, 4, 2, 5])])
def test_the_window_shows_the_pages_alternated(
    window: "PenfoldWindow", tmp_path: Path, backwards: bool, expected: list[int]
) -> None:
    """From the start, not only once a page is edited: what is done to a page seen goes to that page."""
    from penfold.ui.dialogs.merge_dialog import PenfoldMergeDialog
    from penfold.ui.sidebar import sidebar

    window.document_opening.merge_files(two_sides(tmp_path))
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldMergeDialog)
    dialog.alternate_row.set_active(True)
    dialog.reverse_row.set_active(backwards)
    dialog.merge_button.emit("clicked")
    document, renderer = window.document, window.renderer
    assert document is not None
    assert renderer is not None
    assert [page.source_index for page in document.pages] == expected
    assert [page.source for page in renderer.layout.pages] == expected
    # Without bookmarks, the panel shows the pages, in their new order.
    assert document.bookmarks == []
    assert window.sidebar.visible_view == sidebar.PAGES


def test_merging_shows_the_new_document_with_its_bookmarks(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from penfold.document.document import PdfToMerge
    from penfold.ui.dialogs.merge_dialog import MergeRequest
    from penfold.ui.sidebar import sidebar

    files = [PdfToMerge(outlined_pdf(tmp_path / "one.pdf")), PdfToMerge(make_pdf(tmp_path / "two.pdf"))]
    window.document_opening.merge(files, MergeRequest(files, True, True))
    document = window.document
    assert document is not None
    assert (document.page_count, document.file_name, document.is_modified) == (8, "merged.pdf", True)
    assert window.sidebar.visible_view == sidebar.BOOKMARKS
    assert window.get_title() == "• merged.pdf — Penfold"
    saved_as: list[bool] = []
    monkeypatch.setattr(window.document_saving, "save_as", lambda *_arguments: saved_as.append(True))
    window.document_saving.save()
    assert saved_as == [True]  # a new document is saved where the user says


def test_pdfs_whose_pages_cannot_be_prepared_for_drawing_are_not_merged(
    window: "PenfoldWindow", tmp_path: Path
) -> None:
    """As when Poppler counts fewer pages than pikepdf: it says they could not be merged, not a file not saved yet."""
    from penfold.document.document import PdfToMerge
    from penfold.ui.dialogs.merge_dialog import MergeRequest
    from tests.sample_pdfs import make_miscounted_pdf

    open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    files = [PdfToMerge(make_pdf(tmp_path / "one.pdf")), PdfToMerge(make_miscounted_pdf(tmp_path / "short.pdf"))]
    window.document_opening.merge(files, MergeRequest(files, True, True))
    message = window.get_visible_dialog()
    assert isinstance(message, Adw.AlertDialog)
    assert message.get_heading() == "Could not merge the files"
    message.force_close()
    assert window.document is not None
    assert window.document.file_name == "plain.pdf"


def test_merge_asks_first_about_unsaved_changes(window: "PenfoldWindow", tmp_path: Path) -> None:
    open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    document = window.document
    assert document is not None
    document.execute(RotatePages(document, [0], 90))
    window.document_opening.merge_files([])
    assert isinstance(window.get_visible_dialog(), Adw.AlertDialog)


def test_several_pdfs_dropped_open_merge_with_them(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.ui.dialogs.merge_dialog import PenfoldMergeDialog

    paths = [make_pdf(tmp_path / "one.pdf"), make_pdf(tmp_path / "two.pdf")]
    dropped = Gdk.FileList.new_from_list([Gio.File.new_for_path(str(path)) for path in paths])
    assert window.document_opening._on_drop(None, dropped, 0, 0)  # type: ignore[arg-type]
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldMergeDialog)
    assert names(dialog) == ["one.pdf", "two.pdf"]


def test_the_files_left_out_of_those_dropped_on_the_window_are_told_of_in_it(
    window: "PenfoldWindow", tmp_path: Path
) -> None:
    """Not in a window apart, which could stay behind."""
    (tmp_path / "notes.txt").write_text("not a PDF")
    paths = [make_pdf(tmp_path / "one.pdf"), tmp_path / "notes.txt", make_pdf(tmp_path / "two.pdf")]
    dropped = Gdk.FileList.new_from_list([Gio.File.new_for_path(str(path)) for path in paths])
    assert window.document_opening._on_drop(None, dropped, 0, 0)  # type: ignore[arg-type]
    message = window.get_visible_dialog()
    assert isinstance(message, Adw.AlertDialog)
    assert (message.get_heading(), message.get_body()) == (
        "Could not add 1 file",
        "“notes.txt”: it is neither a PDF nor an image that Penfold can read",
    )
    message.force_close()


def close_unreadable_drop(window: "PenfoldWindow") -> None:
    """Check that the message shown is the one of a drop that cannot be read, and close it."""
    message = window.get_visible_dialog()
    assert isinstance(message, Adw.AlertDialog)
    assert (message.get_heading(), message.get_body()) == (
        "Could not read what you dropped",
        "If it is on a phone or inside a compressed file, copy it to a folder on the computer first.",
    )
    message.force_close()


def test_something_dropped_without_files_is_told_of_and_logged(
    window: "PenfoldWindow", caplog: pytest.LogCaptureFixture
) -> None:
    """On the window or on the dialogue; GTK gives a list without files, as Windows' of a phone, as None."""
    from penfold.ui.dialogs.merge_dialog import PenfoldMergeDialog

    nothing = GObject.Value(Gdk.FileList.__gtype__).get_value()
    assert nothing is None
    assert not window.document_opening._on_drop(Gtk.DropTarget(), nothing, 0, 0)
    close_unreadable_drop(window)
    dialog = PenfoldMergeDialog()
    dialog.present(window)
    assert not dialog._on_files_dropped(Gtk.DropTarget(), nothing, 0, 0)
    close_unreadable_drop(window)
    assert names(dialog) == []
    assert window.get_visible_dialog() is dialog
    assert [record.getMessage() for record in caplog.records] == ["Something was dropped, but GTK gave no files"] * 2


def test_a_file_without_a_path_dropped_on_the_window_is_told_of(window: "PenfoldWindow") -> None:
    dropped = Gdk.FileList.new_from_list([Gio.File.new_for_uri("https://example.com/a.pdf")])
    assert not window.document_opening._on_drop(Gtk.DropTarget(), dropped, 0, 0)
    close_unreadable_drop(window)


def takers_of_files(window: "PenfoldWindow", x: float, y: float) -> list[Gtk.Widget]:
    """The widgets that take files dropped on a point of the window."""
    takers = []
    widget = window.pick(x, y, Gtk.PickFlags.DEFAULT)
    while widget is not None:
        controllers = widget.observe_controllers()
        for controller in (controllers.get_item(position) for position in range(controllers.get_n_items())):
            formats = controller.get_formats() if isinstance(controller, Gtk.DropTarget) else None
            if formats is not None and formats.contain_gtype(Gdk.FileList.__gtype__):
                takers.append(widget)
        widget = widget.get_parent()
    return takers


def test_a_drag_does_not_reach_the_window_with_a_dialogue_open(window: "PenfoldWindow") -> None:
    """The window would see it come in, but not end, and the next file dropped would be lost."""
    wait_until(lambda: window.get_height() > 0)
    points = [(20, window.get_height() - 20), (window.get_width() / 2, window.get_height() / 2)]
    wait_until(lambda: all(len(takers_of_files(window, *point)) == 1 for point in points))
    dialog = Adw.Dialog(child=Gtk.Label(label="Anything"), content_width=300, content_height=300)
    dialog.present(window)
    wait_until(lambda: window.pick(*points[1], Gtk.PickFlags.DEFAULT) is dialog.get_child())
    assert [takers_of_files(window, *point) for point in points] == [[], []]
    dialog.force_close()
    wait_until(lambda: all(len(takers_of_files(window, *point)) == 1 for point in points))


def test_merge_is_an_action_of_the_application(application: "PenfoldApplication") -> None:
    assert application.lookup_action("merge") is not None


def test_with_permissions_ignored_every_pdf_without_password_can_be_merged(
    application: "PenfoldApplication",  # noqa: ARG001
    tmp_path: Path,
) -> None:
    from penfold import config
    from penfold.ui.dialogs.merge_dialog import PenfoldMergeDialog

    settings = Gio.Settings(schema_id=config.APP_ID)
    settings.set_boolean("respect-permissions", False)
    try:
        dialog = PenfoldMergeDialog()
        dialog.add_files(files(tmp_path))
        assert [file.page_count for file in dialog.files] == [2, 3, 3]
        assert dialog.total_label.get_label() == "3 files · 8 pages in total"
    finally:
        settings.reset("respect-permissions")


# With images.


def merging_dialog(window: "PenfoldWindow", paths: list[Path]) -> "PenfoldMergeDialog":
    """The dialogue open in the window, with some files in the list."""
    from penfold.ui.dialogs.merge_dialog import PenfoldMergeDialog

    window.document_opening.merge_files(paths)
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldMergeDialog)
    return dialog


def scan(path: Path) -> Path:
    """A TIFF with two pages, and a smaller copy of the first."""
    return tiff_of(path, [picture(), picture("L"), picture()], [2, 1, 2])


def test_without_files_the_list_says_what_to_do(window: "PenfoldWindow", tmp_path: Path) -> None:
    """Also after taking the last one out of it."""
    dialog = merging_dialog(window, [])

    def says_it() -> bool:
        labels = [label for label in labels_in(dialog.file_list) if label.get_label().startswith("Drag PDFs or images")]
        return any(label.get_mapped() for label in labels)

    wait_until(says_it)
    dialog.add_files([make_pdf(tmp_path / "one.pdf")])
    wait_until(lambda: not says_it())
    dialog.remove_file(0)
    wait_until(says_it)


def test_the_list_shows_the_images_with_their_pages(window: "PenfoldWindow", tmp_path: Path) -> None:
    """An image alone can be merged, not a PDF alone. It is an image by its content, whatever its name."""
    photo = written(tmp_path, picture(), "photo.jpg").rename(tmp_path / "photo.of.the.beach")
    dialog = merging_dialog(window, [make_pdf(tmp_path / "one.pdf")])
    assert not dialog.merge_button.get_sensitive()
    dialog.add_files([scan(tmp_path / "scan.tif"), photo])
    assert [(file.path.name, file.page_count, file.is_image) for file in dialog.files] == [
        ("one.pdf", 3, False),
        ("scan.tif", 2, True),
        ("photo.of.the.beach", 1, True),
    ]
    assert dialog.total_label.get_label() == "3 files · 6 pages in total"
    dialog.remove_file(0)
    dialog.remove_file(0)
    assert dialog.merge_button.get_sensitive()
    assert dialog.request.proposed == tmp_path / "photo.of.the.pdf"
    dialog.remove_file(0)
    assert not dialog.merge_button.get_sensitive()


def test_images_and_pdfs_are_merged(window: "PenfoldWindow", tmp_path: Path) -> None:
    paths = [written(tmp_path, picture(), "photo.jpg"), make_pdf(tmp_path / "one.pdf"), scan(tmp_path / "scan.tif")]
    dialog = merging_dialog(window, paths)
    dialog.merge_button.emit("clicked")
    assert not dialog.merge_button.get_sensitive()  # Asked once.
    assert not dialog.scrolled.get_sensitive()
    wait_until(lambda: window.document is not None)
    document = window.document
    assert document is not None
    assert (document.page_count, document.file_name) == (6, "merged.pdf")
    assert [bookmark.title for bookmark in document.bookmarks] == ["photo", "one", "scan"]
    assert window.get_visible_dialog() is None


def test_an_image_alone_keeps_its_name(window: "PenfoldWindow", tmp_path: Path) -> None:
    merging_dialog(window, [written(tmp_path, picture(), "photo.jpg")]).merge_button.emit("clicked")
    wait_until(lambda: window.document is not None)
    assert window.document is not None
    assert (window.document.page_count, window.document.path) == (1, tmp_path / "photo.pdf")
    assert window.document.is_modified  # Not saved yet.


def test_the_pages_of_two_images_alternate(window: "PenfoldWindow", tmp_path: Path) -> None:
    """The fronts and the backs of some sheets, as a scanner leaves them in two TIFF."""
    dialog = merging_dialog(window, [scan(tmp_path / "fronts.tif"), scan(tmp_path / "backs.tif")])
    dialog.alternate_row.set_active(True)
    dialog.merge_button.emit("clicked")
    wait_until(lambda: window.document is not None)
    assert window.document is not None
    assert [page.source_index for page in window.document.pages] == [0, 3, 1, 2]


class SlowPages:
    """Stands for making the pages of the images: it stops at each until it is told to go on."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Put it in the place of what makes them."""
        self.go_on = threading.Semaphore(0)
        self.ended = threading.Event()
        self.folder: Path | None = None

        def read_slowly(*arguments: Any) -> Any:
            assert self.go_on.acquire(timeout=10)
            return read_picture(*arguments)

        def make_slowly(files: Any, folder: Path, **options: Any) -> Any:
            self.folder = folder
            try:
                return make_image_pages(files, folder, **options)
            finally:
                self.ended.set()

        monkeypatch.setattr("penfold.document.image_pages.read_picture", read_slowly)
        monkeypatch.setattr("penfold.ui.image_converting.make_image_pages", make_slowly)


def test_images_that_take_a_moment_show_how_far_they_went(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages = SlowPages(monkeypatch)
    dialog = merging_dialog(window, [scan(tmp_path / "scan.tif"), written(tmp_path, picture(), "photo.jpg")])
    dialog.merge_button.emit("clicked")
    wait_until(lambda: dialog.views.get_visible_child_name() == "progress")
    wait_until(lambda: dialog.progress.image_label.get_label() == "Image 1 of 3")
    pages.go_on.release()
    wait_until(lambda: dialog.progress.image_label.get_label() == "Image 2 of 3")
    assert dialog.progress.progress_bar.get_fraction() == pytest.approx(1 / 3)
    pages.go_on.release(2)
    # The bar shows full a moment, before the dialogue closes.
    wait_until(lambda: dialog.progress.progress_bar.get_fraction() == 1 or window.document is not None)
    assert dialog.progress.progress_bar.get_fraction() == 1
    wait_until(lambda: window.document is not None)
    document = window.document
    assert document is not None
    assert document.page_count == 3
    assert pages.folder is not None
    assert not pages.folder.exists()


@pytest.mark.parametrize("by_button", [True, False])
def test_cancelled_nothing_is_merged(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch, by_button: bool
) -> None:
    pages = SlowPages(monkeypatch)
    dialog = merging_dialog(window, [scan(tmp_path / "scan.tif")])
    dialog.merge_button.emit("clicked")
    wait_until(lambda: dialog.views.get_visible_child_name() == "progress")
    if by_button:
        dialog.progress.cancel_button.emit("clicked")
    else:
        dialog.close()  # With Esc.
    wait_until(lambda: window.get_visible_dialog() is None)
    pages.go_on.release(2)
    wait_until(lambda: pages.ended.is_set() and pages.folder is not None and not pages.folder.exists())
    assert window.document is None


def test_an_image_damaged_is_told_of_by_its_name(window: "PenfoldWindow", tmp_path: Path) -> None:
    path = written(tmp_path, picture(), "photo.png")
    path.write_bytes(path.read_bytes()[:80])  # It starts as an image, so it is listed.
    dialog = merging_dialog(window, [make_pdf(tmp_path / "one.pdf"), path])
    dialog.merge_button.emit("clicked")
    wait_until(lambda: isinstance(window.get_visible_dialog(), Adw.AlertDialog))
    message = window.get_visible_dialog()
    assert isinstance(message, Adw.AlertDialog)
    assert (message.get_heading(), message.get_body()) == (
        "Could not merge the files",
        "“photo.png”: it could not be read",
    )
    assert window.document is None


def test_anything_unexpected_with_the_images_is_told(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_arguments: object, **_options: object) -> None:
        message = "no space left"
        raise OSError(message)

    monkeypatch.setattr("penfold.ui.image_converting.make_image_pages", fail)
    merging_dialog(window, [written(tmp_path, picture(), "photo.jpg")]).merge_button.emit("clicked")
    wait_until(lambda: isinstance(window.get_visible_dialog(), Adw.AlertDialog))
    message = window.get_visible_dialog()
    assert isinstance(message, Adw.AlertDialog)
    assert (message.get_heading(), message.get_body()) == ("Could not merge the files", "")


@pytest.mark.parametrize("name", ["photo.jpg", "scan.tif"])
def test_an_image_dropped_opens_merge_with_it(window: "PenfoldWindow", tmp_path: Path, name: str) -> None:
    from penfold.ui.dialogs.merge_dialog import PenfoldMergeDialog

    dropped = Gdk.FileList.new_from_list([Gio.File.new_for_path(str(written(tmp_path, picture(), name)))])
    assert window.document_opening._on_drop(None, dropped, 0, 0)  # type: ignore[arg-type]
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldMergeDialog)
    assert names(dialog) == [name]
