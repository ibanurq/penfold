"""A list of items to tick, with the look of a menu, which stays open while items are ticked.

Each row is bound to an action with a true or false state, and shows a tick at its left while that state is true, as
the items of a GNOME menu do. Unlike a menu, a click on a row ticks or unticks it without closing the list, so several
can be changed at once; Esc or a click outside close it. The first row has the focus when it opens, the arrow keys go
from row to row and Space or Enter tick the row with the focus. Groups of rows are kept apart by separators, as the
sections of a menu.

The rows are check buttons with the look of menu items (style.css): libadwaita draws the check of a check button in a
menu as a bare tick, and screen readers read each row as a box that is ticked or not.
"""

from collections.abc import Iterable, Sequence

from gi.repository import Gtk

from penfold.ui.context_menu import separator

# An item of the list: its name, and the action with a true or false state that it ticks ("annotations-filter.shapes").
TickItem = tuple[str, str]


class TickList(Gtk.Popover):
    """A popover with the look of a menu, made of groups of items to tick (TickItem), with separators between them."""

    def __init__(self, groups: Iterable[Sequence[TickItem]]) -> None:
        """Make a row for each item, in order; an empty group adds nothing, not even a separator."""
        super().__init__(css_classes=["menu"])
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["tick-list"])
        self.rows: list[Gtk.CheckButton] = []
        for group in groups:
            if not group:
                continue
            if self.rows:
                column.append(separator())
            for name, action_name in group:
                row = Gtk.CheckButton(label=name, action_name=action_name, css_classes=["tick-row"])
                column.append(row)
                self.rows.append(row)
        self.set_child(column)
