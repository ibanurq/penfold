"""The floating annotation bar: the tools, by group, and the colour.

It floats at the bottom of the document, centred, left of the zoom buttons. The pencil of the header shows and hides
it. The tools and the colour are the window's actions "annotation-tool" and "annotation-color", whose states it shows.
Select Text is always in it; the other tools only if they are not hidden (the setting "hidden-annotation-tools",
shared by every window), and a group with none of its tools shown leaves out its separator too. The last button,
three dots, opens the list of the tools to tick those shown, by group (the actions "bar-tools.arrow"…).
The stamp tool's button has an arrow: chosen, it opens the menu of Penfold's stamps above it, in their three groups;
each item is the window's action "put-stamp" with the stamp's name.
"""

import enum
from collections.abc import Callable, Collection, Iterable
from gettext import gettext as _

from gi.repository import Gio, GLib, Gtk

from penfold.document.annotations import Kind
from penfold.ui.annotation_icons import KIND_ICONS, SELECT_TEXT_ICON, kind_names, stamp_menu
from penfold.ui.palette import ANNOTATION_COLORS, color_circle, color_swatch, show_color
from penfold.ui.tick_list import TickList

TOOL_ACTION = "win.annotation-tool"
COLOR_ACTION = "win.annotation-color"
STAMP_ACTION = "win.put-stamp"
# The setting with the tools left out of the bar: a list of their values.
HIDDEN_TOOLS_KEY = "hidden-annotation-tools"
# The bar's actions to show or hide each tool but Select Text, with a true or false state: "bar-tools.arrow".
SHOWN_TOOLS_ACTIONS = "bar-tools"
# The button that opens the list of the tools.
CHOOSE_TOOLS_ICON = "view-more-horizontal-symbolic"
# The arrow of the buttons that open something above them, as the colour button's.
UP_ARROW_ICON = "pan-up-symbolic"
# The room the zoom buttons take at the right of the document, which the bar leaves free.
ZOOM_BUTTONS_ROOM = 72
BAR_MARGIN = 18
# The padding style.css gives the bar on each side.
BAR_PADDING = 6
# The space left between the bar and the zoom buttons when they rise above it.
ZOOM_LIFT_GAP = 12


class Tool(enum.Enum):
    """The tools of the bar; one is chosen at a time."""

    SELECT = "select"
    HIGHLIGHT = "highlight"
    UNDERLINE = "underline"
    SQUIGGLY = "squiggly"
    STRIKE_OUT = "strike-out"
    RECTANGLE = "rectangle"
    CIRCLE = "circle"
    POLYGON = "polygon"
    CLOUD = "cloud"
    ARROW = "arrow"
    POLYLINE = "polyline"
    FREEHAND = "freehand"
    COMMENT = "comment"
    TEXT_BOX = "text-box"
    CALLOUT = "callout"
    IMAGE = "image"
    STAMP = "stamp"
    FILE_ATTACHMENT = "file-attachment"

    @property
    def kind(self) -> Kind | None:
        """The type of annotation it makes; None for Select Text."""
        return TOOL_KINDS.get(self)


TOOL_KINDS = {
    Tool.HIGHLIGHT: Kind.HIGHLIGHT,
    Tool.UNDERLINE: Kind.UNDERLINE,
    Tool.SQUIGGLY: Kind.SQUIGGLY,
    Tool.STRIKE_OUT: Kind.STRIKE_OUT,
    Tool.RECTANGLE: Kind.RECTANGLE,
    Tool.CIRCLE: Kind.CIRCLE,
    Tool.POLYGON: Kind.POLYGON,
    Tool.CLOUD: Kind.CLOUD,
    Tool.ARROW: Kind.ARROW,
    Tool.POLYLINE: Kind.POLYLINE,
    Tool.FREEHAND: Kind.FREEHAND,
    Tool.COMMENT: Kind.COMMENT,
    Tool.TEXT_BOX: Kind.TEXT_BOX,
    Tool.CALLOUT: Kind.CALLOUT,
    Tool.IMAGE: Kind.IMAGE,
    Tool.STAMP: Kind.STAMP,
    Tool.FILE_ATTACHMENT: Kind.FILE_ATTACHMENT,
}
# The tools by group, in the order of the print dialogue; the last, of the other types (a file is not text).
TOOL_GROUPS = (
    (Tool.SELECT,),
    (Tool.HIGHLIGHT, Tool.UNDERLINE, Tool.SQUIGGLY, Tool.STRIKE_OUT),
    (Tool.RECTANGLE, Tool.CIRCLE, Tool.POLYGON, Tool.CLOUD, Tool.ARROW, Tool.POLYLINE, Tool.FREEHAND),
    (Tool.COMMENT, Tool.TEXT_BOX, Tool.CALLOUT),
    (Tool.IMAGE, Tool.STAMP),
    (Tool.FILE_ATTACHMENT,),
)


def hidden_tools(values: Iterable[str]) -> frozenset[Tool]:
    """The tools that the setting's values hide; never Select Text, and a value that names no tool is left out."""
    tools = {tool.value: tool for tool in Tool if tool is not Tool.SELECT}
    return frozenset(tools[value] for value in values if value in tools)


def tool_icon(tool: Tool) -> str:
    """The icon of a tool: that of the annotation type it makes."""
    return KIND_ICONS[tool.kind] if tool.kind else SELECT_TEXT_ICON


def tool_names() -> dict[Tool, str]:
    """The name of each tool, for its tooltip (translated when called): that of its type, or what it does.

    The file attachment's says what it does, as its file chooser does: "Attach File".
    """
    kinds = kind_names()
    names = {tool: kinds[tool.kind] if tool.kind else _("Select Text") for tool in Tool}
    return {**names, Tool.FILE_ATTACHMENT: attach_file_name()}


def attach_file_name() -> str:
    """The name of the file attachment tool, and the title of its file chooser (translated when called)."""
    return _("Attach File")


class AnnotationToolbar(Gtk.Box):
    """A card with the tool buttons, separated by group, and the colour button that opens the palette above.

    It is grey, with a thin edge and a soft shadow, so that it stands out on a white page (style.css).
    """

    __gtype_name__ = "PenfoldAnnotationToolbar"

    def __init__(self, choose_hidden: Callable[[frozenset[Tool]], None]) -> None:
        """Create the bar, hidden until the pencil shows it, with every tool until show_tools leaves some out.

        Ticking or unticking a tool in its list asks choose_hidden to hide the tools given (to keep them in the
        setting); the bar changes once show_tools is told.
        """
        super().__init__(spacing=4, halign=Gtk.Align.START, valign=Gtk.Align.END, visible=False)
        self._choose_hidden = choose_hidden
        self._hidden: frozenset[Tool] = frozenset()
        self.set_margin_bottom(BAR_MARGIN)
        self.add_css_class("annotation-bar")
        names = tool_names()
        self.tool_buttons: dict[Tool, Gtk.ToggleButton] = {}
        # The separator in front of each group but the first.
        self._group_separators: list[Gtk.Separator] = []
        for index, group in enumerate(TOOL_GROUPS):
            if index:
                separator = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
                self._group_separators.append(separator)
                self.append(separator)
            for tool in group:
                button = Gtk.ToggleButton(icon_name=tool_icon(tool), tooltip_text=names[tool], action_name=TOOL_ACTION)
                button.set_action_target_value(GLib.Variant.new_string(tool.value))
                button.add_css_class("flat")
                if tool is Tool.STAMP:
                    button.set_child(_with_arrow(tool_icon(tool)))
                    button.update_property([Gtk.AccessibleProperty.LABEL], [names[tool]])
                self.tool_buttons[tool] = button
                self.append(button)
        self.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        self.swatch = color_swatch(ANNOTATION_COLORS[0])
        circles = Gtk.Box(spacing=9, margin_top=6, margin_bottom=6, margin_start=3, margin_end=3)
        for value in ANNOTATION_COLORS:
            circle = color_circle(value, COLOR_ACTION)
            # Choosing a colour closes the palette, so the page can be annotated at once.
            circle.connect("clicked", lambda _circle: self.color_button.popdown())
            circles.append(circle)
        self.color_button = Gtk.MenuButton(
            child=self.swatch,
            tooltip_text=_("Color"),
            popover=Gtk.Popover(child=circles),
            direction=Gtk.ArrowType.UP,
            always_show_arrow=True,
        )
        self.color_button.add_css_class("flat")
        # Without a name of its own, screen readers would read the names of the colours in its open palette.
        self.color_button.update_property([Gtk.AccessibleProperty.LABEL], [_("Color")])
        self.append(self.color_button)
        self.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        self.tools_button = self._tools_button(names)
        self.append(self.tools_button)

    def _tools_button(self, names: dict[Tool, str]) -> Gtk.MenuButton:
        """The three dots: the list of the tools but Select Text, by group, to tick those shown in the bar."""
        actions = Gio.SimpleActionGroup()
        self._shown_actions: dict[Tool, Gio.SimpleAction] = {}
        for tool in Tool:
            if tool is not Tool.SELECT:
                action = Gio.SimpleAction.new_stateful(tool.value, None, GLib.Variant.new_boolean(True))
                action.connect("change-state", self._on_tool_ticked, tool)
                actions.add_action(action)
                self._shown_actions[tool] = action
        self.insert_action_group(SHOWN_TOOLS_ACTIONS, actions)
        groups = [[(names[tool], f"{SHOWN_TOOLS_ACTIONS}.{tool.value}") for tool in group] for group in TOOL_GROUPS[1:]]
        # Translators: tooltip of the button of the annotation bar that lists its tools, to choose those shown.
        name = _("Choose Tools")
        button = Gtk.MenuButton(
            icon_name=CHOOSE_TOOLS_ICON, tooltip_text=name, popover=TickList(groups), direction=Gtk.ArrowType.UP
        )
        button.add_css_class("flat")
        button.update_property([Gtk.AccessibleProperty.LABEL], [name])
        return button

    def _on_tool_ticked(self, _action: Gio.SimpleAction, shown: GLib.Variant, tool: Tool) -> None:
        self._choose_hidden(self._hidden - {tool} if shown.get_boolean() else self._hidden | {tool})

    def show_tools(self, hidden: Collection[Tool]) -> None:
        """Show the buttons of the tools that are not hidden, and the separator of each group that has one shown.

        Select Text, alone in the first group, is always shown: so a separator never stands first, or by another.
        """
        self._hidden = frozenset(hidden)
        for tool, button in self.tool_buttons.items():
            button.set_visible(tool is Tool.SELECT or tool not in hidden)
        for tool, action in self._shown_actions.items():
            action.set_state(GLib.Variant.new_boolean(tool not in hidden))
        for separator, group in zip(self._group_separators, TOOL_GROUPS[1:], strict=True):
            separator.set_visible(any(tool not in hidden for tool in group))

    def natural_width(self) -> int:
        """How wide the bar is, shown or hidden: its buttons and its padding (GTK measures a hidden one as nothing)."""
        layout = self.get_layout_manager()
        assert layout is not None
        return layout.measure(self, Gtk.Orientation.HORIZONTAL, -1)[1] + 2 * BAR_PADDING

    def show_color(self, value: str) -> None:
        """Show the colour chosen on the colour button."""
        show_color(self.swatch, value)

    def show_stamp_menu(self, on_closed: Callable[[], None]) -> Gtk.PopoverMenu:
        """Open the menu of the stamps above the stamp tool's button; on_closed is told once it has closed.

        It is told after the action of the item chosen, if one was, has run.
        """
        menu = Gtk.PopoverMenu.new_from_model(stamp_menu(STAMP_ACTION))
        menu.set_parent(self.tool_buttons[Tool.STAMP])
        menu.set_position(Gtk.PositionType.TOP)

        def closed(_menu: Gtk.PopoverMenu) -> None:
            GLib.idle_add(forget)  # After the item's action, and outside the popover's own signal.

        def forget() -> bool:
            menu.unparent()
            on_closed()
            return GLib.SOURCE_REMOVE

        menu.connect("closed", closed)
        menu.popup()
        return menu


def _with_arrow(icon: str) -> Gtk.Widget:
    """An icon with an arrow up beside it, for a button that opens something above it."""
    box = Gtk.Box(spacing=4)
    box.append(Gtk.Image(icon_name=icon))
    box.append(Gtk.Image(icon_name=UP_ARROW_ICON))
    return box


def bar_position(document_width: int, bar_width: int) -> int:
    """Where the bar starts: centred on the document, or further left to leave the zoom buttons free.

    When the zoom buttons rise above the bar, it stays centred: the same space at each side.
    """
    centred = (document_width - bar_width) // 2
    if not fits_beside_zoom_buttons(document_width, bar_width):
        return max(0, centred)
    return min(centred, document_width - ZOOM_BUTTONS_ROOM - bar_width)


def fits_beside_zoom_buttons(document_width: int, bar_width: int) -> bool:
    """Whether the bar and the zoom buttons fit side by side; if not, the zoom buttons rise above the bar."""
    return bar_width + ZOOM_BUTTONS_ROOM <= document_width
