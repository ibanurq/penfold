"""The main window: the welcome page, or a PDF with its header and zoom buttons."""

import logging
from collections.abc import Callable
from gettext import gettext as _
from pathlib import Path
from typing import NamedTuple

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

from penfold import config
from penfold.document.annotations import Annotation
from penfold.document.document import OpenDocument
from penfold.document.history import Change, Command
from penfold.document.initial_view import InitialView
from penfold.rendering.renderer import Renderer
from penfold.ui.annotating import Annotating
from penfold.ui.annotation_editing import AnnotationEditing
from penfold.ui.annotation_icons import only_downloaded, shown_file
from penfold.ui.annotation_toolbar import (
    HIDDEN_TOOLS_KEY,
    ZOOM_LIFT_GAP,
    AnnotationToolbar,
    Tool,
    bar_position,
    fits_beside_zoom_buttons,
    hidden_tools,
)
from penfold.ui.area_selecting import AreaSelecting
from penfold.ui.attachment_editing import AttachmentEditing
from penfold.ui.bookmark_editing import BookmarkEditing

# The template uses these widgets by name: importing them also registers their types with GTK.
from penfold.ui.dialogs.properties_dialog import PenfoldPropertiesDialog
from penfold.ui.dialogs.protection_dialog import PenfoldProtectionDialog
from penfold.ui.document_header import UNSAVED_MARK, PenfoldDocumentHeader
from penfold.ui.document_opening import DocumentOpening
from penfold.ui.document_saving import DocumentSaving
from penfold.ui.document_view import DocumentView, LayoutTicks, Start
from penfold.ui.menus import attach_main_menu
from penfold.ui.open_failure import damaged_pdf
from penfold.ui.page_actions import PageActions
from penfold.ui.preferences_dialog import (
    AUTHOR_NAME_KEY,
    INVALIDATE_SIGNATURES_KEY,
    RESPECT_INITIAL_VIEW_KEY,
    RESPECT_PERMISSIONS_KEY,
    SHOW_ANNOTATION_BAR_KEY,
)
from penfold.ui.respected_view import NO_PANEL, requested_destination, requested_layout, requested_panel
from penfold.ui.sidebar import sidebar as sidebar_views
from penfold.ui.sidebar.annotations_view import AnnotationsView
from penfold.ui.sidebar.attachments_view import AttachmentsView
from penfold.ui.sidebar.bookmarks_view import BookmarksView
from penfold.ui.sidebar.pages_view import PagesView
from penfold.ui.sidebar.sidebar import PenfoldSidebar
from penfold.ui.sidebar_control import SidebarControl
from penfold.ui.signed_document import PdfANotice, SignedNotice, shown_file_name
from penfold.ui.slideshow import Slideshow
from penfold.ui.welcome_page import PenfoldWelcomePage  # noqa: F401
from penfold.ui.zoom_controls import PenfoldZoomControls

logger = logging.getLogger(__name__)

# The layout, three ticks of the document menu, and how each starts in a new window.
LAYOUT_ACTIONS = {"continuous": True, "two-pages": False, "first-page-alone": False}

# Window actions and their shortcuts. They need a document, so they are off without one.
DOCUMENT_ACTIONS = {
    "zoom-in": ["<Control>plus", "<Control>equal", "<Control>KP_Add"],
    "zoom-out": ["<Control>minus", "<Control>KP_Subtract"],
    "fit-width": ["<Control>0"],
    "fit-page": [],
    "next-page": ["Page_Down"],
    "previous-page": ["Page_Up"],
    "first-page": ["<Control>Home"],
    "last-page": ["<Control>End"],
    "focus-page-entry": ["<Control>l"],
    "find": ["<Control>f"],
    "find-next": ["<Control>g"],
    "find-previous": ["<Shift><Control>g"],
    # Ctrl+S: saves, or in a PDF whose file is not saved over (signed, or PDF/A) asks where; the menu item is win.save.
    "save-shortcut": ["<Control>s"],
    # Ctrl+P: prints, or in a PDF that does not allow it says so; the menu item is win.print.
    "print-shortcut": ["<Control>p"],
    "slideshow": ["F5"],
    # The last items of the document menu; a signed PDF has its protection greyed out, as any change.
    "protection": [],
    "properties": [],
}
# Edits of the document; each is on only while there is something for it to do.
EDIT_ACTIONS = {
    "undo": ["<Control>z"],
    "redo": ["<Shift><Control>z"],
}
# Saving and printing: on while not saving; saving over the file, not that of a signed PDF or a PDF/A; printing, if it
# allows it.
SAVE_ACTIONS = {
    "save": [],
    "save-as": ["<Shift><Control>s"],
    "print": [],
}
WINDOW_ACCELERATORS = {
    "win.close": ["<Control>w"],
    **{f"win.{name}": keys for name, keys in EDIT_ACTIONS.items()},
    **{f"win.{name}": keys for name, keys in SAVE_ACTIONS.items()},
    "win.show-sidebar": ["F9"],
    "win.full-screen": ["F11"],
    **{f"win.{name}": keys for name, keys in DOCUMENT_ACTIONS.items()},
}
# Keys without Ctrl do nothing while typing in a field.
KEYS_WITHOUT_CONTROL = frozenset({"next-page", "previous-page"})


class _Showing(NamedTuple):
    """How a document is shown once it is open in the window.

    Attributes:
        position: where it is read, if not from its start.
        layout: the ticks of its layout.
        panel: the view of the side panel; NO_PANEL to hide the panel, None for the usual one.
        named_after_title: whether the window is named after its title.
        full_screen: whether it starts as slides.
    """

    position: Start | None
    layout: LayoutTicks
    panel: str | None = None
    named_after_title: bool = False
    full_screen: bool = False


@Gtk.Template(resource_path=f"{config.RESOURCE_BASE_PATH}/ui/window.ui")
class PenfoldWindow(Adw.ApplicationWindow):
    """A Penfold window, with or without a PDF."""

    __gtype_name__ = "PenfoldWindow"

    stack: Gtk.Stack = Gtk.Template.Child()
    split_view: Adw.OverlaySplitView = Gtk.Template.Child()
    sidebar: PenfoldSidebar = Gtk.Template.Child()
    welcome_menu_button: Gtk.MenuButton = Gtk.Template.Child()
    recent_button: Gtk.MenuButton = Gtk.Template.Child()
    document_header: PenfoldDocumentHeader = Gtk.Template.Child()
    toast_overlay: Adw.ToastOverlay = Gtk.Template.Child()
    document_view: DocumentView = Gtk.Template.Child()
    zoom_controls: PenfoldZoomControls = Gtk.Template.Child()
    document_toolbar_view: Adw.ToolbarView = Gtk.Template.Child()
    signatures_banner: Adw.Banner = Gtk.Template.Child()
    pdf_a_banner: Adw.Banner = Gtk.Template.Child()
    document_overlay: Gtk.Overlay = Gtk.Template.Child()

    def __init__(self, application: Gtk.Application) -> None:
        """Create a window of the application, showing the welcome page."""
        super().__init__(application=application)
        self.document: OpenDocument | None = None
        self.renderer: Renderer | None = None
        # The notice about the last edit, while it is shown, and where: in the window or over a dialogue.
        self._edit_toast: tuple[Adw.Toast, Command] | None = None
        self._edit_toast_overlay: Adw.ToastOverlay = self.toast_overlay
        self._settings = Gio.Settings(schema_id=config.APP_ID)
        self._take_remembered_size()
        self._settings.connect(f"changed::{RESPECT_PERMISSIONS_KEY}", self._on_respect_permissions_changed)
        self._settings.connect(f"changed::{INVALIDATE_SIGNATURES_KEY}", self._on_invalidate_signatures_changed)
        self.slideshow = Slideshow(self, self.document_view, self._show_around_pages)
        self.document_saving = DocumentSaving(self)
        self._signed_notice = SignedNotice(self)
        self._pdf_a_notice = PdfANotice(self)
        # Whether the panel and the annotation bar were shown before the slides hid them.
        self._shown_around = (True, False)
        # The layout the reader chose last, for the documents that do not impose theirs ("Respect Initial View").
        continuous, two_pages, first_alone = LAYOUT_ACTIONS.values()
        self._reader_layout: LayoutTicks = (continuous, two_pages, first_alone)
        # Whether the window is named after the title of the document shown, as it asked when it was opened.
        self._named_after_title = False
        attach_main_menu(self.welcome_menu_button)
        self.document_opening = DocumentOpening(
            self, lambda path: window_showing(self.get_application(), path), PenfoldWindow
        )
        self._add_actions()
        self.document_view.connect("current-page-changed", self._on_current_page_changed)
        self.document_view.connect("zoom-changed", self._on_zoom_changed)
        self.document_view.connect("viewport-changed", self._on_viewport_changed)
        self.document_header.page_entry.connect("page-chosen", self._on_page_chosen)
        self.connect("close-request", self._on_close_request)
        self._set_up_sidebar()

    @property
    def is_empty(self) -> bool:
        """Whether the window shows no document (a PDF from the desktop opens in an empty window)."""
        return self.document is None

    def shows(self, path: Path) -> bool:
        """Whether the window shows this PDF, reached by this path or by any other (a link to it).

        Never a new one, nor a signed version of it.
        """
        document = self.document
        return document is not None and document.has_file and same_file(document.path, path)

    # Actions.

    def _add_actions(self) -> None:
        close = Gio.SimpleAction(name="close")
        close.connect("activate", lambda _action, _parameter: self.close())
        self.add_action(close)
        # Its tick follows the window, also when the desktop takes it out of full screen.
        self.add_action(Gio.PropertyAction.new("full-screen", self, "fullscreened"))
        handlers: dict[str, Callable[[], object]] = {
            "zoom-in": self.document_view.zoom_in,
            "zoom-out": self.document_view.zoom_out,
            "fit-width": self.document_view.fit_width,
            "fit-page": self.document_view.fit_page,
            "next-page": self.document_view.page_down,
            "previous-page": self.document_view.page_up,
            "first-page": self.document_view.first_page,
            "last-page": self.document_view.last_page,
            "focus-page-entry": self.document_header.page_entry.focus,
            "save-shortcut": self.document_saving.save_shortcut,
            "print-shortcut": self.document_saving.print_shortcut,
            "slideshow": self.slideshow.start,
            "protection": self._show_protection,
            "properties": self._show_properties,
        }
        for name, handler in handlers.items():
            self.add_document_action(name, handler)
        editing: dict[str, Callable[[], object]] = {
            "undo": lambda: self._undo_or_redo(redo=False),
            "redo": lambda: self._undo_or_redo(redo=True),
            "save": self.document_saving.save,
            "save-as": self.document_saving.save_as,
            "print": self.document_saving.open_print_dialog,
        }
        for name, edit in editing.items():
            self.add_editing_action(name, edit)
        for name, state in LAYOUT_ACTIONS.items():
            # Without a parameter, activating it toggles its state.
            layout = Gio.SimpleAction.new_stateful(name, None, GLib.Variant.new_boolean(state))
            layout.set_enabled(False)
            layout.connect("change-state", self._on_layout_changed)
            self.add_action(layout)

    def add_document_action(self, name: str, handler: Callable[[], object]) -> None:
        """Add an action that needs a document: it is off without one."""
        action = Gio.SimpleAction(name=name, enabled=False)
        action.connect("activate", self._on_document_action, name, handler)
        self.add_action(action)

    def add_editing_action(self, name: str, edit: Callable[[], object]) -> None:
        """Add an action that changes or writes the document; it is off until there is something for it to do."""
        action = Gio.SimpleAction(name=name, enabled=False)
        action.connect("activate", self._on_editing_action, name, edit)
        self.add_action(action)

    def _on_editing_action(
        self, _action: Gio.SimpleAction, _parameter: None, name: str, edit: Callable[[], object]
    ) -> None:
        """Save, print, change the pages…: first accept what is being edited on a page (a text box, a move).

        Undo and redo do not: in a text box being written, they undo its own typing (_undo_or_redo).
        """
        if name not in {"undo", "redo"}:
            self.document_view.finish_editing()
        edit()

    def _on_document_action(self, _action: Gio.SimpleAction, _parameter: None, name: str, handler: object) -> None:
        if name in KEYS_WITHOUT_CONTROL and isinstance(self.get_focus(), Gtk.Editable | Gtk.Text):
            return
        # With the focus on the thumbnails, Ctrl++ and Ctrl+- zoom them instead of the document.
        if name in {"zoom-in", "zoom-out"} and self.pages_view.has_focus_inside():
            (self.pages_view.zoom_in if name == "zoom-in" else self.pages_view.zoom_out)()
            return
        assert callable(handler)
        handler()

    def enable_action(self, name: str, enabled: bool) -> None:
        """Turn on or off one of the window's actions."""
        action = self.lookup_action(name)
        assert isinstance(action, Gio.SimpleAction)
        action.set_enabled(enabled)

    def _undo_or_redo(self, *, redo: bool) -> None:
        """Undo or redo the last edit of the document; while typing in a field, its own text instead.

        Form fields on the pages are part of the document: what is typed in them is undone as an edit.
        """
        focus = self.get_focus()
        if isinstance(focus, Gtk.Text) and not focus.is_ancestor(self.document_view):
            focus.activate_action("text.redo" if redo else "text.undo", None)
        elif self.document is not None:
            (self.document.redo if redo else self.document.undo)()

    def _update_edit_actions(self) -> None:
        """Undo and Redo are on while there is something to undo or redo."""
        document = self.document
        for name, enabled in (
            ("undo", document is not None and document.can_undo),
            ("redo", document is not None and document.can_redo),
        ):
            self.enable_action(name, enabled)

    def show_toast(self, title: str, command: Command | None, overlay: Adw.ToastOverlay | None = None) -> None:
        """Show a notice, with Undo if it is about an edit, in the window or in an overlay of a dialogue over it."""
        if command is not None:
            self.show_undo_toast(title, command, overlay)
        else:
            (overlay or self.toast_overlay).add_toast(Adw.Toast(title=title))

    def show_undo_toast(self, title: str, command: Command, overlay: Adw.ToastOverlay | None = None) -> None:
        """Show a notice with Undo for an edit, in the window or in an overlay of a dialogue over it."""
        toast = Adw.Toast(title=title, button_label=_("_Undo"))

        def undo(_toast: Adw.Toast) -> None:
            if self.document is not None and self.document.last_edit is command:
                self.document.undo()

        toast.connect("button-clicked", undo)
        self.show_edit_toast(toast, command, overlay)

    def show_edit_toast(self, toast: Adw.Toast, command: Command, overlay: Adw.ToastOverlay | None = None) -> None:
        """Show a notice about an edit, in the window or in an overlay; it goes once the edit is no longer the last."""

        def forget(dismissed: Adw.Toast) -> None:
            if self._edit_toast is not None and self._edit_toast[0] is dismissed:
                self._edit_toast = None

        toast.connect("dismissed", forget)
        self._edit_toast = (toast, command)
        self._edit_toast_overlay = overlay or self.toast_overlay
        self._edit_toast_overlay.add_toast(toast)

    def keep_edit_toast(self, overlay: Adw.ToastOverlay) -> None:
        """Go on showing in the window the notice about an edit, if it was in the overlay of a dialogue now closed."""
        if self._edit_toast is not None and self._edit_toast_overlay is overlay:
            toast, command = self._edit_toast
            self.show_undo_toast(toast.get_title() or "", command)

    def _dismiss_stale_edit_toast(self) -> None:
        """Take away the notice about an edit once that edit was undone or another one came after it."""
        if self._edit_toast is None:
            return
        toast, command = self._edit_toast
        if self.document is None or self.document.last_edit is not command:
            self._edit_toast = None
            toast.dismiss()

    # The document's menu and title, its layout, and what is around its pages.

    def _show_protection(self) -> None:
        """Show what the document asks of whoever opens it, to change it as one edit.

        As any edit, it first accepts what is being edited on a page.
        """
        if self.document is not None:
            self.document_view.finish_editing()
            PenfoldProtectionDialog(self.document).present(self)

    def _show_properties(self) -> None:
        """Show what is known about the document, to change its information as one edit when it is closed.

        As any edit, it first accepts what is being edited on a page.
        """
        if self.document is not None:
            self.document_view.finish_editing()
            PenfoldPropertiesDialog(self.document).present(self)

    def _show_title(self) -> None:
        """The document's title and file name in the header, and in the window's title, with "• " for changes."""
        document = self.document
        if document is None:
            self.set_title("Penfold")
            return
        self.document_header.show_document(document)
        mark = UNSAVED_MARK if document.is_modified else ""
        name = document.title if self._named_after_title and document.title else shown_file_name(document)
        self.set_title(mark + _("{file_name} — Penfold").format(file_name=name))

    def _on_layout_changed(self, action: Gio.SimpleAction, value: GLib.Variant) -> None:
        """A tick changed by the reader: the layout is the reader's from now on, also for the next documents."""
        action.set_state(value)
        continuous, two_pages, first_alone = self._reader_layout = self._layout_ticks()
        self.document_view.set_layout(continuous, two_pages, first_alone)
        self._update_layout_actions()

    def _layout_ticks(self) -> LayoutTicks:
        """The three ticks of the layout, as the menu shows them."""
        continuous, two_pages, first_alone = (self._layout_tick(name) for name in LAYOUT_ACTIONS)
        return continuous, two_pages, first_alone

    def _show_layout_ticks(self, ticks: LayoutTicks) -> None:
        """Tick the layout of a document being opened, which the view takes with it (not as the reader's choice)."""
        for name, ticked in zip(LAYOUT_ACTIONS, ticks, strict=True):
            action = self.lookup_action(name)
            assert isinstance(action, Gio.SimpleAction)
            action.set_state(GLib.Variant.new_boolean(ticked))

    def _layout_tick(self, name: str) -> bool:
        action = self.lookup_action(name)
        assert action is not None
        state = action.get_state()
        return state is not None and state.get_boolean()

    def _update_layout_actions(self) -> None:
        """The layout ticks need a document; First page alone, also Two pages."""
        enabled = self.document is not None
        self.enable_action("continuous", enabled)
        self.enable_action("two-pages", enabled)
        self.enable_action("first-page-alone", enabled and self._layout_tick("two-pages"))

    def _set_document_actions_enabled(self, enabled: bool) -> None:
        for name in DOCUMENT_ACTIONS:
            self.enable_action(name, enabled)
        self._signed_notice.show_document()
        self._pdf_a_notice.show_document()
        if self.document is not None and self.document.signed:
            self.enable_action("protection", False)  # As anything that changes a signed PDF, but for annotating.
        self._update_layout_actions()
        self._update_zoom_actions()
        self._update_edit_actions()
        self.page_actions.update_actions()
        self.bookmark_editing.update_actions()
        self.annotating.update_actions()
        self.area_selecting.update_actions()
        self.document_saving.update_actions()

    def _on_annotation_toolbar_shown(self, toolbar: AnnotationToolbar, _property: GObject.ParamSpec) -> None:
        """While the annotation bar is shown, the toasts rise above it."""
        if toolbar.get_visible():
            self.toast_overlay.add_css_class("annotation-bar-shown")
        else:
            self.toast_overlay.remove_css_class("annotation-bar-shown")

    def _place_overlay_child(self, overlay: Gtk.Overlay, child: Gtk.Widget, area: Gdk.Rectangle) -> bool:
        """Put the annotation bar at the bottom of the document, centred, left of the zoom buttons.

        When the window is too narrow for both, the zoom buttons rise above the bar.
        """
        if child is self.annotation_toolbar:
            natural = child.get_preferred_size()[1]
            area.width, area.height = natural.width, natural.height
            area.x = bar_position(overlay.get_width(), natural.width)
            area.y = self._annotation_toolbar_top(overlay)
            return True
        if child is self.zoom_controls and self.annotation_toolbar.get_visible():
            bar_width = self.annotation_toolbar.get_preferred_size()[1].width
            if fits_beside_zoom_buttons(overlay.get_width(), bar_width):
                return False
            natural = child.get_preferred_size()[1]  # With its margins: its bottom one is left out.
            area.width, area.height = natural.width, natural.height
            area.x = overlay.get_width() - natural.width
            area.y = self._annotation_toolbar_top(overlay) - ZOOM_LIFT_GAP - natural.height + child.get_margin_bottom()
            return True
        return False

    def _annotation_toolbar_top(self, overlay: Gtk.Overlay) -> int:
        """Where the annotation bar starts, from the top of the document."""
        bar = self.annotation_toolbar
        return overlay.get_height() - bar.get_preferred_size()[1].height - bar.get_margin_bottom()

    def _update_zoom_actions(self) -> None:
        for name, enabled in (
            ("zoom-in", self.document_view.can_zoom_in),
            ("zoom-out", self.document_view.can_zoom_out),
        ):
            self.enable_action(name, enabled)

    def _show_around_pages(self, shown: bool) -> None:
        """For the slides, hide the header, the panel, the annotation bar and the zoom buttons; then bring them back.

        The panel and the annotation bar come back only if they were shown before.
        """
        if not shown:
            self._shown_around = (self.split_view.get_show_sidebar(), self.annotation_toolbar.get_visible())
            self.split_view.set_show_sidebar(False)
            self.annotation_toolbar.set_visible(False)
        else:
            sidebar, annotation_bar = self._shown_around
            self.split_view.set_show_sidebar(sidebar)
            self.annotation_toolbar.set_visible(annotation_bar)
        self.document_toolbar_view.set_reveal_top_bars(shown)
        self.zoom_controls.set_visible(shown)

    # Side panel.

    def _set_up_sidebar(self) -> None:
        """The views of the side panel and the pieces that edit what they show; then what the panel does.

        The annotation bar comes first: the panel's width leaves room for it.
        """
        self.annotation_toolbar = AnnotationToolbar(self._choose_hidden_tools)
        self.annotation_toolbar.show_tools(self._hidden_tools())
        self.document_overlay.add_overlay(self.annotation_toolbar)
        self.document_overlay.connect("get-child-position", self._place_overlay_child)
        self.annotation_toolbar.connect("notify::visible", self._on_annotation_toolbar_shown)
        self.pages_view = PagesView()
        self.pages_view.connect("page-activated", lambda _view, page: self.document_view.go_to(page))
        self.page_actions = PageActions(self)
        self.sidebar.add_view(sidebar_views.PAGES, self.pages_view)
        self.bookmarks_view = BookmarksView()
        self.bookmarks_view.connect("destination-activated", self._on_destination_activated)
        self.sidebar.add_view(sidebar_views.BOOKMARKS, self.bookmarks_view)
        self.bookmark_editing = BookmarkEditing(
            self, self.bookmarks_view, self.document_view, lambda: self.document, self.show_undo_toast
        )
        self.annotating = Annotating(
            self,
            self.annotation_toolbar,
            self.document_view,
            lambda: self.document,
            lambda: self._settings.get_string(AUTHOR_NAME_KEY),
            notify=lambda message: self.toast_overlay.add_toast(Adw.Toast(title=message)),
        )
        self._settings.connect(f"changed::{HIDDEN_TOOLS_KEY}", self._on_hidden_tools_changed)
        self.area_selecting = AreaSelecting(self)
        self.attachments_view = AttachmentsView()
        self.attachment_editing = AttachmentEditing(self, self.attachments_view, lambda: self.document, self.show_toast)
        self.annotation_editing = AnnotationEditing(
            self,
            self.document_view,
            lambda: self.document,
            self.show_toast,
            lambda: self._settings.get_string(AUTHOR_NAME_KEY),
            keep_toast=self.keep_edit_toast,
            files=self.attachment_editing,
        )
        self.document_view.connect("file-requested", lambda _view, annotation: self._open_file_of(annotation))
        self.annotations_view = AnnotationsView()
        self.annotations_view.connect("annotation-activated", self._on_destination_activated)
        self.annotations_view.connect("menu-requested", self._on_annotation_menu_requested)
        self.sidebar.add_view(sidebar_views.ANNOTATIONS, self.annotations_view)
        self.attachments_view.connect("annotation-activated", self._go_to_annotation)
        self.attachments_view.connect("annotation-menu-requested", self._on_annotation_menu_requested)
        self.sidebar.add_view(sidebar_views.ATTACHMENTS, self.attachments_view)
        self.sidebar_control = SidebarControl(self)

    def _hidden_tools(self) -> frozenset[Tool]:
        return hidden_tools(self._settings.get_strv(HIDDEN_TOOLS_KEY))

    def _choose_hidden_tools(self, hidden: frozenset[Tool]) -> None:
        """Keep the tools hidden in the setting; the default is kept as such, so that a new default reaches it."""
        values = [tool.value for tool in Tool if tool in hidden]
        default = self._settings.get_default_value(HIDDEN_TOOLS_KEY)
        if default is not None and set(default.get_strv()) == set(values):
            self._settings.reset(HIDDEN_TOOLS_KEY)
        else:
            self._settings.set_strv(HIDDEN_TOOLS_KEY, values)

    def _on_hidden_tools_changed(self, _settings: Gio.Settings, _key: str) -> None:
        """Every window shows the tools chosen at once; with a narrower bar, the panel may be wider."""
        hidden = self._hidden_tools()
        self.annotation_toolbar.show_tools(hidden)
        self.annotating.leave_hidden_tools(hidden)
        self.sidebar_control.fit_width()

    def _on_annotation_menu_requested(
        self, view: AnnotationsView | AttachmentsView, annotation: Annotation, x: float, y: float
    ) -> None:
        """The menu of an annotation of the panel, at its row; the document goes to it first, as a click does."""
        self._go_to_annotation(view, annotation)
        self.annotation_editing.open_menu(annotation, x, y, view)

    def _go_to_annotation(self, view: Gtk.Widget, annotation: Annotation) -> None:
        """Go to an annotation from the panel, with its height on the top third."""
        if self.renderer is not None:
            place = self.renderer.layout.place(annotation.page, annotation.rectangle[1])
            if place is not None:
                page, top = place
                self._on_destination_activated(view, page, -1.0 if top is None else top)

    # Showing a document.

    def show_document(self, document: OpenDocument, *, quiet: bool = False, goes_on: bool = False) -> bool:
        """Show a document in this window, instead of the one shown, and return True; False if it cannot be drawn.

        Then it says so, unless quiet. One that goes on from the one shown (a copy just made of it) is shown as that one
        was, where it was being read, and not as it asks to be opened.
        """
        try:
            # A document just made may have its pages in another order than their PDFs: two files alternated.
            renderer = Renderer(document.sources.spans, document.pages)
        except GLib.Error:
            logger.warning("Poppler could not open %s", document.path)
            return self._cannot_show(document, quiet=quiet)
        except Exception:
            # Preparing its pages to be drawn went wrong for a reason not foreseen: Poppler counted fewer pages than
            # pikepdf, say (sources.unforeseen_open_error).
            logger.warning("Could not prepare %s to be drawn, for a reason not foreseen", document.path, exc_info=True)
            return self._cannot_show(document, quiet=quiet)
        self.slideshow.stop()
        showing = self._shown_now() if goes_on else None
        self._close_document()
        # Where it was left is in the history: read after the document shown is closed, which may be the same file, and
        # before this one is put first.
        showing = showing or self._first_shown(document, renderer)
        self.document, self.renderer = document, renderer
        self.document_saving.show_document()
        renderer.hide_annotations(document.left_out_by_poppler)
        renderer.hide_fields(document.form_fields)
        self.document_opening.remember_document()
        self.document_opening.show_recent_documents()  # Its own document is not in the list of the window.
        document.respect_permissions(self._settings.get_boolean(RESPECT_PERMISSIONS_KEY))
        document.let_invalidate_signatures(self._settings.get_boolean(INVALIDATE_SIGNATURES_KEY))
        document.add_listener(self._on_document_changed)
        self._named_after_title = showing.named_after_title
        self._show_title()
        self.stack.set_visible_child_name("document")
        self._show_layout_ticks(showing.layout)
        # The panel opens by itself when a PDF is loaded, unless the PDF asks for none. Before the slides too: they hide
        # it at once, and it is there when they are left.
        self.split_view.set_show_sidebar(showing.panel != NO_PANEL)
        self.document_view.set_document(document, renderer, showing.position, showing.layout)
        self.sidebar_control.show_document(document, renderer)
        self.attachment_editing.update_actions()
        # A PDF with bookmarks opens with them in sight; any other, with its pages.
        self.sidebar.show_view(
            showing.panel or (sidebar_views.BOOKMARKS if document.bookmarks else sidebar_views.PAGES)
        )
        self._set_document_actions_enabled(True)
        # "Show Annotation Bar at Start": each document opens with the bar, if it may be annotated.
        if self._settings.get_boolean(SHOW_ANNOTATION_BAR_KEY):
            self.annotating.show_bar()
        self.document_view.grab_focus()
        # What PDFs call full screen are the slides.
        if showing.full_screen:
            self.slideshow.start()
        return True

    def _cannot_show(self, document: OpenDocument, *, quiet: bool) -> bool:
        """Close a document that cannot be shown and return False; say so, unless quiet."""
        if not quiet:
            self.show_message(damaged_pdf())
        document.close()
        return False

    def _first_shown(self, document: OpenDocument, renderer: Renderer) -> _Showing:
        """How a document just opened is shown: where it was left, with the initial view it asks for if followed."""
        position = self.document_opening.remembered_position(document)
        respected = self._respected_view(document)
        if respected is None:
            return _Showing(position, self._reader_layout)
        return _Showing(
            # The first time it is opened, or if positions are not remembered, where it asks.
            position or requested_destination(document.requested_opening, renderer.layout),
            requested_layout(respected.layout, respected.separate_cover, self._reader_layout),
            requested_panel(respected.panel, document),
            respected.show_title,
            respected.full_screen,
        )

    def _shown_now(self) -> _Showing:
        """How the document shown is; its searches do not go on."""
        panel = self.sidebar.visible_view if self.split_view.get_show_sidebar() else NO_PANEL
        return _Showing(
            self.document_view.reading_position(),
            self._layout_ticks(),
            None if panel == sidebar_views.SEARCH else panel,
            self._named_after_title,
        )

    def _respected_view(self, document: OpenDocument) -> InitialView | None:
        """The initial view a document asks for, if it is followed: a file opened, with "Respect Initial View" on."""
        if document.is_new or not self._settings.get_boolean(RESPECT_INITIAL_VIEW_KEY):
            return None
        return document.initial_view

    def _on_document_changed(self, changes: Change) -> None:
        """Show what an edit, an undo or a redo changed."""
        if self.document is None or self.renderer is None:
            return
        self._update_edit_actions()
        self._dismiss_stale_edit_toast()
        self._show_title()
        if Change.FILE in changes:
            self.document_opening.remember_document()  # Saved under another name: the new file is the one open.
            self._pdf_a_notice.update()
        if Change.PAGES in changes:
            self.page_actions.update_actions()
            self.renderer.set_pages(self.document.pages, self.document.sources.spans)
            # The pages of a PDF added come with their annotations, and their replies folded, and with their fields.
            self.renderer.hide_annotations(self.document.left_out_by_poppler)
            self.renderer.hide_fields(self.document.form_fields)
            self.document_view.pages_changed()
            self.pages_view.pages_changed()
            self.sidebar_control.search_view.pages_changed()
            self.annotations_view.pages_changed()
            self.bookmarks_view.pages_changed()
            self.attachments_view.attachments_changed()
        if Change.ANNOTATIONS in changes:
            self.renderer.hide_annotations(self.document.left_out_by_poppler)
            self.annotations_view.annotations_changed()
            self.document_view.annotations_changed()
            self.pages_view.annotations_changed()
            self.annotation_editing.annotations_changed()
            self.attachments_view.attachments_changed()
        if Change.BOOKMARKS in changes:
            self.bookmarks_view.bookmarks_changed()
            self.bookmark_editing.update_actions()
        if Change.FORM in changes:
            self.document_view.form_changed()
        if Change.ATTACHMENTS in changes:
            self.attachments_view.attachments_changed()
        if Change.PERMISSIONS in changes:
            self.page_actions.update_actions()
            self.document_saving.update_actions()
            self.bookmark_editing.update_actions()
            self.annotating.update_actions()
            self.area_selecting.update_actions()
            self.attachment_editing.update_actions()
            self.document_view.permissions_changed()
            self._signed_notice.update()

    def _on_respect_permissions_changed(self, settings: Gio.Settings, key: str) -> None:
        """Turning "Respect Permissions" on or off applies at once: the lock and the tools follow."""
        if self.document is not None:
            self.document.respect_permissions(settings.get_boolean(key))

    def _on_invalidate_signatures_changed(self, settings: Gio.Settings, key: str) -> None:
        """Turning "Allow Changes That Invalidate the Digital Signature" on or off applies at once too."""
        if self.document is not None:
            self.document.let_invalidate_signatures(settings.get_boolean(key))

    def _close_document(self) -> None:
        self.page_actions.stop_background_work()
        self.document_saving.leave_document()
        self.document_opening.remember_document(with_position=True)
        if self.renderer is not None:
            self.renderer.close()
        if self.document is not None:
            self.document.close()
        self.document, self.renderer = None, None

    def show_message(self, heading: str, body: str = "") -> None:
        """Tell something in a dialogue with OK, over the window."""
        # A single button answers both Enter and Esc, as GNOME's guidelines say.
        dialog = Adw.AlertDialog(heading=heading, body=body, default_response="ok", close_response="ok")
        dialog.add_response("ok", _("_OK"))
        dialog.present(self)

    # Window size: the one the last window closed had, with a document or without; opening a PDF keeps it.

    def _take_remembered_size(self) -> None:
        """Start at the size remembered, maximized if it was; it is also the size it takes when unmaximized.

        It is given before the window is shown: once shown, on Windows GTK no longer follows a new default size.
        """
        settings = self._settings
        self.set_default_size(settings.get_int("window-width"), settings.get_int("window-height"))
        if settings.get_boolean("window-maximized"):
            self.maximize()

    def _remember_size(self) -> None:
        settings = self._settings
        settings.set_boolean("window-maximized", self.is_maximized())
        if not self.is_maximized():
            width, height = self.get_default_size()
            settings.set_int("window-width", width)
            settings.set_int("window-height", height)

    def _on_close_request(self, _window: Gtk.Window) -> bool:
        """Closing the window (Ctrl+W, its button) asks first about unsaved changes.

        What is being edited on a page counts: it is accepted first. While something is being written from the document
        (a save, pages extracted, a print), it waits for it.
        """
        self.document_view.finish_editing()
        if not self.document_saving.may_close:
            self.document_saving.close_after_asking()
            return True
        self._remember_size()
        self._close_document()
        return False

    # Following the view.

    def _on_current_page_changed(self, view: DocumentView) -> None:
        if self.document is not None:
            self.document_header.page_entry.show_page(self.document, view.current_page)
            self.pages_view.show_current_page(view.current_page)
            self.annotations_view.show_reading_page(view.current_page)

    def _on_zoom_changed(self, view: DocumentView) -> None:
        self.zoom_controls.show_fit(view.fit)
        self._update_zoom_actions()

    def _open_file_of(self, annotation: Annotation) -> None:
        """Open the file of a file attachment or of multimedia, double-clicked on its page.

        A file that is only downloaded (only_downloaded) is downloaded instead: what is left to do with it.
        """
        file = shown_file(annotation)
        if file is None:
            return
        if only_downloaded(annotation):
            self.attachment_editing.download(file)
        else:
            self.attachment_editing.open(file)

    def _on_destination_activated(self, _view: Gtk.Widget, page: int, top: float) -> None:
        """Go to a destination from the panel, with its height on the top third; -1 means no height."""
        self.document_view.go_to(page, None if top < 0 else top)

    def _on_viewport_changed(self, view: DocumentView) -> None:
        """The panel follows the reading: the part shown on the thumbnails."""
        self.pages_view.show_visible_areas(view.visible_areas())
        self.bookmarks_view.follow(*view.reading_point())

    def _on_page_chosen(self, _entry: Gtk.Widget, page: int) -> None:
        self.document_view.go_to(page)
        self.document_view.grab_focus()


def window_showing(application: Gio.Application | None, path: Path) -> PenfoldWindow | None:
    """The window of the application that shows this PDF, if any.

    Only the open windows count: a closed one can still exist in Python, without its document.
    """
    if isinstance(application, Gtk.Application):
        for window in application.get_windows():
            if isinstance(window, PenfoldWindow) and window.shows(path):
                return window
    return None


def same_file(first: Path, second: Path) -> bool:
    """Whether two paths lead to the same file; if one cannot be read (it is gone), whether they are the same path.

    Each file has a number of its own, but the system may not know it (0: on Windows, in some network folders): then
    any two files there would look the same, and only the same path is taken for the same file.
    """
    try:
        first_file, second_file = first.stat(), second.stat()
    except OSError:
        return first.absolute() == second.absolute()
    if not first_file.st_ino or not second_file.st_ino:
        return first.absolute() == second.absolute()
    return (first_file.st_dev, first_file.st_ino) == (second_file.st_dev, second_file.st_ino)
