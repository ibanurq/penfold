"""The list of recent documents, in the drop-downs that show it: a click opens one, its X takes it out of the list."""

from gettext import gettext as _
from pathlib import Path

from gi.repository import Gio, GLib, GObject, Gtk, Pango

from penfold.ui.recent_documents import RecentDocuments, shown_names

# The custom item of "Recent" in the main menu, where the list goes.
RECENT_LIST_ID = "recent-list"
# The window's action of "Recent" in grey: always off.
NO_RECENT_DOCUMENTS_ACTION = "no-recent-documents"

# Longer names are shortened in the middle ("Annual rep…2025.pdf"); the whole name shows on hovering it.
NAME_WIDTH_CHARS = 40


class RecentList(Gtk.ListBox):
    """The documents given, the most recent first, each with an X that takes it out of the history.

    The file itself is never touched. "document-chosen" gives the path of the one clicked; "emptied" says that the
    last one was taken out.
    """

    __gtype_name__ = "PenfoldRecentList"
    __gsignals__ = {  # noqa: RUF012 (the way PyGObject declares signals)
        "document-chosen": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "emptied": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, history: RecentDocuments) -> None:
        """Create the list, empty, for the documents of a history."""
        super().__init__(selection_mode=Gtk.SelectionMode.NONE)
        self._history = history
        self._documents: list[Path] = []
        self.add_css_class("navigation-sidebar")
        self.add_css_class("recent-list")
        self.connect("row-activated", self._on_row_activated)

    @property
    def documents(self) -> list[Path]:
        """The documents shown, in order."""
        return list(self._documents)

    def show_documents(self, documents: list[Path]) -> None:
        """Show these documents, instead of the ones shown."""
        self.remove_all()
        self._documents = list(documents)
        for document, name in zip(documents, shown_names(documents), strict=True):
            self.append(self._row(document, name))

    def _row(self, document: Path, name: str) -> Gtk.ListBoxRow:
        label = Gtk.Label(
            label=name,
            xalign=0,
            hexpand=True,
            ellipsize=Pango.EllipsizeMode.MIDDLE,
            max_width_chars=NAME_WIDTH_CHARS,
        )
        if len(name) > NAME_WIDTH_CHARS:
            label.set_tooltip_text(name)
        remove = Gtk.Button(
            icon_name="window-close-symbolic", tooltip_text=_("Remove From List"), valign=Gtk.Align.CENTER
        )
        remove.add_css_class("flat")
        remove.add_css_class("circular")
        remove.add_css_class("recent-remove")
        remove.update_property([Gtk.AccessibleProperty.LABEL], [_("Remove “{name}” From List").format(name=name)])
        box = Gtk.Box(spacing=12)
        box.append(label)
        box.append(remove)
        remove.connect("clicked", self._on_remove_clicked, document)
        return Gtk.ListBoxRow(child=box)

    def _on_remove_clicked(self, _button: Gtk.Button, document: Path) -> None:
        """Take the document out of the history and of the list; the list stays open, unless it is now empty.

        The others are shown again: one with the same name may no longer need its folder. The focus goes to the row
        that takes its place, so that the keyboard can go on from there.
        """
        index = self._documents.index(document)
        self._history.forget(document)
        self.show_documents([other for other in self._documents if other != document])
        if not self._documents:
            self.emit("emptied")
            return
        row = self.get_row_at_index(min(index, len(self._documents) - 1))
        if row is not None:
            row.grab_focus()

    def _on_row_activated(self, _list: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        self.emit("document-chosen", str(self._documents[row.get_index()]))


class RecentSubmenu:
    """The submenu Recent of a main menu ☰, just under Open…, with a list of recent documents.

    Without any to show, it is a plain item in grey, without the arrow: GTK does not grey a submenu (it ignores
    "submenu-action"), so the item is swapped. A click on a document, or taking out the last one, closes the menu.
    """

    def __init__(self, button: Gtk.MenuButton, recent_list: RecentList) -> None:
        """Put "Recent" in the menu of the button, with the list; it starts in grey."""
        model = button.get_menu_model()
        section = model.get_item_link(0, Gio.MENU_LINK_SECTION) if model is not None else None
        popover = button.get_popover()
        assert isinstance(section, Gio.Menu)
        assert isinstance(popover, Gtk.PopoverMenu)
        self.popover = popover
        self.recent_list = recent_list
        self._section = section
        self._with_list: bool | None = None
        recent_list.connect("document-chosen", lambda _list, _path: popover.popdown())
        recent_list.connect("emptied", lambda _list: popover.popdown())
        self.show_available(False)

    def show_available(self, available: bool) -> None:
        """A submenu with the list if there are documents to show; otherwise "Recent" in grey."""
        if available == self._with_list:
            return
        if self._with_list is not None:
            self._section.remove(1)
        if available:
            item = Gio.MenuItem()
            item.set_attribute_value("custom", GLib.Variant.new_string(RECENT_LIST_ID))
            submenu = Gio.Menu()
            submenu.append_item(item)
            self._section.insert_submenu(1, _("_Recent"), submenu)
            self.popover.add_child(self.recent_list, RECENT_LIST_ID)
        else:
            self._section.insert(1, _("_Recent"), f"win.{NO_RECENT_DOCUMENTS_ACTION}")
        self._with_list = available
