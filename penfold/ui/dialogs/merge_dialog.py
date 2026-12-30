"""The "Merge Files" dialogue: the files to merge, in order, how their pages follow each other, and their bookmarks.

Files are added with the button or dropped on the dialogue; only PDFs and images are listed, and a message names the
others. Encrypted PDFs stay in the list, in red, so it is clear that they will be left out. At least two files that can
be merged are needed, or an image: alone, it is made a PDF.

The pages of two files can alternate, one of each in turn: the first has the fronts of some sheets and the second their
backs, as a scanner that reads one side leaves them, from the last sheet to the first unless told otherwise. If they do
not have the same number of pages, a line says so, and they can be merged all the same.

Making the pages of the images may take a moment: the dialogue stays meanwhile, showing how far they went, and whoever
merges the files closes it (finish) at the end.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import partial
from gettext import gettext as _
from gettext import ngettext
from pathlib import Path
from typing import ClassVar, cast

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

from penfold import config
from penfold.document.document import MergeOrder, PdfToMerge
from penfold.document.image_pages import ImageToMerge, count_image_pages
from penfold.document.sources import count_pages, needs_password, starts_as_pdf
from penfold.errors import (
    AssemblyNotAllowedError,
    DocumentOpenError,
    ImageOpenError,
    NotPdfError,
    PasswordRequiredError,
)
from penfold.ui.autoscroll import DragAutoscroll
from penfold.ui.dialogs.image_progress import PenfoldImageProgress
from penfold.ui.dialogs.password_question import password_question
from penfold.ui.file_dialogs import pdf_or_image_file_dialog
from penfold.ui.given_files import dropped_files, paths_of
from penfold.ui.open_failure import file_reason, unreadable_drop
from penfold.ui.preferences_dialog import RESPECT_PERMISSIONS_KEY

PDF_SUFFIX = ".pdf"
DROP_ABOVE = "drop-above"
DROP_BELOW = "drop-below"
# How many files can have their pages alternated, no more and no fewer.
FILES_TO_ALTERNATE = 2
PROGRESS = "progress"


@dataclass(frozen=True)
class FileToMerge:
    """A file in the list: its path and how many pages it has; None for a PDF that cannot be merged.

    A PDF with an open password keeps the one typed for it.
    """

    path: Path
    page_count: int | None
    password: str = field(default="", repr=False)
    is_image: bool = False


@dataclass(frozen=True)
class MergeRequest:
    """What the user chose: the files that can be merged, in order, and how their pages and bookmarks are kept."""

    files: Sequence[PdfToMerge | ImageToMerge]
    bookmark_per_file: bool
    keep_bookmarks: bool
    order: MergeOrder = MergeOrder.ONE_AFTER_ANOTHER

    @property
    def proposed(self) -> Path:
        """The file proposed to save them merged, in the folder of the first; one alone, an image, keeps its name."""
        first = self.files[0].path
        return first.with_suffix(PDF_SUFFIX) if len(self.files) == 1 else first.parent / _("merged.pdf")


class DraggedFile(GObject.Object):
    """A row of the list being dragged to another place, by its position."""

    __gtype_name__ = "PenfoldDraggedFile"

    def __init__(self, position: int) -> None:
        """Remember which row is dragged."""
        super().__init__()
        self.position = position


@Gtk.Template(resource_path=f"{config.RESOURCE_BASE_PATH}/ui/dialogs/merge_dialog.ui")
class PenfoldMergeDialog(Adw.Dialog):
    """Asks which files to merge, in which order; "merge-requested" is emitted with a MergeRequest.

    It stays, without letting anything else be chosen, until whoever merges them closes it (finish).
    """

    __gtype_name__ = "PenfoldMergeDialog"
    __gsignals__: ClassVar = {
        "merge-requested": (GObject.SignalFlags.RUN_FIRST, None, (GObject.TYPE_PYOBJECT,)),
    }

    views: Gtk.Stack = Gtk.Template.Child()
    merge_button: Gtk.Button = Gtk.Template.Child()
    scrolled: Gtk.ScrolledWindow = Gtk.Template.Child()
    file_list: Gtk.ListBox = Gtk.Template.Child()
    total_label: Gtk.Label = Gtk.Template.Child()
    pages_group: Adw.PreferencesGroup = Gtk.Template.Child()
    alternate_row: Adw.SwitchRow = Gtk.Template.Child()
    reverse_row: Adw.SwitchRow = Gtk.Template.Child()
    bookmark_per_file_row: Adw.SwitchRow = Gtk.Template.Child()
    keep_bookmarks_row: Adw.SwitchRow = Gtk.Template.Child()
    progress: PenfoldImageProgress = Gtk.Template.Child()

    def __init__(self) -> None:
        """Prepare an empty list."""
        super().__init__()
        self.files: list[FileToMerge] = []
        # The files given but not added yet: one with a password waits for it, and those after it.
        self._to_add: list[Path] = []
        # The files left out because they could not be read or are neither PDFs nor images, each by its name and why.
        self._unreadable: list[str] = []
        self._respect_permissions = True
        # Whether to alternate the pages, as chosen: kept while there are not two files, when it is off and grey.
        self._alternate_chosen = False
        # A file dropped on another row, moved when its drag ends: its position and the one it goes before.
        self._pending_move: tuple[int, int] | None = None
        placeholder = Gtk.Label(
            label=_("Drag PDFs or images here, or click “Add Files…”"),
            wrap=True,
            justify=Gtk.Justification.CENTER,
            margin_top=48,
            margin_bottom=48,
            margin_start=12,
            margin_end=12,
        )
        placeholder.add_css_class("dim-label")
        self.file_list.set_placeholder(placeholder)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", self._on_files_dropped)
        self.add_controller(drop)
        # One target for the whole list, as for the thumbnails: one per row made GTK warn as a drag crossed them.
        rows_drop = Gtk.DropTarget.new(DraggedFile, Gdk.DragAction.MOVE)
        rows_drop.connect("motion", self._on_row_motion)
        rows_drop.connect("leave", lambda _target: self._mark_drop(None))
        rows_drop.connect("drop", self._on_row_drop)
        self.file_list.add_controller(rows_drop)
        self._marked_row: Gtk.ListBoxRow | None = None
        DragAutoscroll(self.scrolled)
        self._show_files()

    @property
    def request(self) -> MergeRequest:
        """What is chosen now."""
        files = [
            ImageToMerge(file.path) if file.is_image else PdfToMerge(file.path, file.password)
            for file in self.files
            if file.page_count is not None
        ]
        order = MergeOrder.ONE_AFTER_ANOTHER
        if self.alternate_row.get_active():
            order = MergeOrder.ALTERNATING_REVERSED if self.reverse_row.get_active() else MergeOrder.ALTERNATING
        # Alternated, no file has a place of its own to lead to.
        bookmark_per_file = self.bookmark_per_file_row.get_active() and order is MergeOrder.ONE_AFTER_ANOTHER
        return MergeRequest(files, bookmark_per_file, self.keep_bookmarks_row.get_active(), order)

    def show_progress(self, done: int, count: int) -> None:
        """Show the progress view, with how many images are made pages of how many."""
        if self.views.get_visible_child_name() != PROGRESS:
            # As tall as its content, not as the list of files.
            self.set_follows_content_size(True)
            self.views.set_visible_child_name(PROGRESS)
        self.progress.show_progress(done, count)

    def show_done(self) -> None:
        """Show the bar full: every image is made pages."""
        self.progress.show_done()

    def finish(self) -> None:
        """Close the dialogue: what was chosen is about to be merged, or could not be."""
        self.force_close()

    def add_files(self, paths: list[Path], without_path: Sequence[str] = ()) -> None:
        """Add PDFs and images at the end of the list; a message says which files are left out, and why.

        They are those that cannot be read, among them the ones without a path, given by their names, and those that are
        neither PDFs nor images. With all of them told, no one takes for merged a file that is not. The dialogue must be
        shown already: its messages show in it.

        A PDF whose permissions do not let it be merged is listed as such, unless they are ignored. A PDF with an open
        password is added once it is typed, one at a time; Cancel leaves it out.
        """
        self._respect_permissions = Gio.Settings(schema_id=config.APP_ID).get_boolean(RESPECT_PERMISSIONS_KEY)
        self._to_add += paths
        self._unreadable += [file_reason(name, DocumentOpenError(name)) for name in without_path]
        self._add_next()

    def _add_next(self) -> None:
        """Add the files waiting, until one asks for its password; at the end, say which were left out."""
        while self._to_add:
            path = self._to_add.pop(0)
            # Only how it starts tells of a file with another name (a PDF without extension is one): qpdf would read a
            # long video whole, looking for a PDF in it.
            starts_well = starts_as_pdf(path)
            if not starts_well and self._add_image(path):
                continue
            if path.suffix.lower() != PDF_SUFFIX and not starts_well:
                self._unreadable.append(file_reason(path.name, NotPdfError(str(path))))
                continue
            if needs_password(path):
                self._show_files()
                password_question(path.name, partial(self._add_file, path), self._add_next).present(self)
                return
            self._add_file(path)
        self._show_files()
        if self._unreadable:
            count = len(self._unreadable)
            heading = ngettext("Could not add {count} file", "Could not add {count} files", count).format(count=count)
            body = "\n".join(self._unreadable)
            self._unreadable = []
            self._show_message(heading, body)

    def _show_message(self, heading: str, body: str) -> None:
        """Tell something in a message with OK, over the dialogue."""
        message = Adw.AlertDialog(heading=heading, body=body, default_response="ok", close_response="ok")
        message.add_response("ok", _("_OK"))
        message.present(self)

    def _add_image(self, path: Path) -> bool:
        """Add an image to the list; False if it is not one that Penfold can read."""
        try:
            page_count = count_image_pages(path)
        except ImageOpenError:
            return False
        self.files.append(FileToMerge(path, page_count, is_image=True))
        return True

    def _add_file(self, path: Path, password: str = "") -> bool:
        """Add a PDF to the list, read with its password; False if the password is wrong (then the next waits)."""
        try:
            page_count = count_pages(path, respect_permissions=self._respect_permissions, password=password)
        except PasswordRequiredError:
            return False
        except AssemblyNotAllowedError:
            self.files.append(FileToMerge(path, None))
        except DocumentOpenError as error:
            self._unreadable.append(file_reason(path.name, error))
        else:
            self.files.append(FileToMerge(path, page_count, password))
        if password:
            # The question closes once it is answered; the files after this one are added then.
            GLib.idle_add(self._add_next_later)
        return True

    def _add_next_later(self) -> bool:
        self._add_next()
        return GLib.SOURCE_REMOVE

    def remove_file(self, position: int) -> None:
        """Take a file out of the list."""
        del self.files[position]
        self._show_files()

    def move_file(self, position: int, before: int) -> None:
        """Move a file to just before the one at another position (the length of the list: to the end)."""
        moved = self.files.pop(position)
        self.files.insert(before - 1 if before > position else before, moved)
        self._show_files()

    def _show_files(self) -> None:
        """List the files again, with the total, what can be done with their pages and Merge as they now are."""
        # One by one: remove_all takes away the text shown without files too.
        while (row := self.file_list.get_row_at_index(0)) is not None:
            self.file_list.remove(row)
        for position, file in enumerate(self.files):
            self.file_list.append(self._row(position, file))
        mergeable = [file.page_count for file in self.files if file.page_count is not None]
        has_images = any(file.is_image for file in self.files)
        files = ngettext("{count} file", "{count} files", len(mergeable)).format(count=len(mergeable))
        pages = ngettext("{count} page in total", "{count} pages in total", sum(mergeable)).format(count=sum(mergeable))
        self.total_label.set_label(f"{files} · {pages}" if mergeable else "")
        self.total_label.set_visible(bool(mergeable))
        # A PDF alone would stay as it is.
        self.merge_button.set_sensitive(len(mergeable) > 1 or has_images)
        can_alternate = len(mergeable) == FILES_TO_ALTERNATE
        self.alternate_row.set_sensitive(can_alternate)
        self.alternate_row.set_active(can_alternate and self._alternate_chosen)
        self._show_uneven_files()

    def _show_uneven_files(self) -> None:
        """Say so, under the title of the pages, if they alternate and one file has more than the other."""
        counts = {file.page_count for file in self.files if file.page_count is not None}
        uneven = self.alternate_row.get_active() and len(counts) > 1
        self.pages_group.set_description(_("The files do not have the same number of pages") if uneven else None)

    def _row(self, position: int, file: FileToMerge) -> Adw.ActionRow:
        """A row with the handle to drag it, the file's name and pages, and a button to remove it."""
        row = Adw.ActionRow(title=GLib.markup_escape_text(file.path.name), title_lines=1)
        row.set_tooltip_text(file.path.name)
        if file.page_count is None:
            row.set_subtitle(_("Cannot be merged"))
            row.add_css_class("error")
        else:
            row.set_subtitle(ngettext("{count} page", "{count} pages", file.page_count).format(count=file.page_count))
        handle = Gtk.Image(icon_name="list-drag-handle-symbolic")
        handle.add_css_class("dim-label")
        row.add_prefix(handle)
        remove = Gtk.Button(
            icon_name="window-close-symbolic", tooltip_text=_("Remove From List"), valign=Gtk.Align.CENTER
        )
        remove.add_css_class("flat")
        remove.add_css_class("circular")
        remove.connect("clicked", lambda _button: self.remove_file(position))
        row.add_suffix(remove)
        self._make_draggable(row, position)
        return row

    def _make_draggable(self, row: Adw.ActionRow, position: int) -> None:
        """Let a row be dragged to another place in the list."""
        drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        drag.connect("prepare", lambda _source, _x, _y: Gdk.ContentProvider.new_for_value(DraggedFile(position)))
        drag.connect("drag-begin", lambda source, _drag: source.set_icon(Gtk.WidgetPaintable.new(row), 0, 0))
        drag.connect("drag-end", self._on_drag_end)
        row.add_controller(drag)

    def _drop_place(self, y: float) -> tuple[Gtk.ListBoxRow, bool] | None:
        """The row under a point of the list, and whether the point is in its upper half (the file goes before it)."""
        row = self.file_list.get_row_at_y(int(y))
        if row is None:
            return None
        found, bounds = row.compute_bounds(self.file_list)
        return row, not found or y < bounds.get_y() + bounds.get_height() / 2

    def _mark_drop(self, place: tuple[Gtk.ListBoxRow, bool] | None) -> None:
        """Show a line above or below the row where a dragged file would go; none for None."""
        if self._marked_row is not None:
            _clear_drop_mark(self._marked_row)
        self._marked_row = place[0] if place is not None else None
        if place is not None:
            place[0].add_css_class(DROP_ABOVE if place[1] else DROP_BELOW)

    def _on_row_motion(self, _target: Gtk.DropTarget, _x: float, y: float) -> Gdk.DragAction:
        place = self._drop_place(y)
        self._mark_drop(place)
        return Gdk.DragAction.MOVE if place is not None else Gdk.DragAction(0)

    def _on_row_drop(self, _target: Gtk.DropTarget, value: object, _x: float, y: float) -> bool:
        place = self._drop_place(y)
        self._mark_drop(None)
        if not isinstance(value, DraggedFile) or place is None:
            return False
        row, before = place
        self._pending_move = (value.position, row.get_index() if before else row.get_index() + 1)
        return True

    def _on_drag_end(self, _source: Gtk.DragSource, _drag: Gdk.Drag, _delete_data: bool) -> None:
        """Move the file dropped once its drag has wholly ended.

        Making the rows again destroys the row dragged; on Wayland a drag ends a moment after the drop, and destroying
        its row before confuses GTK.
        """
        if self._pending_move is not None:
            position, before = self._pending_move
            self._pending_move = None
            GLib.idle_add(self._move_later, position, before)

    def _move_later(self, position: int, before: int) -> bool:
        self.move_file(position, before)
        return GLib.SOURCE_REMOVE

    def _on_files_dropped(self, _target: Gtk.DropTarget, value: Gdk.FileList | None, _x: float, _y: float) -> bool:
        """Add the files dropped at the end of the list; a message says when none came."""
        paths, without_path = paths_of(dropped_files(value))
        if paths or without_path:
            self.add_files(paths, without_path)
        else:
            self._show_message(*unreadable_drop())
        return bool(paths)

    @Gtk.Template.Callback()
    def _on_alternate_changed(self, _row: Adw.SwitchRow, _value: GObject.ParamSpec) -> None:
        """Remember the choice, if it is the user's: without two files, the switch goes off by itself."""
        if self.alternate_row.get_sensitive():
            self._alternate_chosen = self.alternate_row.get_active()
        self._show_uneven_files()

    @Gtk.Template.Callback()
    def _on_add_clicked(self, _button: Gtk.Button) -> None:
        root = self.get_root()
        parent = root if isinstance(root, Gtk.Window) else None
        pdf_or_image_file_dialog(_("Add Files")).open_multiple(parent, None, self._on_files_chosen)

    def _on_files_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            files = dialog.open_multiple_finish(result)
        except GLib.Error:
            return  # Cancelled.
        # The items are Gio.File, an interface: they cannot be checked with isinstance.
        chosen = [cast("Gio.File", files.get_item(index)) for index in range(files.get_n_items())]
        self.add_files(*paths_of(chosen))

    @Gtk.Template.Callback()
    def _on_cancel_clicked(self, _button: Gtk.Button) -> None:
        self.close()

    @Gtk.Template.Callback()
    def _on_cancelled(self, _progress: PenfoldImageProgress) -> None:
        self.close()

    @Gtk.Template.Callback()
    def _on_merge_clicked(self, _button: Gtk.Button) -> None:
        # Asked once, and as it is now: the images may take a moment.
        self.merge_button.set_sensitive(False)
        self.scrolled.set_sensitive(False)
        self.emit("merge-requested", self.request)


def _clear_drop_mark(row: Gtk.Widget) -> None:
    row.remove_css_class(DROP_ABOVE)
    row.remove_css_class(DROP_BELOW)
