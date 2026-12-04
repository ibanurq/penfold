"""The drop-down of the recent documents, from the clock of the welcome page and from Recent in each main menu ☰.

A click opens one; its X takes it out of the list.
"""

from collections.abc import Callable
from gettext import gettext as _
from pathlib import Path

from gi.repository import GLib, GObject, Gtk, Pango

from penfold.ui.recent_documents import RecentDocuments

# The drop-down has a width of its own, as GNOME Text Editor's list of recent documents: a name or a folder that does
# not fit is shortened in the middle, and shown whole on hovering it. Beyond its height, the list scrolls.
LIST_WIDTH = 360
LIST_MAX_HEIGHT = 560


def shown_folder(document: Path) -> str:
    """The folder of a document as the list shows it, with the home folder as "~" ("~/Documents/Home")."""
    folder = document.absolute().parent
    home = Path(GLib.get_home_dir())
    if folder == home:
        return "~"
    if folder.is_relative_to(home):
        return str(Path("~") / folder.relative_to(home))
    return str(folder)


class RecentList(Gtk.ListBox):
    """The documents given, the most recent first: in each row its name and, under it, its folder; and an X.

    The X takes the document out of the history; the file itself is never touched. "document-chosen" gives the path of
    the one clicked; "removed" says that one was taken out and others are left; "emptied", that the last one was.
    """

    __gtype_name__ = "PenfoldRecentList"
    __gsignals__ = {  # noqa: RUF012 (the way PyGObject declares signals)
        "document-chosen": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "removed": (GObject.SignalFlags.RUN_FIRST, None, ()),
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
        for document in documents:
            self.append(self._row(document))

    def _row(self, document: Path) -> Gtk.ListBoxRow:
        name = _shortened_label(document.name)
        folder = _shortened_label(shown_folder(document))
        folder.add_css_class("caption")
        folder.add_css_class("dim-label")
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        texts.append(name)
        texts.append(folder)
        remove = Gtk.Button(
            icon_name="window-close-symbolic", tooltip_text=_("Remove From List"), valign=Gtk.Align.CENTER
        )
        remove.add_css_class("flat")
        remove.add_css_class("circular")
        remove.add_css_class("recent-remove")
        remove.update_property(
            [Gtk.AccessibleProperty.LABEL], [_("Remove “{name}” From List").format(name=document.name)]
        )
        remove.connect("clicked", self._on_remove_clicked, document)
        box = Gtk.Box(spacing=12)
        box.append(texts)
        box.append(remove)
        return Gtk.ListBoxRow(child=box)

    def _on_remove_clicked(self, _button: Gtk.Button, document: Path) -> None:
        """Take the document out of the history and of the list; the list stays open, unless it is now empty.

        The focus goes to the row that takes its place, so that the keyboard can go on from there.
        """
        index = self._documents.index(document)
        self._history.forget(document)
        self.show_documents([other for other in self._documents if other != document])
        if not self._documents:
            self.emit("emptied")
            return
        self.emit("removed")
        row = self.get_row_at_index(min(index, len(self._documents) - 1))
        if row is not None:
            row.grab_focus()

    def _on_row_activated(self, _list: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        self.emit("document-chosen", str(self._documents[row.get_index()]))


class RecentPopover(Gtk.Popover):
    """The drop-down with the list of recent documents, read again each time it opens.

    A click on a document, or taking out the last one, closes it. "document-chosen" gives the path of the one clicked.
    """

    __gtype_name__ = "PenfoldRecentPopover"
    __gsignals__ = {  # noqa: RUF012 (the way PyGObject declares signals)
        "document-chosen": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, history: RecentDocuments, documents: Callable[[], list[Path]]) -> None:
        """Create the drop-down for a history; documents() gives the ones to show when it opens."""
        super().__init__()
        self.add_css_class("recent-popover")
        self.recent_list = RecentList(history)
        self.recent_list.set_size_request(LIST_WIDTH, -1)
        self.set_child(
            Gtk.ScrolledWindow(
                child=self.recent_list,
                hscrollbar_policy=Gtk.PolicyType.NEVER,
                propagate_natural_height=True,
                max_content_height=LIST_MAX_HEIGHT,
            )
        )
        self._documents = documents
        self.recent_list.connect("document-chosen", self._on_document_chosen)
        # A popover follows its content only if someone presents it again, as a menu button does with its own.
        self.recent_list.connect("removed", lambda _list: self.present())
        self.recent_list.connect("emptied", lambda _list: self.popdown())

    def do_show(self) -> None:
        """Fill the list before showing it, so that the drop-down takes its size: GTK sizes it while showing it."""
        self.recent_list.show_documents(self._documents())
        Gtk.Popover.do_show(self)

    def _on_document_chosen(self, _list: RecentList, path: str) -> None:
        # Closed afterwards: GNOME brings a window to the front only if asked from the one with the focus, the list.
        self.emit("document-chosen", path)
        self.popdown()


def _shortened_label(text: str) -> Gtk.Label:
    """A label that takes the width it is given: what does not fit is shortened in the middle, whole on hovering it."""
    label = Gtk.Label(label=text, xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE, max_width_chars=1)
    label.set_has_tooltip(True)
    label.connect("query-tooltip", _on_shortened_tooltip)
    return label


def _on_shortened_tooltip(label: Gtk.Label, _x: int, _y: int, _keyboard: bool, tooltip: Gtk.Tooltip) -> bool:
    """The whole text, only if it is shortened."""
    if not label.get_layout().is_ellipsized():
        return False
    tooltip.set_text(label.get_label())
    return True
