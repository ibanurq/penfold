"""The PDF viewer: pages one at a time or one under the other (Continuous), alone or in pairs (Two pages), with zoom.

It is a scrollable widget: the scrolled window around it moves the view, and the view draws only the pages that can be
seen, with the tiles the renderer has ready. Measures are in logical pixels unless they say "points" (PDF units) or
"device pixels".
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import ClassVar

from gi.repository import Gdk, GLib, GObject, Gtk

from penfold.document.annotations import ICONS, Annotation, Style
from penfold.document.callouts import callout_bounds
from penfold.document.conversations import thread
from penfold.document.document import OpenDocument
from penfold.document.geometry import Rectangle, Size, merge_lines
from penfold.rendering.kept_look import KeptLooks
from penfold.rendering.layout import ShownPage
from penfold.rendering.page_content import PageContent
from penfold.rendering.renderer import Renderer
from penfold.rendering.text_box import Color
from penfold.ui.annotation_layer import AnnotationLayer
from penfold.ui.area_drawing import AreaDrawer
from penfold.ui.conversation_popover import Conversation, ConversationHover
from penfold.ui.dark_pages import filtered
from penfold.ui.form_layer import FormLayer, ShownBox
from penfold.ui.handle_editor import HandleEditor
from penfold.ui.image_placing import ImagePlacer
from penfold.ui.page_placement import (
    MAX_ZOOM,
    MIN_ZOOM,
    TOP_MARGIN,
    Fit,
    PageBox,
    PagePlacement,
    clamp_zoom,
)
from penfold.ui.text_box_editor import TextBoxEditor
from penfold.ui.text_selection import TextSelection, source_selection
from penfold.ui.vertex_drawing import VertexDrawer, VertexShapeMaker
from penfold.ui.view_drawing import ViewDrawing
from penfold.ui.view_pointer import SCROLL_STEP, ViewPointer

# Zoom step: 20 points at a time.
ZOOM_STEP = 0.2
# How long a remembered manual zoom is kept while the window settles after opening (the panel appears, the window
# grows), instead of fitting the zoom to each new width.
START_HOLD_MILLISECONDS = 1500


@dataclass(frozen=True)
class ReadingPosition:
    """Where a document was being read.

    The page on the top third of the viewer, how far down it is (0 at its top, 1 at its bottom), and the zoom.
    """

    page: int
    depth: float
    fit: Fit
    zoom: float


@dataclass(frozen=True)
class Destination:
    """Where to open a document as it asks to be opened ("Respect Initial View").

    The page, by its position, with the height top (in points from the top of the page as shown) on the top third of
    the viewer, as go_to does, and the zoom: a fit, or a manual zoom; without a fit, the view's own.
    """

    page: int
    top: float | None = None
    fit: Fit | None = None
    zoom: float = 1.0


# Where a document starts: where it was left, or where it asks to be opened.
Start = ReadingPosition | Destination
# The three ticks of the layout: continuous, two pages and the first page alone.
LayoutTicks = tuple[bool, bool, bool]


@dataclass(frozen=True)
class Presented:
    """How the view was before presenting the slides, to come back to it."""

    continuous: bool
    fit: Fit
    zoom: float
    fields_active: bool


class DocumentView(Gtk.Widget, Gtk.Scrollable):
    """Shows the pages of the open PDF and keeps track of the current page and the zoom."""

    __gtype_name__ = "PenfoldDocumentView"
    __gsignals__: ClassVar = {
        "current-page-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "zoom-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "viewport-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        # A drag, or a double or triple click, has just selected text.
        "text-selected": (GObject.SignalFlags.RUN_FIRST, None, ()),
        # A drag with a tool that draws shapes has just drawn one: the annotation made.
        "shape-drawn": (GObject.SignalFlags.RUN_FIRST, None, (GObject.TYPE_PYOBJECT,)),
        # A click on a page with a tool that places things (comments): a PageClick.
        "page-clicked": (GObject.SignalFlags.RUN_FIRST, None, (GObject.TYPE_PYOBJECT,)),
        # A right click (or a long press) on an annotation, for its menu: an AnnotationClick.
        "annotation-menu-requested": (GObject.SignalFlags.RUN_FIRST, None, (GObject.TYPE_PYOBJECT,)),
        # A double click on a comment's icon, to open its conversation: the comment.
        "conversation-requested": (GObject.SignalFlags.RUN_FIRST, None, (GObject.TYPE_PYOBJECT,)),
        # A double click on a file attachment's icon or on multimedia, to open its file: the annotation.
        "file-requested": (GObject.SignalFlags.RUN_FIRST, None, (GObject.TYPE_PYOBJECT,)),
        # A drag with the area tool, or with Alt, has just drawn a rectangle over a page: a SelectedArea.
        "area-selected": (GObject.SignalFlags.RUN_FIRST, None, (GObject.TYPE_PYOBJECT,)),
    }

    hscroll_policy = GObject.Property(type=Gtk.ScrollablePolicy, default=Gtk.ScrollablePolicy.MINIMUM)
    vscroll_policy = GObject.Property(type=Gtk.ScrollablePolicy, default=Gtk.ScrollablePolicy.MINIMUM)
    # While the slides are presented, how the view was before.
    _presented: Presented | None = None

    def __init__(self) -> None:
        """Create an empty view; set_document shows a PDF."""
        super().__init__()
        self._hadjustment: Gtk.Adjustment | None = None
        self._vadjustment: Gtk.Adjustment | None = None
        self.document: OpenDocument | None = None
        self.renderer: Renderer | None = None
        # The annotations Penfold paints over the pages (the thumbnails share the drawings of those moved as they are).
        self.annotation_layer = AnnotationLayer()
        self._rendered_handler = 0
        self.zoom = 1.0
        self.fit = Fit.WIDTH
        # The layout: Continuous (pages one under the other, or one page or pair at a time), Two pages (side by side),
        # and with two pages, First page alone (the rest paired as on paper: 2-3, 4-5…).
        self.continuous, self.two_pages, self.first_alone = True, False, False
        self.current_page = 0
        self.page_placement = PagePlacement(self)
        self._allocated_width = 0
        self._start_pending = False
        self._start_position: Start | None = None
        self._fit_deferred = False
        self.content: PageContent | None = None
        self.selection: TextSelection | None = None
        # While a tool marks text (highlight…), text is selected even if the PDF does not let it be copied.
        self.marking = False
        # While a tool places things, a click on a page is told (page-clicked) instead of selecting text.
        self.placing = False
        # An annotation being made (a shape being dragged, a comment being written), shown over its page.
        self.preview: Annotation | None = None
        # The annotation whose menu is open, outlined so that it is clear which one it is.
        self.marked: Annotation | None = None
        # The annotation whose text is being edited on the page, not painted under its editor.
        self._hidden: Annotation | None = None
        # A text box being written on a page.
        self.text_editor: TextBoxEditor | None = None
        # An annotation being moved or resized with handles.
        self.handle_editor: HandleEditor | None = None
        # An image being put on a page, or a polyline or polygon being drawn click by click.
        self.image_placer: ImagePlacer | None = None
        self.vertex_drawer: VertexDrawer | None = None
        self._form_layer = FormLayer(self)
        # Set when the pages moved (scroll, zoom, layout) but the view kept its size: the next allocation only places
        # the form fields again (GTK places child widgets only while allocating).
        self._fields_moved = False
        self._allocated_height = 0
        self.view_drawing = ViewDrawing(self)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.set_focusable(True)
        # The conversation of a comment, while the pointer rests on its icon.
        self.conversation_hover = ConversationHover(self, self._conversation_of)
        self.view_pointer = ViewPointer(self)
        # The area of a page being selected.
        self.area_drawer = AreaDrawer(self)

    # Scrollable interface: the scrolled window gives the view its adjustments.

    @GObject.Property(type=Gtk.Adjustment)
    def hadjustment(self) -> Gtk.Adjustment | None:
        """Horizontal position of the visible part."""
        return self._hadjustment

    @hadjustment.setter  # type: ignore[no-redef]
    def hadjustment(self, adjustment: Gtk.Adjustment | None) -> None:
        self._hadjustment = adjustment
        if adjustment is not None:
            adjustment.connect("value-changed", self._on_scrolled)
        self._configure_adjustments()

    @GObject.Property(type=Gtk.Adjustment)
    def vadjustment(self) -> Gtk.Adjustment | None:
        """Vertical position of the visible part."""
        return self._vadjustment

    @vadjustment.setter  # type: ignore[no-redef]
    def vadjustment(self, adjustment: Gtk.Adjustment | None) -> None:
        self._vadjustment = adjustment
        if adjustment is not None:
            adjustment.connect("value-changed", self._on_scrolled)
        self._configure_adjustments()

    def do_get_border(self) -> tuple[bool, Gtk.Border]:
        """The view has no border of its own."""
        return False, Gtk.Border()

    # Document.

    def set_document(
        self,
        document: OpenDocument,
        renderer: Renderer,
        position: Start | None = None,
        layout: LayoutTicks | None = None,
    ) -> None:
        """Show a PDF where it was left or where it asks to be opened, if a position is given; with a layout, laid so.

        Otherwise it starts on its first page, fitted to the width (one page or pair at a time: the whole page).
        """
        if self.renderer is not None:
            self.renderer.disconnect(self._rendered_handler)
        self.document = document
        self.renderer = renderer
        if self.vertex_drawer is not None:
            self.vertex_drawer.cancel()  # It was on the pages of the PDF shown before.
        self.area_drawer.clear()
        self._rendered_handler = renderer.connect("tile-rendered", lambda _renderer, _page: self.queue_draw())
        self.content = PageContent(renderer.poppler)
        self.annotation_layer.kept_looks = KeptLooks(lambda: renderer.sources)
        self._form_layer.set_document(document, renderer.layout)
        self.annotations_changed()
        self.selection = None
        if layout is not None:
            self.continuous, self.two_pages, self.first_alone = layout
        start = position if position is not None and 0 <= position.page < self.page_count else None
        self._start_position = start
        self.current_page = 0 if start is None else start.page
        self.fit = self._default_fit if start is None or start.fit is None else start.fit
        if start is not None:
            if start.fit is Fit.MANUAL:
                self.zoom = clamp_zoom(start.zoom)
            GLib.timeout_add(START_HOLD_MILLISECONDS, self._release_start, start)
        self._start_pending = True
        self._allocated_width = 0
        # Placed now, not when the view is allocated again: GTK may ask what is under the pointer before that.
        self.page_placement.layout()
        self.queue_allocate()
        self.emit("current-page-changed")

    def reading_position(self) -> ReadingPosition | None:
        """Where the document is being read, to come back to it when it is opened again; None without one."""
        anchor = self._anchor()
        return None if anchor is None else ReadingPosition(anchor[0], anchor[1], self.fit, self.zoom)

    @property
    def _default_fit(self) -> Fit:
        return Fit.WIDTH if self.continuous else Fit.PAGE

    def _release_start(self, start: Start) -> bool:
        """From now on, a new width fits the zoom again, even a remembered manual one."""
        if self._start_position is start:
            self._start_position = None
        return GLib.SOURCE_REMOVE

    def pages_changed(self) -> None:
        """Show the pages again after an edit (the renderer already has them), staying where the reader was.

        The zoom is fitted again unless it is manual, since the current page may now be turned.
        """
        self.selection = None
        if self.renderer is not None:
            self._form_layer.pages_changed(self.renderer.layout)
        self.current_page = min(self.current_page, self.page_count - 1)
        if self.fit is not Fit.MANUAL:
            self.zoom = self.page_placement.fitting_zoom(self.fit)
            self.emit("zoom-changed")
        self._relayout(keep_position=True)
        self._update_current_page()
        self.emit("current-page-changed")

    def annotations_changed(self) -> None:
        """Paint the annotations Penfold manages again, after one was made or the change undone."""
        self.conversation_hover.close()
        self.annotation_layer.update([] if self.document is None else self.document.shown_annotations, self._hidden)
        editor = self.handle_editor
        annotations = [] if self.document is None else self.document.annotations
        if editor is not None and not any(item is editor.original for item in annotations):
            editor.finish(apply=False)  # Undone or deleted meanwhile.
        self.queue_draw()

    def form_changed(self) -> None:
        """Show the values of the form fields after an edit, an undo or a redo."""
        self._form_layer.form_changed()

    def permissions_changed(self) -> None:
        """Follow what the document allows now: the fields to fill in, and selecting text."""
        if self.renderer is not None:
            self._form_layer.permissions_changed(self.renderer.layout)
        if not self.can_copy:
            self.selection = None
        self._move_fields()
        self.queue_draw()

    @property
    def page_count(self) -> int:
        """Number of pages of the shown PDF (0 without one)."""
        return len(self.renderer.page_sizes) if self.renderer else 0

    # Zoom.

    def zoom_in(self) -> None:
        """Enlarge by one step."""
        self._set_zoom(clamp_zoom(self.zoom + ZOOM_STEP), Fit.MANUAL)

    def zoom_out(self) -> None:
        """Reduce by one step."""
        self._set_zoom(clamp_zoom(self.zoom - ZOOM_STEP), Fit.MANUAL)

    def fit_width(self) -> None:
        """Fit the current page (or its pair) to the width of the viewer."""
        self._set_zoom(self.page_placement.fitting_zoom(Fit.WIDTH), Fit.WIDTH)

    def fit_page(self) -> None:
        """Fit the whole current page (or its pair) in the viewer."""
        self._set_zoom(self.page_placement.fitting_zoom(Fit.PAGE), Fit.PAGE)

    @property
    def can_zoom_in(self) -> bool:
        """Whether the zoom is below the maximum."""
        return self.renderer is not None and self.zoom < MAX_ZOOM - 1e-6

    @property
    def can_zoom_out(self) -> bool:
        """Whether the zoom is above the minimum."""
        return self.renderer is not None and self.zoom > MIN_ZOOM + 1e-6

    def zoom_around(self, zoom: float, point: tuple[float, float] | None) -> None:
        """Set a manual zoom keeping the point of the document under the pointer where it is."""
        anchor = self.view_pointer.page_point(*point) if point is not None else None
        if self.renderer is None or anchor is None or self._hadjustment is None or self._vadjustment is None:
            self._set_zoom(zoom, Fit.MANUAL)
            return
        assert point is not None
        self.fit = Fit.MANUAL
        if not math.isclose(zoom, self.zoom):
            self.zoom = zoom
            self.page_placement.layout()
            self._configure_adjustments(centre=False)
            box = self.page_placement.box(anchor.page)
            if box is not None:
                self._hadjustment.set_value(box.x + anchor.x * zoom - point[0])
                self._vadjustment.set_value(box.y + anchor.y * zoom - point[1])
            self.queue_draw()
        self.emit("zoom-changed")

    def _set_zoom(self, zoom: float, fit: Fit) -> None:
        if self.renderer is None:
            return
        self.fit = fit
        if math.isclose(zoom, self.zoom):
            self.emit("zoom-changed")
            return
        self.zoom = zoom
        self._relayout(keep_position=True)
        self.emit("zoom-changed")

    # Moving around.

    def set_layout(self, continuous: bool, two_pages: bool, first_alone: bool) -> None:
        """Change the layout; the width (one page or pair at a time: the whole page) is fitted again."""
        if (continuous, two_pages, first_alone) == (self.continuous, self.two_pages, self.first_alone):
            return
        self.continuous, self.two_pages, self.first_alone = continuous, two_pages, first_alone
        if self.renderer is None:
            return
        self.fit = self._default_fit
        self._show_again_at(self.current_page)

    def _show_again_at(self, page: int) -> None:
        """Lay the pages out again, after the layout changed, on a page.

        The page is kept before: laying them out may scroll, which would choose another current page.
        """
        self.current_page = page
        if self.fit is not Fit.MANUAL:
            self.zoom = self.page_placement.fitting_zoom(self.fit)
        self._relayout(keep_position=False)
        self.go_to(page)
        self.emit("zoom-changed")

    @property
    def presenting(self) -> bool:
        """Whether the pages are shown as slides."""
        return self._presented is not None

    def set_presenting(self, presenting: bool) -> None:
        """Show the pages as slides, or as they were before, on the last page shown.

        The slides are one page or pair at a time, as the layout says, whole, without edges, on black (style.css), and
        nothing on them can be selected, filled in or edited: a click goes to the next one, or follows a link.
        """
        if presenting == self.presenting:
            return
        page = self.current_page
        self.conversation_hover.close()
        if presenting:
            self._presented = Presented(self.continuous, self.fit, self.zoom, self._form_layer.active)
            self.continuous, self.fit, self.view_pointer.wheel = False, Fit.PAGE, 0.0
            self.set_selection(None)
            self._form_layer.set_active(False)
            self.add_css_class("presenting")
        else:
            before, self._presented = self._presented, None
            assert before is not None
            self.continuous, self.fit, self.zoom = before.continuous, before.fit, before.zoom
            self._form_layer.set_active(before.fields_active)
            self.remove_css_class("presenting")
            self.set_cursor_from_name(None)
        if self.renderer is not None:
            self._show_again_at(page)

    def go_to(self, page: int, y_points: float | None = None) -> None:
        """Show a page, with the height y_points (from its top) on the top third of the viewer.

        Without a height it goes to the start of the page, and it never scrolls above the start of the page. One page or
        pair at a time, the new one is seen from there too, not from where the old one was; without a height, from its
        very top.
        """
        if self.renderer is None or self._vadjustment is None or not 0 <= page < self.page_count:
            return
        spread_index = self.page_placement.spread_index
        replaced = not self.continuous and spread_index(page) != spread_index(self.current_page)
        if replaced:
            self.current_page = page
            self._relayout(keep_position=False)
            if self.fit is not Fit.MANUAL:
                self._set_zoom(self.page_placement.fitting_zoom(self.fit), self.fit)
        box = self.page_placement.box(page)
        if box is None:
            return
        if self.continuous or y_points is not None:
            self._vadjustment.set_value(self._scroll_to_point(box, y_points))
        else:
            self._vadjustment.set_value(self._vadjustment.get_lower())
        if replaced:
            self.emit("current-page-changed")
        else:
            self._update_current_page(force=page)

    def _scroll_to_point(self, box: PageBox, y_points: float | None) -> float:
        """Where to scroll to show the height y_points of a page on the top third; never above the start of the page."""
        target = box.y - TOP_MARGIN
        if y_points is not None:
            target = max(target, box.y + y_points * self.zoom - self.get_height() / 3)
        return target

    def next_page(self) -> None:
        """Go to the next page (Two pages: the next pair)."""
        self._go_to_spread(self.page_placement.spread_index(self.current_page) + 1)

    def previous_page(self) -> None:
        """Go to the previous page (Two pages: the previous pair)."""
        self._go_to_spread(self.page_placement.spread_index(self.current_page) - 1)

    def _go_to_spread(self, index: int) -> None:
        """Go to the first page of a spread; before the first one or after the last one, to the nearest one."""
        if self.page_count:
            last = self.page_placement.spread_index(self.page_count - 1)
            self.go_to(next(page for page in self.page_placement.spread(max(0, min(index, last))) if page is not None))

    def page_down(self) -> None:
        """Page Down: the next page; one page or pair at a time with zoom, first down inside it, then the next one."""
        if not self._scroll_inside_pair(1):
            self.next_page()

    def page_up(self) -> None:
        """Page Up: the previous page; one page or pair at a time with zoom, first up inside it, then the one before."""
        if self.continuous:
            self.previous_page()
        elif not self._scroll_inside_pair(-1):
            self.back_to_the_end_of_previous()

    def back_to_the_end_of_previous(self) -> None:
        """From the top of a page or pair shown alone, the previous one seen from its end, to read on upwards."""
        shown = self.page_placement.spread_index(self.current_page)
        self.previous_page()
        adjustment = self._vadjustment
        if adjustment is not None and self.page_placement.spread_index(self.current_page) != shown:
            adjustment.set_value(adjustment.get_upper() - adjustment.get_page_size())

    def _scroll_inside_pair(self, direction: int) -> bool:
        """Scroll a screen inside a zoomed page or pair shown alone; False at its edge (or if it fits), to change it."""
        adjustment = self._vadjustment
        if self.continuous or adjustment is None:
            return False
        lowest = adjustment.get_lower()
        highest = adjustment.get_upper() - adjustment.get_page_size()
        value = adjustment.get_value()
        if (direction > 0 and value >= highest - 0.5) or (direction < 0 and value <= lowest + 0.5):
            return False
        adjustment.set_value(value + direction * adjustment.get_page_increment())
        return True

    def first_page(self) -> None:
        """Go to the first page."""
        self.go_to(0)

    def last_page(self) -> None:
        """Go to the last page."""
        self.go_to(self.page_count - 1)

    # Layout.

    def _relayout(self, keep_position: bool, centre: bool = True) -> None:
        """Lay the pages out again, keeping the point on the top third of the viewer where it was.

        With centre, pages wider than the viewer are centred (_configure_adjustments).
        """
        anchor = self._anchor() if keep_position else None
        self.page_placement.layout()
        self._configure_adjustments(centre=centre)
        if anchor is not None and self._vadjustment is not None:
            page, fraction = anchor
            box = self.page_placement.box(page)
            if box is not None:
                self._vadjustment.set_value(box.y + fraction * box.height - self.get_height() / 3)
        self._move_fields()
        self.queue_draw()
        self.emit("viewport-changed")

    def _move_fields(self) -> None:
        """Have the form fields placed again over the pages, which moved."""
        self._fields_moved = True
        self.queue_allocate()

    def _anchor(self) -> tuple[int, float] | None:
        """The page on the top third of the viewer and how far down it is (0 at its top, 1 at its bottom)."""
        box = self.page_placement.box(self.current_page)
        if box is None or self._vadjustment is None:
            return None
        line = self._vadjustment.get_value() + self.get_height() / 3
        return box.page, (line - box.y) / box.height

    def _configure_adjustments(self, centre: bool = True) -> None:
        """Tell the scrollbars the size of the content; with centre, pages wider than the viewer are centred."""
        width, height = self.get_width(), self.get_height()
        for adjustment, size, content in (
            (self._hadjustment, width, self.page_placement.content_width),
            (self._vadjustment, height, self.page_placement.content_height),
        ):
            if adjustment is None:
                continue
            upper = max(content, size)
            value = min(adjustment.get_value(), upper - size)
            adjustment.configure(value, 0, upper, SCROLL_STEP, size * 0.9, size)
        if centre and self._hadjustment is not None and self.page_placement.content_width > width:
            self._hadjustment.set_value(max(0, (self.page_placement.content_width - width) / 2))

    def defer_fit(self, deferred: bool) -> None:
        """While the panel border is dragged, keep the zoom; when it is released, fit it once to the new width."""
        self._fit_deferred = deferred
        if not deferred:
            self._allocated_width = -1
            self.queue_allocate()

    def do_size_allocate(self, width: int, height: int, _baseline: int) -> None:
        """Fit the zoom again when the width of the viewer changes, then place the pages, the form fields and menus.

        The slides fill the screen, so for them the height of the viewer counts too: when they start, the header slides
        away apart from the panel, and may end after it.
        """
        fields_moved, self._fields_moved = self._fields_moved, False
        if fields_moved and (width, height) == (self._allocated_width, self._allocated_height):
            self._allocate_fields()
            self._present_popovers()
            return
        height_changed = height != self._allocated_height
        self._allocated_height = height
        width_changed = width != self._allocated_width
        if not self._fit_deferred:
            self._allocated_width = width
        refit = width_changed or (height_changed and self.presenting)
        if self.renderer is not None and refit and not self._fit_deferred:
            # A remembered manual zoom is kept while the window settles after opening.
            if self.fit is Fit.MANUAL and self._start_position is None:
                self.fit = self._default_fit
            if self.fit is not Fit.MANUAL:
                self.zoom = self.page_placement.fitting_zoom(self.fit)
            self.emit("zoom-changed")
        # Placed again as wide (as when a menu opens on the view), it stays where the reader scrolled it to.
        self._relayout(keep_position=not self._start_pending, centre=width_changed)
        if self._start_pending and self.renderer is not None and width > 0:
            self._start_pending = False
            self._show_start()
        self._allocate_fields()
        self._present_popovers()

    def _present_popovers(self) -> None:
        """Place and size again the menus and popovers open on the view, as GTK asks of the widgets that have them.

        Otherwise one does not follow its content: a menu would stay as big as it opened when its submenu is shown.
        """
        child = self.get_first_child()
        while child is not None:
            if isinstance(child, Gtk.Popover) and child.get_visible():
                child.present()
            child = child.get_next_sibling()

    def _show_start(self) -> None:
        """Show the first page, the place where the document was left, or the one it asks to be opened at."""
        if self._vadjustment is None:
            return
        start = self._start_position
        box = None if start is None else self.page_placement.box(start.page)
        if start is None or box is None:
            self._vadjustment.set_value(0)
            return
        if isinstance(start, Destination):
            self._vadjustment.set_value(self._scroll_to_point(box, start.top))
        else:
            self._vadjustment.set_value(box.y + start.depth * box.height - self.get_height() / 3)
        self._update_current_page()
        self.emit("current-page-changed")

    def _allocate_fields(self) -> None:
        """Place the form fields of the visible pages over them."""
        if self._hadjustment is None or self._vadjustment is None:
            return
        offset_x, offset_y = self._hadjustment.get_value(), self._vadjustment.get_value()
        boxes = [ShownBox(box.page, box.x - offset_x, box.y - offset_y) for box in self.visible_boxes()]
        self._form_layer.allocate(boxes, self.zoom)
        editor = self.text_editor
        page_box = self.page_placement.box(editor.page) if editor is not None else None
        if editor is not None and page_box is not None:
            editor.allocate((page_box.x - offset_x, page_box.y - offset_y), self.zoom)

    def do_measure(self, _orientation: object, _for_size: int) -> tuple[int, int, int, int]:
        """The view takes whatever space it is given; scrolling shows the rest."""
        return 0, 0, -1, -1

    # Current page.

    def _on_scrolled(self, _adjustment: Gtk.Adjustment) -> None:
        self.conversation_hover.close()
        self._move_fields()
        self._update_current_page()
        self.queue_draw()
        self.emit("viewport-changed")

    def visible_areas(self) -> dict[int, tuple[float, float, float, float]]:
        """The part of each visible page that is shown, in points from the page's top left corner."""
        if self._hadjustment is None or self._vadjustment is None or self.zoom <= 0:
            return {}
        left, top = self._hadjustment.get_value(), self._vadjustment.get_value()
        right, bottom = left + self.get_width(), top + self.get_height()
        areas = {}
        for box in self.visible_boxes():
            areas[box.page] = (
                (max(left, box.x) - box.x) / self.zoom,
                (max(top, box.y) - box.y) / self.zoom,
                (min(right, box.x + box.width) - box.x) / self.zoom,
                (min(bottom, box.bottom) - box.y) / self.zoom,
            )
        return areas

    def reading_point(self) -> tuple[int, float]:
        """The page and the height, in points from its top, on the top third of the viewer: where the reader is."""
        box = self.page_placement.box(self.current_page)
        if box is None or self._vadjustment is None or self.zoom <= 0:
            return self.current_page, 0.0
        line = self._vadjustment.get_value() + self.get_height() / 3
        return box.page, max(0.0, (line - box.y) / self.zoom)

    def _update_current_page(self, force: int | None = None) -> None:
        """The current page is the one crossing the top third of the viewer (of a pair, the first one)."""
        if not self.continuous or self._vadjustment is None or not self.page_placement.boxes:
            page = self.current_page if force is None else force
        elif force is not None:
            page = force
        else:
            line = self._vadjustment.get_value() + self.get_height() / 3
            page, row_top = self.page_placement.boxes[0].page, self.page_placement.boxes[0].y
            for box in self.page_placement.boxes:
                if box.y > line:
                    break
                if box.y != row_top:
                    page, row_top = box.page, box.y
        if page != self.current_page:
            self.current_page = page
            self.emit("current-page-changed")

    # Drawing (ViewDrawing); where things are on the pages, and editing on them.

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        """Draw the visible pages (ViewDrawing), and over them the form fields and the box being written."""
        if self.renderer is None or self._hadjustment is None or self._vadjustment is None:
            return
        self.view_drawing.draw_pages(snapshot, (self._hadjustment.get_value(), self._vadjustment.get_value()))
        # The fields and the box being written look as the page under them (and as the box will once written).
        with filtered(snapshot, self.view_drawing.looks.page):
            self._form_layer.snapshot(snapshot)
            if self.text_editor is not None:
                self.text_editor.snapshot(snapshot)

    def visible_boxes(self) -> list[PageBox]:
        """The pages placed that can be seen, at least in part."""
        if self._vadjustment is None:
            return []
        top = self._vadjustment.get_value()
        bottom = top + self.get_height()
        return [box for box in self.page_placement.boxes if box.bottom >= top and box.y <= bottom]

    def annotation_bounds(self, page: ShownPage, annotation: Annotation) -> Rectangle | None:
        """Where an annotation is on a page as shown, in points (None if on another page): a callout's line too."""
        if annotation.page != page.source:
            return None
        if annotation.kind in ICONS:
            return self.upright_rectangle(page, annotation)
        return page.from_source(callout_bounds(annotation))

    def view_rectangle(self, annotation: Annotation) -> Gdk.Rectangle | None:
        """Where an annotation is in the view, in pixels (None if its page is not laid out)."""
        if self.renderer is None or self._hadjustment is None or self._vadjustment is None:
            return None
        position = self.renderer.layout.position(annotation.page)
        box = None if position is None else self.page_placement.box(position)
        bounds = None if box is None else self.annotation_bounds(self.renderer.layout[box.page], annotation)
        if box is None or bounds is None:
            return None
        left, top, right, bottom = bounds
        place = Gdk.Rectangle()
        place.x = round(box.x - self._hadjustment.get_value() + left * self.zoom)
        place.y = round(box.y - self._vadjustment.get_value() + top * self.zoom)
        place.width, place.height = max(1, round((right - left) * self.zoom)), max(1, round((bottom - top) * self.zoom))
        return place

    def shown_page(self, source: int) -> ShownPage | None:
        """A page as shown, by its source index (None if it is not in the document)."""
        position = None if self.renderer is None else self.renderer.layout.position(source)
        return None if self.renderer is None or position is None else self.renderer.layout[position]

    def point_on_page(self, page: ShownPage, x: float, y: float) -> tuple[float, float] | None:
        """A point of the view on a page as shown, in points, even outside the page (None if it is not laid out)."""
        box = self._page_box(page)
        if box is None or self._hadjustment is None or self._vadjustment is None:
            return None
        return (
            (x + self._hadjustment.get_value() - box.x) / self.zoom,
            (y + self._vadjustment.get_value() - box.y) / self.zoom,
        )

    def point_in_view(self, page: ShownPage, point: tuple[float, float]) -> tuple[float, float]:
        """Where a point of a page as shown, in points, is in the view, in pixels."""
        box = self._page_box(page)
        if box is None or self._hadjustment is None or self._vadjustment is None:
            return (math.inf, math.inf)
        x, y = point
        return (
            box.x - self._hadjustment.get_value() + x * self.zoom,
            box.y - self._vadjustment.get_value() + y * self.zoom,
        )

    def _page_box(self, page: ShownPage) -> PageBox | None:
        position = None if self.renderer is None else self.renderer.layout.position(page.source)
        return None if position is None else self.page_placement.box(position)

    def edit_handles(
        self,
        annotation: Annotation,
        on_done: Callable[[Annotation | None], None],
        *,
        resizable: bool,
        shown: Annotation | None = None,
    ) -> HandleEditor:
        """Start moving an annotation, and resizing it with handles if it is resizable; shown as it changes.

        on_done receives the annotation changed, or None if the change was cancelled or nothing changed. Until it
        changes, it shows as shown (by default, as it is).
        """
        if self.text_editor is not None:
            self.text_editor.finish(apply=True)
        if self.handle_editor is not None:
            self.handle_editor.finish(apply=True)
        if self.vertex_drawer is not None:
            self.vertex_drawer.finish()
        self.handle_editor = HandleEditor(self, annotation, on_done, resizable=resizable, shown=shown)
        self.set_hidden(annotation)
        self.set_preview(self.handle_editor.annotation)
        self.grab_focus()
        return self.handle_editor

    def place_image(
        self,
        size: Size,
        on_placed: Callable[[ShownPage, Rectangle], None],
        icon: Callable[[ShownPage, Rectangle], Annotation] | None = None,
    ) -> ImagePlacer:
        """Show where an image of a size (points as seen) goes, following the pointer, until a click puts it.

        on_placed receives the page and the rectangle, in points of the page as shown; stop_placing_image ends it. An
        icon (ui/image_placing.py) shows itself there instead of a frame.
        """
        self.finish_editing()
        self.stop_placing_image()
        self.image_placer = ImagePlacer(self, size, on_placed, icon)
        if self.view_pointer.position is not None:
            self.image_placer.hover(*self.view_pointer.position)
        self.grab_focus()
        return self.image_placer

    def draw_by_vertices(
        self,
        make: VertexShapeMaker,
        on_drawn: Callable[[ShownPage, list[tuple[float, float]]], None],
        *,
        closed: bool = False,
        clicks: int | None = None,
    ) -> None:
        """Draw polylines, or polygons if closed, click by click, shown as make makes them, until told to stop.

        With a number of clicks (a callout's three), each has that many vertices and its last click finishes it.
        on_drawn receives the page and the vertices of each one finished, in points of the page as shown.
        """
        self.stop_drawing_by_vertices()
        self.vertex_drawer = VertexDrawer(self, make, on_drawn, closed=closed, clicks=clicks)

    def stop_drawing_by_vertices(self) -> None:
        """Stop drawing polylines or polygons; one being drawn is forgotten."""
        if self.vertex_drawer is not None:
            self.vertex_drawer.cancel()
            self.vertex_drawer = None

    def stop_placing_image(self) -> None:
        """Stop showing where an image goes."""
        if self.image_placer is not None:
            self.image_placer.stop()
            self.image_placer = None
            self.queue_draw()

    def has_text_under(self, annotation: Annotation) -> bool:
        """Whether there is text under a mark on text, to cover more or less of it."""
        if self.content is None or self.renderer is None or self.renderer.layout.position(annotation.page) is None:
            return False
        return bool(self.content.text_in_areas(annotation.page, list(annotation.quads)))

    def finish_editing(self) -> None:
        """Accept what is being edited on a page, as Enter does: a text box being written, an annotation being moved.

        Before the document is saved, printed or changed otherwise, so that what shows is what the document has. A
        polyline or polygon being drawn is finished too.
        """
        if self.text_editor is not None:
            self.text_editor.finish(apply=True)
        if self.handle_editor is not None:
            self.handle_editor.finish(apply=True)
        if self.vertex_drawer is not None:
            self.vertex_drawer.finish()

    def stop_handle_editing(self, editor: HandleEditor) -> None:
        """Stop showing an annotation's handles, and show it as it is in the document."""
        if self.handle_editor is not editor:
            return
        self.handle_editor = None
        self.set_preview(None)
        self.set_hidden(None)
        if self.view_pointer.position is not None:
            self.view_pointer.show_cursor(*self.view_pointer.position)

    def set_hidden(self, annotation: Annotation | None) -> None:
        """Leave out of the painting an annotation being edited on the page (None: none), under its editor."""
        self._hidden = annotation
        self.annotations_changed()

    def set_marked(self, annotation: Annotation | None) -> None:
        """Outline an annotation (None: none), while its menu is open."""
        self.marked = annotation
        self.queue_draw()

    # Icons, form fields, text boxes and the text selected (the mouse and the keyboard: ViewPointer).

    def upright_rectangle(self, page: ShownPage, annotation: Annotation) -> Rectangle:
        """Where an icon (ICONS) is on a page as shown: upright, keeping the corner that is its top left unturned."""
        left, top, right, bottom = annotation.rectangle
        corner_x, corner_y, _x, _y = page.from_source((left, top, left, top))
        return corner_x, corner_y, corner_x + right - left, corner_y + bottom - top

    def upright_square(self, source: int, x: float, y: float, side: float) -> Rectangle | None:
        """The square, on the unturned page, of an upright icon (ICONS) shown centred on a point of it."""
        if self.renderer is None:
            return None
        position = self.renderer.layout.position(source)
        if position is None:
            return None
        page = self.renderer.layout[position]
        shown_x, shown_y, _x, _y = page.from_source((x, y, x, y))
        left, top = page.to_source(shown_x - side / 2, shown_y - side / 2)
        return left, top, left + side, top + side

    def _conversation_of(self, comment: Annotation) -> Conversation | None:
        """The messages of a comment's conversation, as read, and where its icon is (None if no longer shown)."""
        place = self.view_rectangle(comment)
        if self.document is None or place is None or not any(item is comment for item in self.document.annotations):
            return None
        return thread(self.document.annotations, comment), place

    def set_fields_active(self, active: bool) -> None:
        """Let the form fields answer the mouse (Select Text), or annotate over them (the other tools)."""
        self._form_layer.set_active(active)

    def choose_area_tool(self, chosen: bool) -> None:
        """Select an area with every drag, whatever the annotation tool, or only with Alt held."""
        self.area_drawer.chosen = chosen
        if chosen and self.image_placer is not None:
            self.image_placer.leave()
        if self.view_pointer.position is not None:
            self.view_pointer.show_cursor(*self.view_pointer.position)

    def write_text_box(  # noqa: PLR0913 (where, how wide, how it looks and what it says)
        self,
        page: int,
        corner: tuple[float, float],
        width: float,
        color: Color,
        *,
        style: Style | None = None,
        text: str = "",
    ) -> TextBoxEditor:
        """Start writing a text box on a page (by position), from a corner (points as shown); set its on_done.

        To edit one, it has its format and starts with its text.
        """
        if self.text_editor is not None:
            self.text_editor.finish(apply=True)
        editor = TextBoxEditor(self, page, corner, width, color, style=style, text=text)
        self.text_editor = editor

        def done(_text: str | None) -> None:
            if self.text_editor is editor:
                self.text_editor = None
            self.grab_focus()

        editor.on_done = done
        self.queue_allocate()
        editor.grab_focus()
        return editor

    def set_preview(self, annotation: Annotation | None) -> None:
        """Show an annotation being made over its page (None: none)."""
        self.preview = annotation
        self.queue_draw()

    @property
    def can_copy(self) -> bool:
        """Whether the text of the document may be copied (always, without one)."""
        return self.document is None or self.document.permissions.copy

    def clear_selection(self) -> None:
        """Select no text."""
        self.set_selection(None)

    def selected_areas(self) -> dict[int, list[Rectangle]]:
        """The lines of text selected, by the source index of their pages, on the pages unturned (to mark them)."""
        if self.selection is None or self.content is None or self.renderer is None:
            return {}
        layout = self.renderer.layout
        areas = {}
        for position, selection in self.selection.page_selections(layout.sizes).items():
            page = layout[position]
            characters = self.content.selected_characters(
                page.source, source_selection(page, selection), self.selection.style
            )
            if characters:
                areas[page.source] = merge_lines(characters)
        return areas

    def set_selection(self, selection: TextSelection | None) -> None:
        """Select text; a PDF that does not let its text be copied has none selected, unless to mark it."""
        if selection is not None and not (self.can_copy or self.marking):
            return
        self.selection = selection
        self.queue_draw()

    def selected_text(self) -> tuple[str, int] | None:
        """The text selected and the page where the selection starts; None if no text is selected."""
        if self.selection is None or self.content is None or self.renderer is None:
            return None
        text = self.selection.text(self.content, self.renderer.layout)
        return (text, min(self.selection.anchor, self.selection.focus).page) if text else None

    def copy_selection(self) -> bool:
        """Copy the selected text to the clipboard, if the PDF allows it; return whether there was any."""
        selected = self.selected_text() if self.can_copy else None
        if selected is None:
            return False
        self.get_clipboard().set(selected[0])
        return True
