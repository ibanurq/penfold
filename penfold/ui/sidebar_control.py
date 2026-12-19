"""The side panel of a window: showing and hiding it, its width, Find, and the keys without Control.

The keys act on the view the panel shows (Delete, F2, the Menu key) or mark text (H, U); Esc closes Find, clears the
selection, leaves the tool or full screen.
"""

from typing import TYPE_CHECKING

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

from penfold import config
from penfold.document.document import OpenDocument
from penfold.rendering.renderer import Renderer
from penfold.rendering.text_search import ContextReader
from penfold.ui.annotation_toolbar import BAR_MARGIN, Tool
from penfold.ui.dialogs.signature_dialog import PenfoldSignatureDialog
from penfold.ui.sidebar import sidebar as sidebar_views
from penfold.ui.sidebar.annotations_view import AnnotationsView
from penfold.ui.sidebar.attachments_view import AttachmentsView
from penfold.ui.sidebar.bookmarks_view import BookmarksView
from penfold.ui.sidebar.pages_view import PagesView
from penfold.ui.sidebar.search_view import SearchView
from penfold.ui.sidebar.sidebar import PenfoldSidebar, clamp_width
from penfold.ui.sidebar.signatures_view import SignaturesView

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

# Room the document keeps beside the panel, besides what its header needs.
DOCUMENT_ROOM = 160
# How long the panel waits, at most, for a growing window to make room for it.
SIDEBAR_WAIT_MICROSECONDS = 500_000


class SidebarControl:
    """What the side panel of a window does, besides the views the window gives it: it adds Signatures and Find."""

    def __init__(self, window: "PenfoldWindow") -> None:
        """F9 shows or hides the panel; its width is remembered; the main menu ☰ follows it.

        Made once the window has the views of the panel and the pieces that edit what they show.
        """
        self._window = window
        self._settings = Gio.Settings(schema_id=config.APP_ID)
        # Whether Find showed the hidden panel, so that Esc hides it again.
        self._find_showed_sidebar = False
        window.add_action(Gio.PropertyAction.new("show-sidebar", window.split_view, "show-sidebar"))
        window.split_view.bind_property(
            "show-sidebar",
            window.document_header.main_menu_button,
            "visible",
            GObject.BindingFlags.SYNC_CREATE | GObject.BindingFlags.INVERT_BOOLEAN,
        )
        self._chosen_sidebar_width = clamp_width(self._settings.get_int("sidebar-width"))
        self.fit_width()
        # The window's new width is known as soon as it is asked for (default-width); maximized and full-screen
        # windows get theirs from the screen, once they are laid out.
        window.connect("notify::default-width", lambda _window, _property: self.fit_width())
        for size_property in ("notify::maximized", "notify::fullscreened"):
            window.connect(size_property, lambda _window, _property: GLib.idle_add(self.fit_width))
        window.sidebar.connect("resize-started", lambda _sidebar: window.document_view.defer_fit(True))
        window.sidebar.connect("resized", self._on_sidebar_resized)
        window.sidebar.connect("resize-finished", self._on_sidebar_resize_finished)
        self._set_up_signatures_view()
        self.search_view = SearchView()
        self.search_view.connect("result-chosen", self._on_result_chosen)
        self.search_view.connect("results-added", self._on_results_added)
        self.search_view.connect("results-cleared", lambda _view: window.document_view.view_drawing.clear_matches())
        self.search_view.connect("close-requested", lambda _view: self.close_find())
        window.sidebar.add_view(sidebar_views.SEARCH, self.search_view)
        window.sidebar.connect("view-changed", self._on_sidebar_view_changed)
        window.split_view.connect("notify::show-sidebar", self._on_sidebar_shown_or_hidden)
        window.add_document_action("find", self.open_find)
        window.add_document_action("find-next", lambda: self._find_step(1))
        window.add_document_action("find-previous", lambda: self._find_step(-1))
        self._add_delete_key()
        escape = Gtk.EventControllerKey()
        escape.connect("key-pressed", self._on_key_pressed)
        window.add_controller(escape)

    def _on_sidebar_resized(self, _sidebar: PenfoldSidebar, width: int) -> None:
        self._chosen_sidebar_width = min(clamp_width(width), self._widest_sidebar())
        self.fit_width()

    def _on_sidebar_resize_finished(self, _sidebar: PenfoldSidebar) -> None:
        """The zoom is fitted once, when the border is released, not while dragging."""
        self._window.document_view.defer_fit(False)
        self._settings.set_int("sidebar-width", self._chosen_sidebar_width)

    def _widest_sidebar(self) -> int:
        """The widest the panel can be in this window: the document keeps the room its header and the bar need.

        The room for the annotation bar, with a margin at each side as below it, is kept whether it is shown or not:
        showing it does not narrow the panel.
        """
        content = self._window.split_view.get_content()
        document_minimum = content.measure(Gtk.Orientation.HORIZONTAL, -1)[0] if content is not None else 0
        free = not (self._window.is_maximized() or self._window.is_fullscreen())
        window_width = self._window.get_default_size()[0] if free else self._window.get_width()
        room = max(document_minimum + DOCUMENT_ROOM, self._window.annotation_toolbar.natural_width() + 2 * BAR_MARGIN)
        return clamp_width(window_width - room)

    def fit_width(self) -> bool:
        """Give the panel the width chosen, or less if the window is too narrow for it (it is not forgotten)."""
        width = min(self._chosen_sidebar_width, self._widest_sidebar())
        self._window.split_view.set_min_sidebar_width(width)
        self._window.split_view.set_max_sidebar_width(width)
        return GLib.SOURCE_REMOVE

    def _set_up_signatures_view(self) -> None:
        """The Signatures view, offered only for a signed PDF; a click on a signature shows what it says.

        "View Signatures", in the banner of a signed PDF, shows the view, opening the panel if it is hidden.
        """
        self.signatures_view = SignaturesView()
        self.signatures_view.connect(
            "signature-activated", lambda _view, signature: PenfoldSignatureDialog(signature).present(self._window)
        )
        self._window.sidebar.add_view(sidebar_views.SIGNATURES, self.signatures_view)
        self._window.signatures_banner.connect("button-clicked", lambda _banner: self._show_signatures())

    def _show_signatures(self) -> None:
        self._window.split_view.set_show_sidebar(True)
        self._window.sidebar.show_view(sidebar_views.SIGNATURES)

    def show_document(self, document: OpenDocument, renderer: Renderer) -> None:
        """Show a document in every view of the side panel, and offer Signatures only if it is signed; Find is left."""
        self._window.pages_view.set_document(document, renderer, self._window.document_view.annotation_layer.kept_looks)
        self._window.bookmarks_view.set_document(document, renderer)
        assert self._window.document_view.content is not None
        self._window.annotations_view.set_document(document, self._window.document_view.content, renderer)
        self._window.attachments_view.set_document(document)
        self.signatures_view.set_signatures(document.signatures)
        self._window.sidebar.set_signatures_offered(bool(document.signatures))
        self.search_view.set_document(
            lambda: renderer.sources,
            lambda: renderer.layout,
            document.page_label,
            ContextReader(renderer.poppler).context,
        )
        self._window.sidebar.close_search()

    def show_when_it_fits(self) -> None:
        """Show the panel as soon as the window is wide enough for it and the document (or after half a second).

        A window that grows from the small welcome size takes a moment to do so; showing the panel before would ask
        for more room than the window has.
        """
        if self._window.split_view.get_show_sidebar():
            return
        started = GLib.get_monotonic_time()

        def check(_widget: Gtk.Widget, _clock: Gdk.FrameClock) -> bool:
            content = self._window.split_view.get_content()
            needed = self._window.split_view.get_max_sidebar_width() + (
                content.measure(Gtk.Orientation.HORIZONTAL, -1)[0] if content is not None else 0
            )
            waited = GLib.get_monotonic_time() - started > SIDEBAR_WAIT_MICROSECONDS
            if self._window.get_width() >= needed or self._window.split_view.get_collapsed() or waited:
                self._window.split_view.set_show_sidebar(True)
                return GLib.SOURCE_REMOVE
            return GLib.SOURCE_CONTINUE

        self._window.add_tick_callback(check)

    def open_find(self) -> None:
        """Show the panel with Find and put the cursor in its box (Ctrl+F)."""
        sidebar_hidden = not self._window.split_view.get_show_sidebar()
        self._window.split_view.set_show_sidebar(True)
        self._window.sidebar.show_view(sidebar_views.SEARCH)
        if sidebar_hidden:
            self._find_showed_sidebar = True
        self.search_view.focus()

    def close_find(self) -> None:
        """Go back to the view Find covered (Esc) and to the document; hide the panel again if Find showed it."""
        hide_sidebar = self._find_showed_sidebar
        self._window.sidebar.close_search()
        if hide_sidebar:
            self._window.split_view.set_show_sidebar(False)
        self._window.document_view.grab_focus()

    def _find_step(self, direction: int) -> None:
        """Ctrl+G and Shift+Ctrl+G: the next or previous match; they open Find if it is closed."""
        if self._window.sidebar.visible_view != sidebar_views.SEARCH or not self._window.split_view.get_show_sidebar():
            self.open_find()
            return
        self.search_view.current_page = self._window.document_view.current_page
        if direction > 0:
            self.search_view.next_result()
        else:
            self.search_view.previous_result()

    def _on_result_chosen(self, view: SearchView, index: int) -> None:
        result = view.result_list[index]
        self._window.document_view.go_to(result.page, result.top)
        self._window.document_view.view_drawing.set_current_match(result)

    def _on_results_added(self, view: SearchView) -> None:
        if self._window.sidebar.visible_view == sidebar_views.SEARCH:
            self._window.document_view.view_drawing.add_matches(view.last_added)

    def _on_sidebar_shown_or_hidden(self, split_view: Adw.OverlaySplitView, _property: GObject.ParamSpec) -> None:
        """Once the panel is hidden, Find no longer holds it open: if it is shown again by hand, Esc leaves it."""
        if not split_view.get_show_sidebar():
            self._find_showed_sidebar = False

    def _on_sidebar_view_changed(self, sidebar: PenfoldSidebar) -> None:
        """Matches are highlighted while Find is shown; another view chosen keeps the panel open."""
        if sidebar.visible_view != sidebar_views.SEARCH:
            self._find_showed_sidebar = False
        self._window.document_view.view_drawing.clear_matches()
        if sidebar.visible_view == sidebar_views.SEARCH:
            self.search_view.current_page = self._window.document_view.current_page
            self.search_view.focus()
            self._window.document_view.view_drawing.add_matches(self.search_view.result_list)
            current = self.search_view.current
            if 0 <= current < len(self.search_view.result_list):
                self._window.document_view.view_drawing.set_current_match(self.search_view.result_list[current])

    def _on_key_pressed(
        self, _controller: Gtk.EventControllerKey, keyval: int, _keycode: int, _state: Gdk.ModifierType
    ) -> bool:
        """Esc, when nothing in the window used the key before (a menu, a dialogue…), does the first that applies.

        It closes Find, or else clears the selection of the panel view shown, or else goes back to the tool Select Text
        (from the image tool, to the tool chosen before), or else leaves full screen.
        """
        if keyval != Gdk.KEY_Escape:
            return False
        if self._window.sidebar.visible_view == sidebar_views.SEARCH:
            self.close_find()
            return True
        if self._unselect_panel_view():
            return True
        if self._window.annotating.tool is not Tool.SELECT:
            self._window.annotating.leave_tool()
            return True
        if self._window.is_fullscreen():
            self._window.unfullscreen()
            return True
        return False

    def _unselect_panel_view(self) -> bool:
        """Clear the selection of the view of the panel shown, if it has one; return whether anything was selected."""
        if not self._window.split_view.get_show_sidebar():
            return False
        views: dict[str, PagesView | BookmarksView | AnnotationsView | AttachmentsView] = {
            sidebar_views.PAGES: self._window.pages_view,
            sidebar_views.BOOKMARKS: self._window.bookmarks_view,
            sidebar_views.ANNOTATIONS: self._window.annotations_view,
            sidebar_views.ATTACHMENTS: self._window.attachments_view,
        }
        view = views.get(self._window.sidebar.visible_view)
        return view is not None and view.unselect_all()

    def _add_delete_key(self) -> None:
        """Add the keys without Control: Delete, F2, the Menu key (or Shift+F10), and H and U.

        Delete deletes what is selected in the panel; F2 renames a bookmark or an attachment and the Menu key opens the
        menu of what is selected in the panel; H and U mark text. They are handled after the focused widget, so that
        they still delete or type while typing in a field.
        """
        controller = Gtk.ShortcutController(propagation_phase=Gtk.PropagationPhase.BUBBLE)
        for trigger, callback in (
            ("Delete", self._on_delete_key),
            ("F2", self._on_rename_key),
            ("Menu|<Shift>F10", self._on_menu_key),
            ("h", lambda _widget, _arguments: self._on_marking_key(Tool.HIGHLIGHT)),
            ("u", lambda _widget, _arguments: self._on_marking_key(Tool.UNDERLINE)),
        ):
            controller.add_shortcut(
                Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string(trigger), action=Gtk.CallbackAction.new(callback))
            )
        self._window.add_controller(controller)

    def _on_marking_key(self, tool: Tool) -> bool:
        """H or U: mark the text selected, or choose the tool; never while a dialogue is open."""
        if self._window.get_visible_dialog() is not None or self._window.document is None:
            return False
        return self._window.annotating.mark_or_choose(tool)

    def _on_delete_key(self, _widget: Gtk.Widget, _arguments: GLib.Variant | None) -> bool:
        """Delete acts on the view of the panel shown, and never while a dialogue is open."""
        if self._window.get_visible_dialog() is not None:
            return False
        deleters = {
            sidebar_views.PAGES: self._delete_pages_with_key,
            sidebar_views.BOOKMARKS: self._delete_selected_bookmarks,
            sidebar_views.ANNOTATIONS: self._delete_selected_annotations,
            sidebar_views.ATTACHMENTS: self._window.attachment_editing.delete_selected,
        }
        delete = deleters.get(self._window.sidebar.visible_view)
        return delete is not None and delete()

    def _delete_pages_with_key(self) -> bool:
        action = self._window.lookup_action("delete-pages")
        if action is None or not action.get_enabled():
            return False
        action.activate(None)
        return True

    def _delete_selected_bookmarks(self) -> bool:
        if not self._window.bookmark_editing.can_delete():
            return False
        self._window.bookmark_editing.delete_selected()
        return True

    def _delete_selected_annotations(self) -> bool:
        selected = self._window.annotations_view.selected_annotations()
        if not selected or self._window.document is None or not self._window.document.permissions.annotate:
            return False
        self._window.annotation_editing.delete(selected)
        return True

    def _on_menu_key(self, _widget: Gtk.Widget, _arguments: GLib.Variant | None) -> bool:
        """The Menu key, or Shift+F10, opens the menu of what is selected in the view of the panel shown.

        As Delete, wherever the focus is: a click on a thumbnail or a bookmark leaves it in the document.
        """
        if self._window.get_visible_dialog() is not None or not self._window.split_view.get_show_sidebar():
            return False
        if self._window.sidebar.visible_view == sidebar_views.PAGES:
            return self._window.pages_view.open_menu()
        if self._window.sidebar.visible_view == sidebar_views.BOOKMARKS:
            return self._window.bookmarks_view.open_menu()
        if self._window.sidebar.visible_view == sidebar_views.ANNOTATIONS:
            return self._window.annotations_view.open_menu()
        if self._window.sidebar.visible_view == sidebar_views.ATTACHMENTS:
            return self._window.attachments_view.open_menu()
        return False

    def _on_rename_key(self, _widget: Gtk.Widget, _arguments: GLib.Variant | None) -> bool:
        """F2 renames the bookmark or the attachment selected in the view shown, and never while a dialogue is open.

        In Annotations, the file of a file attachment selected alone.
        """
        if self._window.get_visible_dialog() is not None or not self._window.split_view.get_show_sidebar():
            return False
        if self._window.sidebar.visible_view == sidebar_views.ATTACHMENTS:
            return self._window.attachment_editing.rename_selected()
        if self._window.sidebar.visible_view == sidebar_views.ANNOTATIONS:
            selected = self._window.annotations_view.selected_annotations()
            return len(selected) == 1 and self._window.attachment_editing.rename_on_page(selected[0])
        action = self._window.lookup_action("rename-bookmark")
        if self._window.sidebar.visible_view != sidebar_views.BOOKMARKS or action is None or not action.get_enabled():
            return False
        action.activate(None)
        return True
