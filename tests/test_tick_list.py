"""The list of items to tick, with the look of a menu, which stays open while items are ticked."""

from collections.abc import Iterator
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gio, GLib, Graphene, Gtk

from penfold.ui.tick_list import TickList
from tests.gtk_helpers import wait_until

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication


def children(widget: Gtk.Widget) -> list[Gtk.Widget]:
    found = []
    child = widget.get_first_child()
    while child is not None:
        found.append(child)
        child = child.get_next_sibling()
    return found


def all_widgets(widget: Gtk.Widget) -> Iterator[Gtk.Widget]:
    yield widget
    for child in children(widget):
        yield from all_widgets(child)


def toggles(*ticked: bool) -> Gio.SimpleActionGroup:
    """Actions "a", "b", "c"… with a true or false state, ticked or not."""
    actions = Gio.SimpleActionGroup()
    for name, state in zip("abcdef", ticked, strict=False):
        action = Gio.SimpleAction.new_stateful(name, None, GLib.Variant.new_boolean(state))
        action.connect("change-state", lambda changed, value: changed.set_state(value))
        actions.add_action(action)
    return actions


def states(actions: Gio.SimpleActionGroup) -> list[bool]:
    found = [actions.get_action_state(name) for name in sorted(actions.list_actions())]
    return [state is not None and state.get_boolean() for state in found]


@pytest.fixture
def opened() -> Iterator[tuple[TickList, Gio.SimpleActionGroup]]:
    """A list of two groups in a window, open: A and B, then C; A and C ticked."""
    actions = toggles(True, False, True)
    ticks = TickList([[("A", "test.a"), ("B", "test.b")], [("C", "test.c")]])
    button = Gtk.MenuButton(label="Open", popover=ticks, halign=Gtk.Align.START, valign=Gtk.Align.START)
    window = Gtk.Window(child=button, default_width=400, default_height=300)
    window.insert_action_group("test", actions)
    window.present()
    ticks.popup()
    wait_until(ticks.get_mapped)
    yield ticks, actions
    window.destroy()


def test_the_rows_go_in_order_with_a_separator_between_groups() -> None:
    ticks = TickList([[], [("A", "test.a"), ("B", "test.b")], [], [("C", "test.c")]])
    column = ticks.get_child()
    assert column is not None
    shown = [
        "separator" if isinstance(widget, Gtk.Separator) else widget.get_label()
        for widget in children(column)
        if isinstance(widget, Gtk.Separator | Gtk.CheckButton)
    ]
    assert shown == ["A", "B", "separator", "C"]
    assert len(children(column)) == len(shown)
    assert [row.get_label() for row in ticks.rows] == ["A", "B", "C"]
    assert [row.get_action_name() for row in ticks.rows] == ["test.a", "test.b", "test.c"]
    assert ticks.has_css_class("menu")


def test_the_rows_show_the_state_of_their_actions(opened: tuple[TickList, Gio.SimpleActionGroup]) -> None:
    ticks, actions = opened
    assert [row.get_active() for row in ticks.rows] == [True, False, True]
    actions.change_action_state("c", GLib.Variant.new_boolean(False))
    assert [row.get_active() for row in ticks.rows] == [True, False, False]


def test_ticking_a_row_changes_its_action_and_leaves_the_list_open(
    opened: tuple[TickList, Gio.SimpleActionGroup],
) -> None:
    ticks, actions = opened
    ticks.rows[1].activate()
    ticks.rows[0].activate()
    assert states(actions) == [False, True, True]
    assert [row.get_active() for row in ticks.rows] == [False, True, True]
    assert ticks.get_visible()


def test_the_first_row_has_the_focus_and_the_focus_goes_down_the_rows(
    opened: tuple[TickList, Gio.SimpleActionGroup],
) -> None:
    """What the arrow keys of a popover do; the focus goes by where the rows are, so once they are placed."""
    ticks, _actions = opened
    wait_until(lambda: ticks.rows[0].has_focus() and all(row.get_height() > 0 for row in ticks.rows))
    ticks.child_focus(Gtk.DirectionType.DOWN)
    assert ticks.rows[1].has_focus()
    # Past the separator, to the next group.
    ticks.child_focus(Gtk.DirectionType.DOWN)
    assert ticks.rows[2].has_focus()


def test_the_rows_are_read_as_boxes_to_tick() -> None:
    ticks = TickList([[("A", "test.a")]])
    assert ticks.rows[0].get_accessible_role() is Gtk.AccessibleRole.CHECKBOX


def test_the_rows_look_like_the_items_of_a_menu(application: "PenfoldApplication") -> None:  # noqa: ARG001
    """As tall as a menu's items, the tick and the name where a menu has them (the style is Penfold's, style.css)."""
    actions = toggles(True, True)
    model = Gio.Menu()
    model.append("Shapes", "test.a")
    menu = Gtk.PopoverMenu.new_from_model(model)
    ticks = TickList([[("Shapes", "test.b")]])
    box = Gtk.Box()
    for popover in (menu, ticks):
        box.append(Gtk.MenuButton(label="Open", popover=popover))
    window = Gtk.Window(child=box, default_width=400, default_height=300)
    window.insert_action_group("test", actions)
    window.present()
    try:
        assert place_of_row(menu) == place_of_row(ticks)
    finally:
        window.destroy()


def place_of_row(popover: Gtk.Popover) -> tuple[int, int, int, int]:
    """Open a menu or a list of ticks, and measure its row: height, and where its tick and its name start."""
    popover.popup()
    wait_until(popover.get_mapped)
    widgets = list(all_widgets(popover))
    row = next(widget for widget in widgets if widget.get_css_name() in ("modelbutton", "checkbutton"))
    tick = next(widget for widget in all_widgets(row) if widget.get_css_name() == "check")
    name = next(widget for widget in all_widgets(row) if isinstance(widget, Gtk.Label))
    wait_until(lambda: tick.get_width() > 0 and name.get_width() > 0)
    left = x_in(row, popover)
    tick_start, name_start = x_in(tick, popover) - left, x_in(name, popover) - left
    height = row.get_height()
    popover.popdown()
    wait_until(lambda: not popover.get_mapped())
    return height, tick.get_width(), round(tick_start), round(name_start)


def x_in(widget: Gtk.Widget, popover: Gtk.Popover) -> float:
    found, point = widget.compute_point(popover, Graphene.Point())
    assert found
    return point.x
