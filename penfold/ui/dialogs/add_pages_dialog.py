"""The "Add Pages" dialogue: the pages of a PDF or an image, or a blank page, and where.

Choosing a file, a size or a page number also chooses the option it belongs to. With pages selected, it proposes to add
the new ones after the last of them; otherwise at the end. The page number is a position; in a PDF with page labels, the
label of that page is shown under it.

Making the pages of an image may take a moment: the dialogue stays meanwhile, showing how far they went, and whoever
adds the pages closes it (finish) at the end.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from gettext import gettext as _
from pathlib import Path
from typing import ClassVar

from gi.repository import Adw, Gio, GLib, GObject, Gtk

from penfold import config
from penfold.document.image_pages import is_image
from penfold.document.pages import PaperSize
from penfold.document.sources import needs_password, opens_with, starts_as_pdf
from penfold.ui.dialogs.image_progress import PenfoldImageProgress
from penfold.ui.dialogs.password_question import password_question
from penfold.ui.file_dialogs import pdf_or_image_file_dialog

PROGRESS = "progress"


@dataclass(frozen=True)
class PagesToAdd:
    """What the user chose: a PDF, an image or a blank page of a size, and the position of the page they go before.

    A PDF with an open password comes with it.
    """

    source: Path | PaperSize
    position: int
    password: str = field(default="", repr=False)
    is_image: bool = False


def size_name(size: PaperSize) -> str:
    """The name of a paper size, as the list shows it."""
    return _("Letter") if size is PaperSize.LETTER else size.name


@Gtk.Template(resource_path=f"{config.RESOURCE_BASE_PATH}/ui/dialogs/add_pages_dialog.ui")
class PenfoldAddPagesDialog(Adw.Dialog):
    """Asks what to add and where; "add-requested" is emitted with a PagesToAdd when Add is pressed.

    It stays, without letting anything else be chosen, until whoever adds the pages closes it (finish).
    """

    __gtype_name__ = "PenfoldAddPagesDialog"
    __gsignals__: ClassVar = {
        "add-requested": (GObject.SignalFlags.RUN_FIRST, None, (GObject.TYPE_PYOBJECT,)),
    }

    views: Gtk.Stack = Gtk.Template.Child()
    add_button: Gtk.Button = Gtk.Template.Child()
    options: Adw.PreferencesPage = Gtk.Template.Child()
    file_row: Adw.ActionRow = Gtk.Template.Child()
    file_check: Gtk.CheckButton = Gtk.Template.Child()
    blank_check: Gtk.CheckButton = Gtk.Template.Child()
    size_dropdown: Gtk.DropDown = Gtk.Template.Child()
    start_check: Gtk.CheckButton = Gtk.Template.Child()
    end_check: Gtk.CheckButton = Gtk.Template.Child()
    after_row: Adw.ActionRow = Gtk.Template.Child()
    after_check: Gtk.CheckButton = Gtk.Template.Child()
    page_spin: Gtk.SpinButton = Gtk.Template.Child()
    progress: PenfoldImageProgress = Gtk.Template.Child()

    def __init__(
        self,
        page_count: int,
        current_page: int,
        selected_pages: list[int],
        page_label: Callable[[int], str] | None = None,
    ) -> None:
        """Prepare the dialogue for a document of page_count pages; pages are positions from 0.

        page_label names a page by its position, for a PDF with page labels; None for one without.
        """
        super().__init__()
        self._page_count = page_count
        self._page_label = page_label
        self._file: Path | None = None
        self._password = ""
        self._is_image = False
        # Filling in the dialogue must not choose options as the user's changes do.
        self._ready = False
        self.size_dropdown.set_model(Gtk.StringList.new([size_name(size) for size in PaperSize]))
        self.page_spin.get_adjustment().set_upper(page_count)
        if selected_pages:
            self.page_spin.set_value(max(selected_pages) + 1)
            self.after_check.set_active(True)
        else:
            self.page_spin.set_value(current_page + 1)
            self.end_check.set_active(True)
        self._ready = True
        self._show_page_label()
        self._update_add_button()

    @property
    def choice(self) -> PagesToAdd:
        """What is chosen now."""
        source: Path | PaperSize | None = self._file
        password, is_image_file = self._password, self._is_image
        if self.blank_check.get_active() or source is None:
            source = list(PaperSize)[self.size_dropdown.get_selected()]
            password, is_image_file = "", False
        if self.start_check.get_active():
            position = 0
        elif self.after_check.get_active():
            position = self.page_spin.get_value_as_int()
        else:
            position = self._page_count
        return PagesToAdd(source, position, password, is_image_file)

    def show_progress(self, done: int, count: int) -> None:
        """Show the progress view, with how many images are made pages of how many."""
        if self.views.get_visible_child_name() != PROGRESS:
            # As tall as its content, not as the options.
            self.set_follows_content_size(True)
            self.views.set_visible_child_name(PROGRESS)
        self.progress.show_progress(done, count)

    def show_done(self) -> None:
        """Show the bar full: every image is made pages."""
        self.progress.show_done()

    def finish(self) -> None:
        """Close the dialogue: what was chosen is about to be added, or could not be."""
        self.force_close()

    def choose_file(self, path: Path) -> None:
        """Take the PDF or the image whose pages will be added, and choose that option.

        A PDF with a password is taken once it is typed.
        """
        if not starts_as_pdf(path) and is_image(path):
            self._take_file(path, "", is_image_file=True)
        elif needs_password(path):
            password_question(path.name, partial(self._take_file_with, path)).present(self)
        else:
            self._take_file(path, "")

    def _take_file_with(self, path: Path, password: str) -> bool:
        """Take a PDF if its password opens it; False to ask again."""
        if not opens_with(path, password):
            return False
        self._take_file(path, password)
        return True

    def _take_file(self, path: Path, password: str, *, is_image_file: bool = False) -> None:
        self._file, self._password, self._is_image = path, password, is_image_file
        self.file_row.set_subtitle(GLib.markup_escape_text(path.name))
        self.file_check.set_active(True)
        self._update_add_button()

    def _update_add_button(self) -> None:
        """Add needs a file when the pages come from one."""
        self.add_button.set_sensitive(self.blank_check.get_active() or self._file is not None)

    @Gtk.Template.Callback()
    def _on_cancel_clicked(self, _button: Gtk.Button) -> None:
        self.close()

    @Gtk.Template.Callback()
    def _on_cancelled(self, _progress: PenfoldImageProgress) -> None:
        self.close()

    @Gtk.Template.Callback()
    def _on_add_clicked(self, _button: Gtk.Button) -> None:
        # Asked once, and as it is now: an image may take a moment.
        self.add_button.set_sensitive(False)
        self.options.set_sensitive(False)
        self.emit("add-requested", self.choice)

    @Gtk.Template.Callback()
    def _on_choose_clicked(self, _button: Gtk.Button) -> None:
        root = self.get_root()
        parent = root if isinstance(root, Gtk.Window) else None
        pdf_or_image_file_dialog(_("Choose File")).open(parent, None, self._on_file_chosen)

    def _on_file_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            file = dialog.open_finish(result)
        except GLib.Error:
            return  # Cancelled.
        path = file.get_path() if file is not None else None
        if path is not None:
            self.choose_file(Path(path))

    @Gtk.Template.Callback()
    def _on_choice_toggled(self, _button: Gtk.CheckButton) -> None:
        self._update_add_button()

    @Gtk.Template.Callback()
    def _on_size_changed(self, _dropdown: Gtk.DropDown, _property: GObject.ParamSpec) -> None:
        if self._ready:
            self.blank_check.set_active(True)

    @Gtk.Template.Callback()
    def _on_page_changed(self, _spin: Gtk.SpinButton) -> None:
        if self._ready:
            self.after_check.set_active(True)
            self._show_page_label()

    def _show_page_label(self) -> None:
        """Under the page number, the label of that page and its position, as the page box shows them."""
        if self._page_label is None:
            return
        number = self.page_spin.get_value_as_int()
        text = _("Page {label} ({number} of {count})").format(
            label=self._page_label(number - 1), number=number, count=self._page_count
        )
        self.after_row.set_subtitle(GLib.markup_escape_text(text))
