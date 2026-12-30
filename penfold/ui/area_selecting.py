"""What is done with an area of a page: copying its text or its picture, or saving it as an image.

The button of the header, right of the pencil, chooses the tool; Alt and dragging needs no tool. On releasing the mouse,
a menu asks what to do. It is for once: with the menu closed, chosen something or not, the rectangle goes, and whatever
annotation tool was chosen is there again. A PDF that does not let its content be copied has the tool greyed out, and
Alt does nothing in it: text and picture are the same permission.

The picture is made in the background (rendering/area_picture.py). Copied, nothing is said, as when text is copied.
"""

import logging
import shutil
import tempfile
import threading
from collections.abc import Callable
from gettext import gettext as _
from pathlib import Path
from typing import TYPE_CHECKING

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from penfold.document.saving import SavePlan, put_in_place
from penfold.errors import SaveError
from penfold.rendering.area_picture import area_picture, as_bmp
from penfold.ui.annotation_toolbar import Tool
from penfold.ui.area_drawing import SelectedArea
from penfold.ui.context_menu import SEPARATOR, custom_item, separator, show_context_menu
from penfold.ui.file_dialogs import chosen_path, png_file_dialog
from penfold.ui.save_failure import save_failure

if TYPE_CHECKING:
    from penfold.ui.document_view import DocumentView
    from penfold.ui.window import PenfoldWindow

logger = logging.getLogger(__name__)


class AreaSelecting:
    """The tool of a window that selects an area of a page, and its menu."""

    def __init__(self, window: "PenfoldWindow") -> None:
        """Add the actions to the window: that of the button, and those of the menu.

        Made once the window has its annotation tools: choosing one of them leaves this one.
        """
        self._window = window
        self._view = window.document_view
        # The area whose menu is open, and the menu.
        self._area: SelectedArea | None = None
        self.menu: Gtk.PopoverMenu | None = None
        self._tool = Gio.SimpleAction.new_stateful("select-area", None, GLib.Variant.new_boolean(False))
        self._tool.set_enabled(False)
        self._tool.connect("change-state", self._on_tool_changed)
        window.add_action(self._tool)
        self._copy_text = Gio.SimpleAction(name="copy-area-text", enabled=False)
        self._copy_text.connect("activate", lambda _action, _parameter: self.copy_text())
        window.add_action(self._copy_text)
        for name, handler in (("copy-area-image", self.copy_image), ("save-area-image", self.save_image)):
            action = Gio.SimpleAction(name=name)
            action.connect("activate", lambda _action, _parameter, handler: handler(), handler)
            window.add_action(action)
        self._view.connect("area-selected", self._on_area_selected)
        annotation_tool = window.lookup_action("annotation-tool")
        assert isinstance(annotation_tool, Gio.SimpleAction)
        annotation_tool.connect("change-state", lambda _action, _tool: self.leave())

    def update_actions(self) -> None:
        """Let an area be selected only in a document that may be copied; a document just shown starts without it."""
        self._area = None  # Of the document shown before: its menu, if it is open, does nothing now.
        if self.menu is not None:
            self.menu.popdown()
        self.leave()
        document = self._window.document
        self._tool.set_enabled(document is not None and document.permissions.copy)

    def leave(self) -> bool:
        """Leave the tool, and forget the area being drawn or with its menu open; return whether there was any."""
        drawer = self._view.area_drawer
        was_on = drawer.takes_the_pointer
        drawer.clear()
        if drawer.chosen:
            self._tool.change_state(GLib.Variant.new_boolean(False))
        return was_on

    def _on_tool_changed(self, action: Gio.SimpleAction, value: GLib.Variant) -> None:
        """The button pressed, or the tool left: while chosen, the form fields do not answer the mouse."""
        action.set_state(value)
        chosen = value.get_boolean()
        if chosen:
            self._view.finish_editing()
        self._view.choose_area_tool(chosen)
        self._view.set_fields_active(not chosen and self._window.annotating.tool is Tool.SELECT)

    def _on_area_selected(self, view: "DocumentView", area: SelectedArea) -> None:
        """Ask what to do with an area just drawn; without text in it, its text is greyed out."""
        self._area = area
        self._copy_text.set_enabled(bool(self._text_of(area)))
        menu = Gio.Menu()
        menu.append(_("Copy _Text"), "win.copy-area-text")
        menu.append(_("Copy as _Image"), "win.copy-area-image")
        menu.append_item(custom_item(SEPARATOR))
        menu.append(_("_Save as Image…"), "win.save-area-image")
        self.menu = show_context_menu(menu, view, area.end, {SEPARATOR: separator()}, focus_back=view)
        # After the action chosen has run, as the menu itself goes.
        self.menu.connect("closed", lambda closed: GLib.idle_add(self._on_menu_closed, closed))

    def _on_menu_closed(self, menu: Gtk.PopoverMenu) -> bool:
        if self.menu is menu:
            self.menu, self._area = None, None
            self.leave()
        return GLib.SOURCE_REMOVE

    def _text_of(self, area: SelectedArea) -> str:
        content = self._view.content
        if content is None:
            return ""
        return content.text_in_area(area.page.source, area.page.to_source_rectangle(area.rectangle))

    def copy_text(self) -> None:
        """Copy the text of the area whose menu is open."""
        text = "" if self._area is None else self._text_of(self._area)
        if text:
            self._view.get_clipboard().set(text)

    def copy_image(self) -> None:
        """Copy the picture of the area whose menu is open: the clipboard has it in a moment."""
        clipboard = self._view.get_clipboard()

        def copied(picture: bytes, error: Exception | None) -> None:
            if error is None:
                clipboard.set_content(_picture_content(picture))
            else:
                self._window.show_message(_("Could not copy the image"))

        if self._area is not None:
            self._make_picture(self._area, None, copied)

    def save_image(self) -> None:
        """Choose a file and save the picture of the area whose menu is open there: "report_image.png"."""
        area, document = self._area, self._window.document
        if area is None or document is None:
            return
        proposed = document.path.with_name(document.path.stem + _("_image.png"))

        def chosen(dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
            target = chosen_path(lambda: dialog.save_finish(result))
            if target is not None and self._window.document is document:
                self._make_picture(area, target, lambda _picture, error: self._tell_saved(target, error))

        png_file_dialog(_("Save as Image"), Gio.File.new_for_path(str(proposed))).save(self._window, None, chosen)

    def _tell_saved(self, target: Path, error: Exception | None) -> None:
        if error is None:
            title = _("Image saved as “{name}”").format(name=target.name)
            self._window.toast_overlay.add_toast(Adw.Toast(title=title, use_markup=False))
        else:
            self._window.show_message(*save_failure(error if isinstance(error, SaveError) else SaveError(str(target))))

    def _make_picture(
        self, area: SelectedArea, target: Path | None, finished: Callable[[bytes, Exception | None], None]
    ) -> None:
        """Make the picture of an area in a worker thread, and write it to a file, if one is given.

        Finished gets it in the main thread, or what went wrong. Closing the window waits for it, as for a save.
        """
        document = self._window.document
        if document is None or not document.permissions.copy:
            return
        folder = Path(tempfile.mkdtemp(prefix="penfold-area-"))
        plan = document.page_plan(area.page.source, folder / "page.pdf")
        written = self._window.document_saving.background_write()

        def work() -> None:
            picture, error = _made(plan, area, target)
            shutil.rmtree(folder, ignore_errors=True)
            GLib.idle_add(finish, picture, error)

        def finish(picture: bytes, error: Exception | None) -> bool:
            finished(picture, error)
            written(error is None)
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, name="penfold-area", daemon=True).start()


def _made(plan: SavePlan, area: SelectedArea, target: Path | None) -> tuple[bytes, Exception | None]:
    """The picture of an area of the page of a plan, written to a file if one is given; or what went wrong."""
    try:
        picture = area_picture(plan, area.rectangle)
        if target is not None:
            put_in_place(target, lambda temporary: temporary.write_bytes(picture))
    except Exception as error:
        # Whatever it is (the disk full, no memory for it), whoever asked must hear of it.
        logger.exception("Could not make the picture of an area")
        return b"", error
    return picture, None


def _picture_content(picture: bytes) -> Gdk.ContentProvider:
    """A PNG for the clipboard: as it is, with its resolution, and as a BMP, for the programs that take no PNG.

    Not as a Gdk.Texture, which GTK offers in every format it can write, icons too, and those have no room for a picture
    of more than 256 pixels. On Windows, on quitting, GTK leaves the clipboard every format offered, and when one of
    them cannot be written it crashes (GTK 4.24).
    """
    formats = {"image/png": picture, "image/bmp": as_bmp(picture)}
    return Gdk.ContentProvider.new_union(
        [Gdk.ContentProvider.new_for_bytes(mime_type, GLib.Bytes.new(data)) for mime_type, data in formats.items()]
    )
