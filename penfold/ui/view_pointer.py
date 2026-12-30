"""The mouse and the keyboard over the document view: what is under the pointer, and what is done there.

A press, a drag, the wheel or a key: selecting text, drawing shapes, following links, opening menus, the slides.
Measures are in logical pixels unless they say "points" (PDF units).
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from gi.repository import Gdk, Gtk, Poppler

from penfold.document.annotations import ICONS, MULTIMEDIA, Annotation, Hit, Kind, hit, topmost
from penfold.rendering.layout import ShownPage
from penfold.rendering.page_content import ExternalTarget, InternalTarget, Link
from penfold.ui.page_placement import PageBox, clamp_zoom
from penfold.ui.text_selection import PagePoint, TextSelection

if TYPE_CHECKING:
    from penfold.ui.document_view import DocumentView

# Ctrl + wheel: each step of the wheel multiplies or divides the zoom by this.
WHEEL_ZOOM_FACTOR = 1.1
SCROLL_STEP = 48
# A press that moves less than this, in pixels, is a click (it follows links), not a drag.
DRAG_THRESHOLD = 3
# Makes the annotation of a shape from its page and the points of the page (as shown) the drag has gone through, from
# where it started to where it is now; None for one too small to keep (a click).
ShapeMaker = Callable[[ShownPage, list[tuple[float, float]]], Annotation | None]
# How far from a line a click still reaches it, in pixels of the screen.
HIT_REACH = 4.0
SELECTION_STYLES = {1: Poppler.SelectionStyle.GLYPH, 2: Poppler.SelectionStyle.WORD, 3: Poppler.SelectionStyle.LINE}
# The presses of a double click: on a comment's icon, it opens its conversation.
DOUBLE_CLICK = 2
# The cursor over a page to select an area of it.
AREA_CURSOR = "crosshair"


@dataclass(frozen=True)
class PageClick:
    """A click on a page: the source index of the page, the point on the unturned page and the point in the view."""

    page: int
    point: tuple[float, float]
    view_point: tuple[float, float]


@dataclass(frozen=True)
class AnnotationClick:
    """A right click or a long press on an annotation: the annotation and the point in the view."""

    annotation: Annotation
    x: float
    y: float


class ViewPointer:
    """What the mouse and the keyboard do over a document view: select text, draw shapes, follow links, open menus."""

    def __init__(self, view: "DocumentView") -> None:
        """Listen to the mouse and the keyboard over a view."""
        self._view = view
        self._press: PagePoint | None = None
        self._press_style = Poppler.SelectionStyle.GLYPH
        self._dragging = False
        # Where the pointer is over the view, while it is: None once it has left (an image to put waits for it).
        self.position: tuple[float, float] | None = None
        # The cursor over the pages while a tool that draws is chosen.
        self._drawing_cursor: str | None = None
        # While a tool draws shapes, a drag draws one instead of selecting text.
        self._shape_maker: ShapeMaker | None = None
        self._shape_start: PagePoint | None = None
        self._shape_trail: list[tuple[float, float]] = []
        # While a tool places things (view.placing), the press on a page told when it is released (page-clicked).
        self._click: PagePoint | None = None
        # Whether the press now going on has already done all it does: it applied a text box being written, or put an
        # image or a vertex (view.image_placer, view.vertex_drawer). The rest of that press (its drag and its release)
        # does nothing: it selects no text, follows no link, nor reaches the tool that comes back once the image is put.
        self._spent_press = False
        # On the slides, and at the edge of a page or pair shown alone, the wheel turned (in its steps) that has not
        # changed page yet.
        self.wheel = 0.0
        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect("scroll", self._on_scroll)
        self._view.add_controller(scroll)
        click = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        click.connect("pressed", self._on_pressed)
        self._view.add_controller(click)
        right_click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        right_click.connect("pressed", lambda _gesture, _presses, x, y: self._ask_for_menu(x, y))
        self._view.add_controller(right_click)
        long_press = Gtk.GestureLongPress(touch_only=True)
        long_press.connect("pressed", lambda _gesture, x, y: self._ask_for_menu(x, y))
        self._view.add_controller(long_press)
        self._drag = Gtk.GestureDrag(button=Gdk.BUTTON_PRIMARY)
        self._drag.connect("drag-update", self._on_drag_update)
        self._drag.connect("drag-end", self._on_drag_end)
        self._view.add_controller(self._drag)
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", self._on_enter)
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self._view.add_controller(motion)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key_pressed)
        self._view.add_controller(keys)
        # The name of a file attached to a page, while the pointer rests on its icon.
        self._view.set_has_tooltip(True)
        self._view.connect("query-tooltip", self._on_query_tooltip)

    def page_point(self, x: float, y: float, clamp: bool = False) -> PagePoint | None:
        """Convert a point of the widget to a point of a page; with clamp, the nearest page if it falls between."""
        hadjustment, vadjustment = self._view.get_hadjustment(), self._view.get_vadjustment()
        if hadjustment is None or vadjustment is None or not self._view.page_placement.boxes:
            return None
        content_x, content_y = x + hadjustment.get_value(), y + vadjustment.get_value()
        for box in self._view.page_placement.boxes:
            if box.x <= content_x <= box.x + box.width and box.y <= content_y <= box.bottom:
                return PagePoint(box.page, (content_y - box.y) / self._view.zoom, (content_x - box.x) / self._view.zoom)
        if not clamp:
            return None
        box = min(self._view.page_placement.boxes, key=lambda candidate: _distance(candidate, content_x, content_y))
        page_x = min(max(content_x, box.x), box.x + box.width)
        page_y = min(max(content_y, box.y), box.bottom)
        return PagePoint(box.page, (page_y - box.y) / self._view.zoom, (page_x - box.x) / self._view.zoom)

    def comment_at(self, x: float, y: float) -> Annotation | None:
        """Return the comment whose icon is under a point of the widget, if any."""
        found = self.icon_at(x, y)
        return found if found is not None and found.kind is Kind.COMMENT else None

    def icon_at(self, x: float, y: float) -> Annotation | None:
        """Return the comment or file attachment (ICONS) whose icon is under a point of the widget, if any."""
        point = self.page_point(x, y)
        if point is None or self._view.document is None or self._view.renderer is None:
            return None
        page = self._view.renderer.layout[point.page]
        for annotation in reversed(self._view.document.shown_annotations):  # The last made is on top.
            if annotation.kind in ICONS and annotation.page == page.source:
                left, top, right, bottom = self._view.upright_rectangle(page, annotation)
                if left <= point.x <= right and top <= point.y <= bottom:
                    return annotation
        return None

    def multimedia_at(self, x: float, y: float) -> Annotation | None:
        """Return the multimedia under a point of the widget, if it is the annotation there (annotation_at)."""
        found = self.annotation_at(x, y)
        return found if found is not None and found.kind in MULTIMEDIA else None

    def annotation_at(self, x: float, y: float) -> Annotation | None:
        """Return the annotation under a point of the widget, if any: the one it is most on, then the one on top."""
        point = self.page_point(x, y)
        if point is None or self._view.document is None or self._view.renderer is None:
            return None
        page = self._view.renderer.layout[point.page]
        source_x, source_y = page.to_source(point.x, point.y)
        reach = HIT_REACH / self._view.zoom
        hits: dict[int, Hit] = {}
        shown = self._view.document.shown_annotations
        for index, annotation in enumerate(shown):
            if annotation.page != page.source:
                continue
            if annotation.kind in ICONS:
                left, top, right, bottom = self._view.upright_rectangle(page, annotation)
                hits[index] = Hit.ON if left <= point.x <= right and top <= point.y <= bottom else Hit.NONE
            else:
                hits[index] = hit(annotation, source_x, source_y, reach)
        return topmost(shown, hits)

    def link_at(self, x: float, y: float) -> Link | None:
        """Return the link under a point of the widget, if any."""
        point = self.page_point(x, y)
        if point is None or self._view.content is None or self._view.renderer is None:
            return None
        page = self._view.renderer.layout[point.page]
        return self._view.content.link_at(page.source, *page.to_source(point.x, point.y))

    def file_name_at(self, x: float, y: float) -> tuple[str, Gdk.Rectangle] | None:
        """The name of the file attached to a page whose icon is under a point of the widget, and where its icon is."""
        icon = None if self._view.presenting else self.icon_at(x, y)
        place = None if icon is None else self._view.view_rectangle(icon)
        if icon is None or icon.file is None or place is None:
            return None
        return icon.file.name, place

    def _on_query_tooltip(self, _view: Gtk.Widget, x: int, y: int, keyboard_mode: bool, tooltip: Gtk.Tooltip) -> bool:
        """Show the name of a file attached to a page while the pointer rests on its icon (not while dragging)."""
        dragging = self._drag.is_active() or self._view.area_drawer.is_drawing
        found = None if keyboard_mode or dragging else self.file_name_at(x, y)
        if found is None:
            return False
        name, place = found
        tooltip.set_text(name)
        tooltip.set_tip_area(place)  # Off its icon, it goes.
        return True

    def _ask_for_menu(self, x: float, y: float) -> None:
        """Ask for the menu of the annotation under a point, if there is one; elsewhere, nothing happens."""
        self._view.conversation_hover.close()
        if self._view.presenting:
            return
        if self._view.text_editor is not None:
            self._view.text_editor.finish(apply=True)
        if self._view.handle_editor is not None:
            self._view.handle_editor.finish(apply=True)
        annotation = self.annotation_at(x, y)
        if annotation is not None:
            self._view.grab_focus()
            self._view.emit("annotation-menu-requested", AnnotationClick(annotation, x, y))

    def set_shape_maker(self, maker: "ShapeMaker | None") -> None:
        """Draw shapes with drags, made by maker from the page and the points dragged through; None to select text."""
        self._shape_maker = maker
        self._shape_start = None
        self._view.set_preview(None)
        self._view.queue_draw()

    def set_drawing_cursor(self, name: str | None) -> None:
        """Show this cursor over the pages, for a tool that draws; None for the usual ones (text, links)."""
        self._drawing_cursor = name
        if self.position is not None:
            self.show_cursor(*self.position)

    def show_cursor(self, x: float, y: float) -> None:
        """The drawing tool's cursor over pages; without one, a hand over links and the text cursor over pages.

        The text cursor only if the PDF lets its text be copied. Selecting an area, its own, whatever is there.
        """
        on_page = self.page_point(x, y) is not None
        if self._view.area_drawer.takes_the_pointer:
            self._view.set_cursor_from_name(AREA_CURSOR if on_page else None)
        elif self._view.handle_editor is not None:
            self._view.set_cursor_from_name(self._view.handle_editor.cursor_at(x, y))
        elif self._drawing_cursor is not None:
            self._view.set_cursor_from_name(self._drawing_cursor if on_page else None)
        elif self.link_at(x, y) is not None:
            self._view.set_cursor_from_name("pointer")
        elif (self._view.can_copy or self._view.marking) and on_page:
            self._view.set_cursor_from_name("text")
        else:
            self._view.set_cursor_from_name(None)

    def _on_pressed(self, _gesture: Gtk.GestureClick, n_press: int, x: float, y: float) -> None:
        """A press starts a selection (or a shape); a double click selects a word and a triple click a line.

        A double click on a comment's icon asks for its conversation instead. While a text box is being written, a press
        outside it only applies it.
        """
        self._view.conversation_hover.close()
        if self._view.text_editor is not None:
            self._view.text_editor.finish(apply=True)
            self._spent_press = True
            return
        self._view.grab_focus()
        if not self._view.presenting:  # The slides answer a click when it is released (_click_slide).
            self._press_on_page(n_press, x, y)

    def _press_on_page(self, n_press: int, x: float, y: float) -> None:
        """A press for the tool chosen, or for what is being edited; with Select Text, on the text."""
        self._spent_press = self._view.image_placer is not None or self._view.vertex_drawer is not None
        if self._view.handle_editor is not None:
            self._view.handle_editor.press(x, y)
            # A press away from the handles accepts them: like one that applies a text box, it does nothing else.
            self._spent_press = self._view.handle_editor is None
            return
        if self._view.image_placer is not None:
            self._view.set_selection(None)
            self._view.image_placer.press(x, y)
            return
        if self._view.vertex_drawer is not None:
            self._view.set_selection(None)
            self._view.vertex_drawer.press(x, y, n_press)
            return
        if self._shape_maker is not None:
            self._view.set_selection(None)
            self._shape_start = self.page_point(x, y)
            self._shape_trail = [] if self._shape_start is None else [(self._shape_start.x, self._shape_start.y)]
            return
        if self._view.placing:
            self._view.set_selection(None)
            self._click = self.page_point(x, y)
            return
        self._press_on_text(n_press, x, y)

    def _press_on_text(self, n_press: int, x: float, y: float) -> None:
        """Start a selection where pressed, of a word or a line with more presses; or open a comment's conversation.

        A double click on a file attachment's icon, or on multimedia, opens its file, as in the side panel.
        """
        if n_press == DOUBLE_CLICK and (clicked := self.icon_at(x, y) or self.multimedia_at(x, y)) is not None:
            self._press = None
            self._view.set_selection(None)
            if clicked.kind is Kind.COMMENT:
                self._view.emit("conversation-requested", clicked)
            elif clicked.file is not None:
                self._view.emit("file-requested", clicked)
            return
        self._press = self.page_point(x, y)
        self._press_style = SELECTION_STYLES.get(min(n_press, 3), Poppler.SelectionStyle.GLYPH)
        self._dragging = False
        if self._press is not None and n_press > 1:
            self._view.set_selection(TextSelection(self._press, self._press, self._press_style))

    def _on_drag_update(self, gesture: Gtk.GestureDrag, offset_x: float, offset_y: float) -> None:
        if self._view.presenting:
            return
        if self._view.handle_editor is not None:
            _found, start_x, start_y = gesture.get_start_point()
            self._view.handle_editor.drag(start_x + offset_x, start_y + offset_y)
            return
        if self._spent_press:
            return
        if self._shape_start is not None:
            self._draw_shape(gesture, offset_x, offset_y)
            return
        if self._press is None:
            return
        if not self._dragging and math.hypot(offset_x, offset_y) < DRAG_THRESHOLD:
            return
        self._dragging = True
        _found, start_x, start_y = gesture.get_start_point()
        focus = self.page_point(start_x + offset_x, start_y + offset_y, clamp=True)
        if focus is not None:
            self._view.set_selection(TextSelection(self._press, focus, self._press_style))

    def _draw_shape(self, gesture: Gtk.GestureDrag, offset_x: float, offset_y: float) -> None:
        """Show the shape the drag has drawn from where it started to where it is now, inside the page it started on."""
        start = self._shape_start
        hadjustment, vadjustment = self._view.get_hadjustment(), self._view.get_vadjustment()
        if start is None or self._shape_maker is None or self._view.renderer is None or hadjustment is None:
            return
        assert vadjustment is not None
        box = self._view.page_placement.box(start.page)
        if box is None:
            return
        _found, start_x, start_y = gesture.get_start_point()
        page = self._view.renderer.layout[start.page]
        width, height = page.size
        end_x = (start_x + offset_x + hadjustment.get_value() - box.x) / self._view.zoom
        end_y = (start_y + offset_y + vadjustment.get_value() - box.y) / self._view.zoom
        end = (min(max(end_x, 0.0), width), min(max(end_y, 0.0), height))
        if end != self._shape_trail[-1]:
            self._shape_trail.append(end)
        self._view.set_preview(self._shape_maker(page, list(self._shape_trail)))

    def _on_drag_end(self, gesture: Gtk.GestureDrag, offset_x: float, offset_y: float) -> None:
        """The end of a selection or a shape; a click without moving follows a link, or clears the selection."""
        if self._view.presenting:
            self._click_slide(gesture, offset_x, offset_y)
            return
        if self._end_editing_drag(gesture, offset_x, offset_y):
            return
        if self._shape_start is not None:
            self._draw_shape(gesture, offset_x, offset_y)
            shape, self._shape_start = self._view.preview, None
            self._view.set_preview(None)
            if shape is not None:
                self._view.emit("shape-drawn", shape)
            return
        if self._click is not None:
            click, self._click = self._click, None
            _found, x, y = gesture.get_start_point()
            if self._view.renderer is not None and math.hypot(offset_x, offset_y) < DRAG_THRESHOLD:
                page = self._view.renderer.layout[click.page]
                source_x, source_y = page.to_source(click.x, click.y)
                self._view.emit("page-clicked", PageClick(page.source, (source_x, source_y), (x, y)))
            return
        if self._dragging or self._press_style is not Poppler.SelectionStyle.GLYPH:
            if self._view.selection is not None:
                self._view.emit("text-selected")
            return
        _found, x, y = gesture.get_start_point()
        link = self.link_at(x, y)
        self._view.set_selection(None)
        if link is not None:
            self.follow_link(link)

    def _end_editing_drag(self, gesture: Gtk.GestureDrag, offset_x: float, offset_y: float) -> bool:
        """The end of a drag of handles, or of a press that had done all it does (_spent_press); return whether so."""
        if self._spent_press:
            self._spent_press = False
            return True
        if self._view.handle_editor is not None:
            self._on_drag_update(gesture, offset_x, offset_y)
            if self._view.handle_editor is not None:
                self._view.handle_editor.release()
            return True
        return False

    def follow_link(self, link: Link) -> None:
        """Go to an internal destination, or open a web address in the browser."""
        target = link.target
        if isinstance(target, InternalTarget):
            place = (
                self._view.renderer.layout.place(target.page, target.top) if self._view.renderer is not None else None
            )
            if place is not None:
                self._view.go_to(*place)
        elif isinstance(target, ExternalTarget):
            root = self._view.get_root()
            Gtk.UriLauncher(uri=target.uri).launch(root if isinstance(root, Gtk.Window) else None, None, None)

    def _on_motion(self, _controller: Gtk.EventControllerMotion, x: float, y: float) -> None:
        self.position = (x, y)
        if self._view.presenting:
            return  # The slides show or hide the pointer themselves (slideshow.py).
        self.show_cursor(x, y)
        if self._view.area_drawer.takes_the_pointer:
            return
        # While the button is held (a drag), no conversation opens.
        self._view.conversation_hover.point_at(None if self._drag.is_active() else self.comment_at(x, y))
        if self._view.image_placer is not None:
            self._view.image_placer.hover(x, y)
        if self._view.vertex_drawer is not None:
            self._view.vertex_drawer.hover(x, y)

    def _on_enter(self, controller: Gtk.EventControllerMotion, x: float, y: float) -> None:
        """Back over the view, even without moving (after a file chooser), as if it had moved there."""
        self._on_motion(controller, x, y)

    def _on_leave(self, _controller: Gtk.EventControllerMotion) -> None:
        self.position = None
        self._view.conversation_hover.close()
        if self._view.image_placer is not None:
            self._view.image_placer.leave()

    def _on_key_pressed(
        self, _controller: Gtk.EventControllerKey, keyval: int, _keycode: int, state: Gdk.ModifierType
    ) -> bool:
        """Ctrl+C copies; the arrows scroll, and one page or pair at a time, left and right change it.

        Before, the keys go to an annotation being moved or resized, or to a polyline or polygon being drawn.
        """
        self._view.conversation_hover.close()
        # Keys a form field leaves (the arrows at the ends of its text…) are not for the view.
        hadjustment, vadjustment = self._view.get_hadjustment(), self._view.get_vadjustment()
        if self._view.renderer is None or vadjustment is None or hadjustment is None or self._view.get_focus_child():
            return False
        editors = (self._view.handle_editor, self._view.vertex_drawer)
        if any(editor is not None and editor.key_pressed(keyval) for editor in editors):
            return True
        control = bool(state & Gdk.ModifierType.CONTROL_MASK)
        if control:
            return keyval in {Gdk.KEY_c, Gdk.KEY_C} and self._view.copy_selection()
        vertical = {Gdk.KEY_Up: -SCROLL_STEP, Gdk.KEY_Down: SCROLL_STEP}.get(keyval)
        if vertical is not None:
            vadjustment.set_value(vadjustment.get_value() + vertical)
            return True
        horizontal = {Gdk.KEY_Left: -1, Gdk.KEY_Right: 1}.get(keyval)
        if horizontal is None:
            return False
        if not self._view.continuous and self._view.page_placement.content_width <= self._view.get_width():
            (self._view.next_page if horizontal > 0 else self._view.previous_page)()
        else:
            hadjustment.set_value(hadjustment.get_value() + horizontal * SCROLL_STEP)
        return True

    def _on_scroll(self, controller: Gtk.EventControllerScroll, _dx: float, dy: float) -> bool:
        """Ctrl + wheel zooms around the pointer; one page or pair at a time, the wheel changes it at its edges."""
        vadjustment = self._view.get_vadjustment()
        if dy == 0 or vadjustment is None:
            return False
        if self._view.presenting:
            self._turn_slide(_wheel_steps(controller, vadjustment, dy))
            return True
        if controller.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
            self._view.zoom_around(clamp_zoom(self._view.zoom * WHEEL_ZOOM_FACTOR ** (-dy)), self.position)
            return True
        if self._view.continuous:
            return False
        return self._change_at_edge(vadjustment, _wheel_steps(controller, vadjustment, dy))

    def _change_at_edge(self, adjustment: Gtk.Adjustment, steps: float) -> bool:
        """The wheel at the end or the top of a page or pair shown alone: the next one, or the previous from its end.

        It changes once the wheel has turned a whole step there (a touchpad sends many small ones); scrolling inside the
        page starts counting again.
        """
        at_top = adjustment.get_value() <= adjustment.get_lower() + 0.5
        at_bottom = adjustment.get_value() >= adjustment.get_upper() - adjustment.get_page_size() - 0.5
        if not ((steps > 0 and at_bottom) or (steps < 0 and at_top)):
            self.wheel = 0.0
            return False
        turned = self._whole_step(steps)
        if turned > 0:
            self._view.next_page()
        elif turned < 0:
            self._view.back_to_the_end_of_previous()
        return True

    def show_slide_pointer(self, shown: bool) -> None:
        """On the slides, show the pointer (a hand over a link) or hide it."""
        if not shown:
            self._view.set_cursor_from_name("none")
        elif self.position is not None and self.link_at(*self.position) is not None:
            self._view.set_cursor_from_name("pointer")
        else:
            self._view.set_cursor_from_name("default")

    def _click_slide(self, gesture: Gtk.GestureDrag, offset_x: float, offset_y: float) -> None:
        """A click on the slides follows a link, or else goes to the next slide."""
        if math.hypot(offset_x, offset_y) >= DRAG_THRESHOLD:
            return
        _found, x, y = gesture.get_start_point()
        link = self.link_at(x, y)
        if link is not None:
            self.follow_link(link)
        else:
            self._view.next_page()

    def _turn_slide(self, steps: float) -> None:
        """The wheel changes slide, a whole step of it at a time (a touchpad sends many small ones)."""
        turned = self._whole_step(steps)
        if turned:
            (self._view.next_page if turned > 0 else self._view.previous_page)()

    def _whole_step(self, steps: float) -> int:
        """Add the steps of the wheel turned to the rest: 1 or -1 once a whole one is turned (none is left), else 0."""
        self.wheel += steps
        if abs(self.wheel) < 1:
            return 0
        turned = 1 if self.wheel > 0 else -1
        self.wheel = 0.0
        return turned


def _wheel_steps(controller: Gtk.EventControllerScroll, adjustment: Gtk.Adjustment, dy: float) -> float:
    """How far the wheel turned, in its steps.

    A touchpad may tell it in pixels: GTK's scrolled windows scroll the page size to the power of 2/3 for a step of the
    wheel, and so many pixels count as a step here.
    """
    if controller.get_unit() == Gdk.ScrollUnit.SURFACE:
        return dy / max(adjustment.get_page_size(), 1.0) ** (2 / 3)
    return dy


def _distance(box: PageBox, x: float, y: float) -> float:
    """Distance from a point of the content to a page box (0 inside it)."""
    dx = max(box.x - x, 0.0, x - box.x - box.width)
    dy = max(box.y - y, 0.0, y - box.bottom)
    return math.hypot(dx, dy)
