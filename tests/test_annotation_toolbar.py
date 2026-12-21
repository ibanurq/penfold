"""The pencil and the floating annotation bar."""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gio, GLib, Gtk

from penfold import config
from penfold.document.annotations import Kind
from penfold.ui.annotation_icons import KIND_ICONS, SELECT_TEXT_ICON
from penfold.ui.annotation_toolbar import (
    HIDDEN_TOOLS_KEY,
    TOOL_GROUPS,
    ZOOM_BUTTONS_ROOM,
    ZOOM_LIFT_GAP,
    Tool,
    bar_position,
    fits_beside_zoom_buttons,
    hidden_tools,
    tool_names,
)
from penfold.ui.palette import ANNOTATION_COLORS
from penfold.ui.tick_list import TickList
from tests.gtk_helpers import process_pending_events, wait_until_stable
from tests.sample_pdfs import make_pdf, make_pdf_with_permissions
from tests.test_document_window import action_enabled, open_and_wait, shown_window, window

if TYPE_CHECKING:
    from collections.abc import Iterator

    from penfold.application import PenfoldApplication
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]


@pytest.fixture
def bar_at_start() -> "Iterator[None]":
    """Turn "Show Annotation Bar at Start" on, and back to its default afterwards (settings are shared)."""
    settings = Gio.Settings(schema_id=config.APP_ID)
    settings.set_boolean("show-annotation-bar", True)
    yield
    settings.reset("show-annotation-bar")


@pytest.fixture
def settings() -> "Iterator[Gio.Settings]":
    """The settings, with the tools of the bar back to their default afterwards (settings are shared)."""
    shared = Gio.Settings(schema_id=config.APP_ID)
    yield shared
    shared.reset(HIDDEN_TOOLS_KEY)


def hide(settings: Gio.Settings, *tools: Tool) -> None:
    settings.set_strv(HIDDEN_TOOLS_KEY, [tool.value for tool in tools])


def shown_tools(window: "PenfoldWindow") -> list[Tool]:
    return [tool for tool, button in window.annotation_toolbar.tool_buttons.items() if button.get_visible()]


def shown_separators(window: "PenfoldWindow") -> int:
    """How many separators the bar shows, those in front of the colour and of the three dots included."""
    bar = window.annotation_toolbar
    return sum(1 for child in children(bar) if isinstance(child, Gtk.Separator) and child.get_visible())


def children(widget: Gtk.Widget) -> "list[Gtk.Widget]":
    found = []
    child = widget.get_first_child()
    while child is not None:
        found.append(child)
        child = child.get_next_sibling()
    return found


def tool_in_use(window: "PenfoldWindow") -> Tool:
    return window.annotating.tool


def choose(window: "PenfoldWindow", tool: Tool) -> None:
    window.activate_action("win.annotation-tool", GLib.Variant.new_string(tool.value))


def test_the_pencil_shows_and_hides_the_bar(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert not action_enabled(window, "annotate")  # No document yet.
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    bar = window.annotation_toolbar
    assert (action_enabled(window, "annotate"), bar.get_visible()) == (True, False)
    window.activate_action("win.annotate", None)
    process_pending_events()
    assert bar.get_visible()
    assert window.toast_overlay.has_css_class("annotation-bar-shown")  # The toasts rise above the bar.
    assert bar.tool_buttons[Tool.SELECT].get_active()  # Select Text, by default.
    window.activate_action("win.annotate", None)
    assert not bar.get_visible()
    assert not window.toast_overlay.has_css_class("annotation-bar-shown")


def test_one_tool_is_chosen_and_stays_until_the_bar_is_hidden(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    window.activate_action("win.annotate", None)
    choose(window, Tool.ARROW)
    process_pending_events()
    buttons = window.annotation_toolbar.tool_buttons
    assert [tool for tool, button in buttons.items() if button.get_active()] == [Tool.ARROW]
    assert (window.annotating.tool, window.document_view.view_pointer._drawing_cursor) == (Tool.ARROW, "crosshair")
    choose(window, Tool.HIGHLIGHT)
    # It selects text, with the text cursor.
    assert (window.annotating.tool, window.document_view.view_pointer._drawing_cursor) == (Tool.HIGHLIGHT, None)
    window.activate_action("win.annotate", None)  # Hiding the bar goes back to Select Text.
    assert window.annotating.tool == Tool.SELECT


def test_the_colour_starts_yellow_and_shows_on_its_button(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    annotating, swatch = window.annotating, window.annotation_toolbar.swatch
    assert (annotating.color, swatch.has_css_class("palette-color-0")) == ((0xF9 / 255, 0xF0 / 255, 0x6B / 255), True)
    window.activate_action("win.annotation-color", GLib.Variant.new_string(ANNOTATION_COLORS[2]))
    assert (swatch.has_css_class("palette-color-2"), swatch.has_css_class("palette-color-0")) == (True, False)
    window.activate_action("win.annotation-color", GLib.Variant.new_string("#000000"))  # Not one of the six.
    assert swatch.has_css_class("palette-color-2")


def test_choosing_a_colour_closes_the_palette(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    window.activate_action("win.annotate", None)
    bar = window.annotation_toolbar
    # Grey, with its own style, not the zoom buttons' dark one.
    assert (bar.has_css_class("annotation-bar"), bar.has_css_class("osd")) == (True, False)
    bar.color_button.popup()
    process_pending_events()
    popover = bar.color_button.get_popover()
    assert popover is not None
    circles = popover.get_child()
    assert circles is not None
    assert popover.get_visible()
    red = next(circle for circle in circles if circle.has_css_class("palette-color-4"))
    assert isinstance(red, Gtk.ToggleButton)
    red.emit("clicked")
    process_pending_events()
    assert (window.annotating.color, popover.get_visible()) == ((0xF6 / 255, 0x61 / 255, 0x51 / 255), False)


def test_a_pdf_that_does_not_allow_annotating_greys_out_the_pencil(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    window.activate_action("win.annotate", None)
    assert open_and_wait(window, make_pdf_with_permissions(tmp_path / "locked.pdf", "modify_form"))
    assert (action_enabled(window, "annotate"), window.annotation_toolbar.get_visible()) == (False, False)
    assert open_and_wait(window, make_pdf_with_permissions(tmp_path / "notes.pdf", "modify_annotation"))
    assert action_enabled(window, "annotate")


def test_the_bar_is_centred_left_of_the_zoom_buttons() -> None:
    assert bar_position(1000, 400) == 300
    assert bar_position(520, 400) == 520 - ZOOM_BUTTONS_ROOM - 400  # Moved left to leave them free.
    assert bar_position(436, 400) == 18  # They rise above it: centred, the same space at each side.
    assert bar_position(300, 400) == 0


def test_the_zoom_buttons_rise_only_when_they_do_not_fit_beside_the_bar() -> None:
    assert fits_beside_zoom_buttons(400 + ZOOM_BUTTONS_ROOM, 400)
    assert not fits_beside_zoom_buttons(400 + ZOOM_BUTTONS_ROOM - 1, 400)


def test_in_a_narrow_window_the_zoom_buttons_rise_above_the_bar(
    window: "PenfoldWindow", application: "PenfoldApplication", tmp_path: Path
) -> None:
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    window.activate_action("win.annotate", None)
    bar_width = window.annotation_toolbar.get_preferred_size()[1].width  # Measured while shown: hidden, it takes none.
    # One pixel short of fitting, in a window made at that size (shown, on Windows, it follows no new size).
    with shown_window(application, bar_width + ZOOM_BUTTONS_ROOM - 1, 700) as narrow:
        assert open_and_wait(narrow, make_pdf(tmp_path / "narrow.pdf"))
        bar, zoom = narrow.annotation_toolbar, narrow.zoom_controls

        def zoom_bottom() -> float:
            bounds = zoom.compute_bounds(narrow.document_overlay)[1]
            return bounds.get_y() + bounds.get_height()

        narrow.split_view.set_show_sidebar(False)
        wait_until_stable(zoom_bottom)
        resting = zoom_bottom()
        narrow.activate_action("win.annotate", None)
        wait_until_stable(zoom_bottom)
        bar_top = bar.compute_bounds(narrow.document_overlay)[1].get_y()
        assert zoom_bottom() == bar_top - ZOOM_LIFT_GAP
        narrow.activate_action("win.annotate", None)  # Hidden: they go back down.
        wait_until_stable(zoom_bottom)
        assert zoom_bottom() == resting


def test_each_tool_has_the_icon_of_its_type_in_the_panel(window: "PenfoldWindow") -> None:
    for tool, button in window.annotation_toolbar.tool_buttons.items():
        expected = KIND_ICONS[tool.kind] if tool.kind else SELECT_TEXT_ICON
        child = button.get_child()
        if isinstance(child, Gtk.Box):  # The stamp tool's: its icon, then an arrow.
            child = child.get_first_child()
        icon = child.get_icon_name() if isinstance(child, Gtk.Image) else button.get_icon_name()
        assert icon == expected
    assert set(KIND_ICONS) == set(Kind)


def test_by_default_a_document_opens_without_the_bar(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert Gio.Settings(schema_id=config.APP_ID).get_boolean("show-annotation-bar") is False
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    assert not window.annotation_toolbar.get_visible()


@pytest.mark.usefixtures("bar_at_start")
def test_with_the_preference_each_document_opens_with_the_bar(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf(tmp_path / "first.pdf"))
    process_pending_events()
    assert (window.annotation_toolbar.get_visible(), window.annotating.tool) == (True, Tool.SELECT)
    window.activate_action("win.annotate", None)  # Hidden by hand, the next document shows it again.
    assert open_and_wait(window, make_pdf(tmp_path / "second.pdf"))
    process_pending_events()
    assert window.annotation_toolbar.get_visible()


@pytest.mark.usefixtures("bar_at_start")
def test_a_pdf_that_may_not_be_annotated_opens_without_the_bar(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf_with_permissions(tmp_path / "locked.pdf", "modify_form"))
    process_pending_events()
    assert (window.annotation_toolbar.get_visible(), action_enabled(window, "annotate")) == (False, False)


def test_the_setting_hides_tools_but_never_select_text() -> None:
    assert hidden_tools(["arrow", "select", "nothing", "stamp"]) == {Tool.ARROW, Tool.STAMP}


def test_by_default_seven_tools_are_left_out_of_the_bar(window: "PenfoldWindow") -> None:
    default = {
        Tool.SQUIGGLY,
        Tool.STRIKE_OUT,
        Tool.CLOUD,
        Tool.POLYLINE,
        Tool.FREEHAND,
        Tool.STAMP,
        Tool.FILE_ATTACHMENT,
    }
    assert hidden_tools(Gio.Settings(schema_id=config.APP_ID).get_strv(HIDDEN_TOOLS_KEY)) == default
    assert shown_tools(window) == [tool for tool in Tool if tool not in default]
    # Every group but the last (Attach File alone) has a tool shown, then the colour and the three dots.
    assert shown_separators(window) == len(TOOL_GROUPS)


def test_hiding_tools_changes_the_bar_of_every_window_at_once(window: "PenfoldWindow", settings: Gio.Settings) -> None:
    from penfold.ui.window import PenfoldWindow

    application = window.get_application()
    assert application is not None
    other = PenfoldWindow(application)
    try:
        hide(settings, Tool.CIRCLE, Tool.COMMENT)
        everything_but = [tool for tool in Tool if tool not in {Tool.CIRCLE, Tool.COMMENT}]
        assert shown_tools(window) == shown_tools(other) == everything_but
        settings.reset(HIDDEN_TOOLS_KEY)
        assert Tool.STAMP not in shown_tools(other)
    finally:
        other.destroy()


def test_a_group_without_a_tool_shown_leaves_out_its_separator(window: "PenfoldWindow", settings: Gio.Settings) -> None:
    hide(settings, Tool.IMAGE, Tool.STAMP, Tool.COMMENT, Tool.TEXT_BOX, Tool.CALLOUT)
    assert shown_separators(window) == len(TOOL_GROUPS) - 1
    hide(settings, *(tool for tool in Tool if tool is not Tool.SELECT))
    # Select Text, the colour and the three dots, with a separator between each.
    assert shown_tools(window) == [Tool.SELECT]
    assert shown_separators(window) == 2


def test_hiding_the_tool_in_use_goes_back_to_select_text(
    window: "PenfoldWindow", tmp_path: Path, settings: Gio.Settings
) -> None:
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    window.activate_action("win.annotate", None)
    choose(window, Tool.ARROW)
    hide(settings, Tool.CIRCLE)
    assert tool_in_use(window) is Tool.ARROW
    hide(settings, Tool.ARROW)
    assert tool_in_use(window) is Tool.SELECT
    assert window.annotation_toolbar.tool_buttons[Tool.SELECT].get_active()
    assert window.annotation_toolbar.get_visible()  # The bar stays.


def test_the_panel_leaves_room_for_the_tools_shown(
    window: "PenfoldWindow", tmp_path: Path, settings: Gio.Settings
) -> None:
    every_tool_but_select = [tool for tool in Tool if tool is not Tool.SELECT]
    hide(settings, *every_tool_but_select)
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    window.set_default_size(1000, 700)
    window.sidebar.emit("resized", 1300)
    widest = window.split_view.get_max_sidebar_width()
    narrow_bar = window.annotation_toolbar.natural_width()
    hide(settings)
    assert window.annotation_toolbar.natural_width() > narrow_bar
    assert window.split_view.get_max_sidebar_width() < widest  # Narrower, for the wider bar.
    hide(settings, *every_tool_but_select)
    assert window.split_view.get_max_sidebar_width() == widest  # The width chosen comes back.


def tool_list(window: "PenfoldWindow") -> TickList:
    ticks = window.annotation_toolbar.tools_button.get_popover()
    assert isinstance(ticks, TickList)
    return ticks


def test_the_three_dots_at_the_end_list_the_tools_by_group_but_select_text(window: "PenfoldWindow") -> None:
    bar = window.annotation_toolbar
    *_rest, separator, button = children(bar)
    assert (isinstance(separator, Gtk.Separator), button) == (True, bar.tools_button)
    assert bar.tools_button.get_icon_name() == "view-more-horizontal-symbolic"
    ticks = tool_list(window)
    names = tool_names()
    assert [row.get_label() for row in ticks.rows] == [names[tool] for tool in Tool if tool is not Tool.SELECT]
    column = ticks.get_child()
    assert column is not None
    assert sum(isinstance(child, Gtk.Separator) for child in children(column)) == len(TOOL_GROUPS) - 2
    # The tools hidden by default are not ticked.
    ticked = [row.get_active() for row in ticks.rows]
    assert ticked == [tool in shown_tools(window) for tool in Tool if tool is not Tool.SELECT]


def test_ticking_a_tool_in_the_list_shows_it_and_keeps_it(window: "PenfoldWindow", settings: Gio.Settings) -> None:
    rows = {row.get_label(): row for row in tool_list(window).rows}
    names = tool_names()
    rows[names[Tool.STAMP]].activate()
    assert Tool.STAMP in shown_tools(window)
    assert Tool.STAMP not in hidden_tools(settings.get_strv(HIDDEN_TOOLS_KEY))
    rows[names[Tool.ARROW]].activate()
    assert Tool.ARROW not in shown_tools(window)
    assert not rows[names[Tool.ARROW]].get_active()
    # Back to the default, the setting is left at its default, so that a new default reaches it.
    rows[names[Tool.ARROW]].activate()
    rows[names[Tool.STAMP]].activate()
    assert settings.get_user_value(HIDDEN_TOOLS_KEY) is None


def test_the_list_follows_the_setting(window: "PenfoldWindow", settings: Gio.Settings) -> None:
    hide(settings, Tool.HIGHLIGHT)
    assert [row.get_active() for row in tool_list(window).rows] == [
        tool is not Tool.HIGHLIGHT for tool in Tool if tool is not Tool.SELECT
    ]
