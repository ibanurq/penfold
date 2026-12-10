"""The Attachments view of the side panel: the files attached to the document as a whole, then those of its pages.

Each row has the icon of the file's type, its name and a button to download it; a double click (or Enter) opens it.
A file attached to a page, shown there as an icon (a file attachment annotation), has "Page N" in grey under its name,
and a click on its row goes to it. Rows are selected as in Annotations, and the selection is cleared the same way. A
right click on a row, a long press, or the Menu key (or Shift+F10) asks for the menu of its attachment: that of the
annotation, for one of a page.
"""

from gettext import gettext as _
from typing import ClassVar

from gi.repository import Gdk, Gio, GObject, Graphene, Gtk

from penfold.document.annotations import Annotation
from penfold.document.attachments import UNKNOWN_TYPE, Attachment
from penfold.document.document import OpenDocument
from penfold.ui.context_menu import is_menu_key, menu_gestures
from penfold.ui.shortened_label import shortened_label
from penfold.ui.sidebar.view_header import (
    empty_label,
    header_button,
    name_row,
    unselect_all,
    unselect_on_empty_click,
    view_header,
)

DOWNLOAD_ICON = "folder-download-symbolic"


def type_icon(attachment: Attachment) -> Gio.Icon:
    """The symbolic icon of the type of an attachment's file: the type the PDF gives, or else what its name suggests."""
    content_type = (
        Gio.content_type_from_mime_type(attachment.mime_type) if attachment.mime_type != UNKNOWN_TYPE else None
    )
    if not content_type or Gio.content_type_is_unknown(content_type):
        content_type, _uncertain = Gio.content_type_guess(attachment.name, None)
    return Gio.content_type_get_symbolic_icon(content_type)


class AttachmentItem(GObject.Object):
    """One attachment in the list model, with its annotation if it is attached to a page."""

    __gtype_name__ = "PenfoldAttachmentItem"

    def __init__(self, attachment: Attachment, annotation: Annotation | None = None) -> None:
        """Wrap an attachment of the document."""
        super().__init__()
        self.attachment = attachment
        self.annotation = annotation


def why_not_downloaded(attachment: Attachment) -> str | None:
    """Why an attachment is not downloaded (nor opened), if it is not: its file is not in the PDF, or is locked."""
    if not attachment.embedded:
        return _("The file is not inside the PDF")
    if attachment.locked:
        return _("Protected with a password")
    return None


class AttachmentRow(Gtk.Box):
    """A row: the icon of the file's type in a grey circle, its name and, on the right, a button to download it.

    One of a page has "Page N" in grey under the name.
    """

    __gtype_name__ = "PenfoldAttachmentRow"

    def __init__(self) -> None:
        """Create the row's widgets; the list fills them for each attachment it shows."""
        super().__init__(spacing=12)
        self.add_css_class("attachment-row")
        self.attachment: Attachment | None = None
        self.annotation: Annotation | None = None
        self.icon = Gtk.Image(valign=Gtk.Align.CENTER)
        self.icon.add_css_class("attachment-icon")
        self.name = shortened_label()
        self.page = Gtk.Label(xalign=0, visible=False)
        self.page.add_css_class("dim-label")
        self.page.add_css_class("caption")
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
        texts.append(self.name)
        texts.append(self.page)
        self.download = Gtk.Button(icon_name=DOWNLOAD_ICON, tooltip_text=_("Download…"), valign=Gtk.Align.CENTER)
        self.download.add_css_class("flat")
        self.download.add_css_class("circular")
        self.download.update_property([Gtk.AccessibleProperty.LABEL], [_("Download…")])
        self.append(self.icon)
        self.append(texts)
        self.append(self.download)

    def fill(self, attachment: Attachment, annotation: Annotation | None = None, page: str | None = None) -> None:
        """Fill the row with an attachment; one of a page, with its annotation and the page's name ("Page 3")."""
        self.attachment = attachment
        self.annotation = annotation
        self.icon.set_from_gicon(type_icon(attachment))
        self.name.set_label(attachment.name)
        self.page.set_label(page or "")
        self.page.set_visible(page is not None)
        # A file that cannot be downloaded has the button greyed out (without saying why: the user, 2026-12-09).
        self.download.set_sensitive(why_not_downloaded(attachment) is None)


class AttachmentsView(Gtk.Box):
    """The files attached to the document, in the order of their names, then those of its pages; "+ Add" in the header.

    "open-requested" asks to open an attachment (a double click or Enter), "download-requested" to download one (the
    button of its row), and "menu-requested" for its menu at a point of the view. For one of a page,
    "annotation-activated" asks to go to its annotation (a click on its row), and "annotation-menu-requested" for the
    annotation's menu instead.
    """

    __gtype_name__ = "PenfoldAttachmentsView"
    __gsignals__: ClassVar = {
        "open-requested": (GObject.SignalFlags.RUN_FIRST, None, (GObject.TYPE_PYOBJECT,)),
        "download-requested": (GObject.SignalFlags.RUN_FIRST, None, (GObject.TYPE_PYOBJECT,)),
        "menu-requested": (GObject.SignalFlags.RUN_FIRST, None, (GObject.TYPE_PYOBJECT, float, float)),
        "annotation-activated": (GObject.SignalFlags.RUN_FIRST, None, (GObject.TYPE_PYOBJECT,)),
        "annotation-menu-requested": (GObject.SignalFlags.RUN_FIRST, None, (GObject.TYPE_PYOBJECT, float, float)),
    }

    def __init__(self) -> None:
        """Create the view, empty until set_document."""
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.append(view_header(_("Attachments"), header_button(_("_Add"), "list-add-symbolic", "win.add-attachments")))
        self.document: OpenDocument | None = None
        self._page_format = _("Page {label}")
        self.store = Gio.ListStore.new(AttachmentItem)
        self.selection = Gtk.MultiSelection(model=self.store)
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._on_setup)
        factory.connect("bind", self._on_bind)
        factory.connect("unbind", self._on_unbind)
        self.list = Gtk.ListView(model=self.selection, factory=factory)
        self.list.add_css_class("navigation-sidebar")
        self.list.connect("activate", self._on_activate)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key_pressed)
        self.list.add_controller(keys)
        self._rows: dict[str, AttachmentRow] = {}
        self.scrolled = Gtk.ScrolledWindow(child=self.list, hscrollbar_policy=Gtk.PolicyType.NEVER)
        unselect_on_empty_click(self.scrolled, self.selection)
        self.empty = empty_label(_("No attachments"))
        self.stack = Gtk.Stack(vexpand=True)
        self.stack.add_named(self.scrolled, "list")
        self.stack.add_named(self.empty, "empty")
        self.append(self.stack)

    def set_document(self, document: OpenDocument) -> None:
        """List the files attached to a document."""
        self.document = document
        self.attachments_changed()

    def attachments_changed(self) -> None:
        """List the attachments again after an edit, keeping selected those that still are (by their key).

        Those of the pages change with the annotations, and their places with the pages.
        """
        document = self.document
        if document is None:
            return
        selected = {attachment.key for attachment in self.selected_attachments()}
        items = [AttachmentItem(item) for item in document.attachments]
        items += [
            AttachmentItem(annotation.file, annotation)
            for annotation in document.page_attachments
            if annotation.file is not None
        ]
        self.store.splice(0, self.store.get_n_items(), items)
        self.select({key for key in selected if any(item.attachment.key == key for item in items)})
        self.stack.set_visible_child_name("list" if items else "empty")

    def shown_attachments(self) -> list[Attachment]:
        """The attachments in the list, in their order."""
        items = [self.store.get_item(index) for index in range(self.store.get_n_items())]
        return [item.attachment for item in items if isinstance(item, AttachmentItem)]

    def selected_attachments(self) -> list[Attachment]:
        """The attachments selected, in the order of the list."""
        selected = self.selection.get_selection()
        items = [self.store.get_item(selected.get_nth(index)) for index in range(selected.get_size())]
        return [item.attachment for item in items if isinstance(item, AttachmentItem)]

    def selected_annotations(self) -> list[Annotation]:
        """The annotations of the attachments of pages selected, in the order of the list."""
        selected = self.selection.get_selection()
        items = [self.store.get_item(selected.get_nth(index)) for index in range(selected.get_size())]
        return [item.annotation for item in items if isinstance(item, AttachmentItem) and item.annotation is not None]

    def select(self, keys: set[str]) -> None:
        """Select the attachments with these keys, and only them; the first is brought into sight."""
        self.selection.unselect_all()
        positions = [index for index, item in enumerate(self.shown_attachments()) if item.key in keys]
        for position in positions:
            self.selection.select_item(position, False)
        if positions:
            self.list.scroll_to(positions[0], Gtk.ListScrollFlags.NONE, None)

    def unselect_all(self) -> bool:
        """Clear the selection (Esc); return whether anything was selected."""
        return unselect_all(self.selection)

    def bound_rows(self) -> list[AttachmentRow]:
        """The rows the list has made for the attachments in sight."""
        return list(self._rows.values())

    # Rows.

    def _on_setup(self, _factory: Gtk.SignalListItemFactory, item: Gtk.ListItem) -> None:
        row = AttachmentRow()
        row.download.connect("clicked", lambda _button: self._ask_to_download(row))
        menu_gestures(row, lambda x, y: self._ask_for_menu(row, x, y))
        click = Gtk.GestureClick()
        click.connect("released", self._on_row_clicked, row)
        row.add_controller(click)
        item.set_child(row)

    def _on_bind(self, _factory: Gtk.SignalListItemFactory, item: Gtk.ListItem) -> None:
        attachment_item = item.get_item()
        row = item.get_child()
        assert isinstance(attachment_item, AttachmentItem)
        assert isinstance(row, AttachmentRow)
        annotation = attachment_item.annotation
        position = None if annotation is None or self.document is None else self.document.page_position(annotation.page)
        page = None
        if position is not None and self.document is not None:
            page = self._page_format.format(label=self.document.page_label(position))
        row.fill(attachment_item.attachment, annotation, page)
        self._rows[attachment_item.attachment.key] = row
        name_row(item, attachment_item.attachment.name)

    def _on_unbind(self, _factory: Gtk.SignalListItemFactory, item: Gtk.ListItem) -> None:
        row = item.get_child()
        if isinstance(row, AttachmentRow) and row.attachment is not None:
            if self._rows.get(row.attachment.key) is row:
                del self._rows[row.attachment.key]
            row.attachment = None
            row.annotation = None

    def _on_row_clicked(
        self, gesture: Gtk.GestureClick, _presses: int, _x: float, _y: float, row: AttachmentRow
    ) -> None:
        """A click without Ctrl or Shift on the row of a page's attachment goes to it, as in Annotations."""
        if gesture.get_current_event_state() & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK):
            return
        if row.annotation is not None:
            self.emit("annotation-activated", row.annotation)

    def _on_activate(self, _list: Gtk.ListView, position: int) -> None:
        """A double click or Enter opens the attachment."""
        item = self.store.get_item(position)
        if isinstance(item, AttachmentItem):
            self.emit("open-requested", item.attachment)

    def _ask_to_download(self, row: AttachmentRow) -> None:
        if row.attachment is not None:
            self.emit("download-requested", row.attachment)

    def _ask_for_menu(self, row: AttachmentRow, x: float, y: float) -> None:
        """Ask for the menu of a row's attachment at a point of the row; a row not selected is selected alone."""
        attachment = row.attachment
        if attachment is None:
            return
        if attachment.key not in {item.key for item in self.selected_attachments()}:
            self.select({attachment.key})
        found, point = row.compute_point(self, Graphene.Point().init(x, y))
        if found and row.annotation is not None:
            self.emit("annotation-menu-requested", row.annotation, point.x, point.y)
        elif found:
            self.emit("menu-requested", attachment, point.x, point.y)

    def _on_key_pressed(
        self, _controller: Gtk.EventControllerKey, keyval: int, _keycode: int, state: Gdk.ModifierType
    ) -> bool:
        """The Menu key, or Shift+F10, asks for the menu of the first attachment selected."""
        return is_menu_key(keyval, state) and self.open_menu()

    def open_menu(self) -> bool:
        """Ask for the menu of the first attachment selected, at its row if it is shown; return whether it did."""
        selected = self.selected_attachments()
        row = self._rows.get(selected[0].key) if selected else None
        if row is None or not row.get_mapped():
            return False
        self._ask_for_menu(row, row.get_width() / 2, row.get_height() / 2)
        return True
