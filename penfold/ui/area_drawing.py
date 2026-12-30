"""Selecting an area of a page: a rectangle drawn over it by dragging, with the tool of the header or with Alt.

With the tool chosen, or Alt held, a press on a page starts the rectangle before anything there answers it: the text, a
link, a form field or the annotation tool. It stays inside the page where it starts, and is shown until it is told to
go. The document view owns the drawer; what is done with the area is area_selecting.py's.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from gi.repository import Adw, Gdk, Graphene, Gsk, Gtk

from penfold.document.geometry import Rectangle
from penfold.rendering.layout import ShownPage

if TYPE_CHECKING:
    from penfold.ui.document_view import DocumentView

Point = tuple[float, float]
# The rectangle's line, in pixels, and how much of the accent colour is over the page inside it.
BORDER_WIDTH = 1.5
FILL_OPACITY = 0.2
# A drag narrower or shorter than this, in pixels, is a click: it selects nothing.
SMALLEST_SIDE = 3.0


@dataclass(frozen=True)
class SelectedArea:
    """An area of a page: the page, the rectangle in points of the page as shown, and where in the view the drag is."""

    page: ShownPage
    rectangle: Rectangle
    end: Point


class AreaDrawer:
    """Draws rectangles over the pages of a view; each one finished is told with the view's "area-selected"."""

    def __init__(self, view: "DocumentView") -> None:
        """Listen to the drags over a view, before the view and what is on it do."""
        self._view = view
        # Whether the tool is chosen; without it, only Alt starts a rectangle.
        self.chosen = False
        # The rectangle shown, while it is drawn and until clear.
        self.area: SelectedArea | None = None
        # The page the drag now going on started on, and the point there, in points.
        self._start: tuple[ShownPage, Point] | None = None
        self._gesture = Gtk.GestureDrag(button=Gdk.BUTTON_PRIMARY, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        self._gesture.connect("drag-begin", self._on_drag_begin)
        self._gesture.connect("drag-update", self._on_drag_update)
        self._gesture.connect("drag-end", self._on_drag_end)
        self._gesture.connect("cancel", self._on_cancel)
        view.add_controller(self._gesture)

    @property
    def is_drawing(self) -> bool:
        """Whether a rectangle is being drawn: the button is held."""
        return self._start is not None

    @property
    def takes_the_pointer(self) -> bool:
        """Whether what is under the pointer does not matter now: the tool is chosen, or a rectangle being drawn."""
        return self.chosen or self.is_drawing

    def clear(self) -> None:
        """Take the rectangle away; one being drawn is forgotten, and the rest of its drag does nothing."""
        self._start, self.area = None, None
        self._view.queue_draw()

    def press(self, x: float, y: float) -> bool:
        """Start a rectangle at a point of the view; return whether it can: it is on a page that may be copied.

        As any edit does, it first accepts what is being edited on a page.
        """
        view = self._view
        if view.renderer is None or not view.can_copy or view.presenting:
            return False
        found = view.view_pointer.page_point(x, y)
        if found is None:
            return False
        view.finish_editing()
        view.conversation_hover.close()
        view.clear_selection()
        view.grab_focus()
        self.area = None
        self._start = view.renderer.layout[found.page], (found.x, found.y)
        view.view_pointer.show_cursor(x, y)
        return True

    def drag(self, x: float, y: float) -> None:
        """Draw the rectangle to a point of the view, or to the edge of its page if it is off it."""
        if self._start is None:
            return
        page, (start_x, start_y) = self._start
        point = self._view.point_on_page(page, x, y)
        if point is None:
            return
        width, height = page.size
        end_x, end_y = min(max(point[0], 0.0), width), min(max(point[1], 0.0), height)
        rectangle = (min(start_x, end_x), min(start_y, end_y), max(start_x, end_x), max(start_y, end_y))
        self.area = SelectedArea(page, rectangle, self._view.point_in_view(page, (end_x, end_y)))
        self._view.queue_draw()

    def release(self, x: float, y: float) -> None:
        """The end of the drag: tell the area drawn, which is still shown; a click draws none."""
        if self._start is None:
            return
        self.drag(x, y)
        self._start = None
        self._view.view_pointer.show_cursor(x, y)
        if self.area is None:
            return
        left, top, right, bottom = self.area.rectangle
        if min(right - left, bottom - top) * self._view.zoom < SMALLEST_SIDE:
            self.clear()
            return
        self._view.emit("area-selected", self.area)

    def snapshot(self, snapshot: Gtk.Snapshot, page: ShownPage, origin: Point, zoom: float) -> None:
        """Draw the rectangle, if it is on this page, which is drawn from origin (pixels of the view)."""
        if self.area is None or self.area.page != page:
            return
        left, top, right, bottom = self.area.rectangle
        x, y = origin
        bounds = Graphene.Rect().init(x + left * zoom, y + top * zoom, (right - left) * zoom, (bottom - top) * zoom)
        border = Gsk.RoundedRect()  # init_from_rect fills it in place (what it returns is empty in Python).
        border.init_from_rect(bounds, 0)
        color = Adw.StyleManager.get_default().get_accent_color_rgba()
        fill = color.copy()
        fill.alpha = FILL_OPACITY
        snapshot.append_color(fill, bounds)
        snapshot.append_border(border, [BORDER_WIDTH] * 4, [color] * 4)

    def _on_drag_begin(self, gesture: Gtk.GestureDrag, x: float, y: float) -> None:
        """Take the press, so that nothing under it answers, or let it go on to whatever is there."""
        alt = bool(gesture.get_current_event_state() & Gdk.ModifierType.ALT_MASK)
        started = (self.chosen or alt) and self.press(x, y)
        gesture.set_state(Gtk.EventSequenceState.CLAIMED if started else Gtk.EventSequenceState.DENIED)

    def _on_drag_update(self, gesture: Gtk.GestureDrag, offset_x: float, offset_y: float) -> None:
        _found, x, y = gesture.get_start_point()
        self.drag(x + offset_x, y + offset_y)

    def _on_cancel(self, _gesture: Gtk.GestureDrag, _sequence: Gdk.EventSequence | None) -> None:
        """Something took the mouse: a rectangle half drawn goes, but not one finished, whose menu also takes it."""
        if self.is_drawing:
            self.clear()

    def _on_drag_end(self, gesture: Gtk.GestureDrag, offset_x: float, offset_y: float) -> None:
        _found, x, y = gesture.get_start_point()
        self.release(x + offset_x, y + offset_y)
