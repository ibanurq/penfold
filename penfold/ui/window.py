"""The main window: the welcome page, or a PDF with its header and zoom buttons."""

import logging
import threading
from collections.abc import Callable
from gettext import gettext as _
from gettext import ngettext
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

from penfold import config
from penfold.document.annotations import Annotation
from penfold.document.commands.pages import AddPages, DeletePages, MovePages, RotatePages
from penfold.document.document import OpenDocument
from penfold.document.history import Change, Command
from penfold.document.initial_view import InitialView
from penfold.document.pages import PaperSize
from penfold.document.saving import SavePlan, save
from penfold.errors import AssemblyNotAllowedError, DocumentOpenError, PasswordRequiredError, PenfoldError, SaveError
from penfold.rendering.renderer import Renderer, measure
from penfold.rendering.text_search import ContextReader
from penfold.ui.annotating import Annotating
from penfold.ui.annotation_editing import AnnotationEditing
from penfold.ui.annotation_icons import only_downloaded, shown_file
from penfold.ui.annotation_toolbar import (
    BAR_MARGIN,
    HIDDEN_TOOLS_KEY,
    ZOOM_LIFT_GAP,
    AnnotationToolbar,
    Tool,
    bar_position,
    fits_beside_zoom_buttons,
    hidden_tools,
)
from penfold.ui.attachment_editing import AttachmentEditing
from penfold.ui.bookmark_editing import BookmarkEditing

# The template uses these widgets by name: importing them also registers their types with GTK.
from penfold.ui.dialogs.add_pages_dialog import PagesToAdd, PenfoldAddPagesDialog
from penfold.ui.dialogs.extract_pages_dialog import PagesToExtract, PenfoldExtractPagesDialog
from penfold.ui.dialogs.merge_dialog import PdfsToMerge, PenfoldMergeDialog
from penfold.ui.dialogs.password_question import password_question
from penfold.ui.dialogs.print_dialog import PenfoldPrintDialog
from penfold.ui.dialogs.properties_dialog import PenfoldPropertiesDialog
from penfold.ui.dialogs.protection_dialog import PenfoldProtectionDialog
from penfold.ui.dialogs.save_as_dialog import PenfoldSaveAsDialog
from penfold.ui.dialogs.signature_dialog import PenfoldSignatureDialog
from penfold.ui.document_header import UNSAVED_MARK, PenfoldDocumentHeader
from penfold.ui.document_view import DocumentView, LayoutTicks, ReadingPosition, Start
from penfold.ui.extraction import PageExtraction
from penfold.ui.file_dialogs import pdf_file_dialog
from penfold.ui.menus import attach_main_menu
from penfold.ui.preferences_dialog import (
    AUTHOR_NAME_KEY,
    OPEN_IN_NEW_WINDOWS_KEY,
    REMEMBER_POSITION_KEY,
    RESPECT_INITIAL_VIEW_KEY,
    RESPECT_PERMISSIONS_KEY,
    SHOW_ANNOTATION_BAR_KEY,
)
from penfold.ui.printing import DocumentPrinting
from penfold.ui.recent_documents import recent_documents
from penfold.ui.recent_list import RecentPopover
from penfold.ui.respected_view import NO_PANEL, requested_destination, requested_layout, requested_panel
from penfold.ui.sidebar import sidebar as sidebar_views
from penfold.ui.sidebar.annotations_view import AnnotationsView
from penfold.ui.sidebar.attachments_view import AttachmentsView
from penfold.ui.sidebar.bookmarks_view import BookmarksView
from penfold.ui.sidebar.pages_view import PagesView
from penfold.ui.sidebar.search_view import SearchView
from penfold.ui.sidebar.sidebar import PenfoldSidebar, clamp_width
from penfold.ui.sidebar.signatures_view import SignaturesView
from penfold.ui.slideshow import Slideshow
from penfold.ui.text_recognizing import TextRecognizing
from penfold.ui.welcome_page import PenfoldWelcomePage  # noqa: F401
from penfold.ui.zoom_controls import PenfoldZoomControls

logger = logging.getLogger(__name__)

WELCOME_SIZE = (620, 600)
# The layout, three ticks of the document menu, and how each starts in a new window.
LAYOUT_ACTIONS = {"continuous": True, "two-pages": False, "first-page-alone": False}
# Room the document keeps beside the panel, besides what its header needs.
DOCUMENT_ROOM = 160
# How long the panel waits, at most, for a growing window to make room for it.
SIDEBAR_WAIT_MICROSECONDS = 500_000
# Bringing another window forward: how long to wait for this one to have the focus back (after a file chooser), and
# then for the other one to have it, before offering a button that brings it.
FOCUS_WAIT_MS = 1000
FORWARD_CHECK_MS = 500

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
# Saving and printing: on while not saving; saving over the file, unless the PDF is signed; printing, if it allows it.
SAVE_ACTIONS = {
    "save": ["<Control>s"],
    "save-as": ["<Shift><Control>s"],
    "print": [],
}
# Answers to the question about unsaved changes.
RESPONSE_CANCEL = "cancel"
RESPONSE_DISCARD = "discard"
RESPONSE_SAVE = "save"
QUARTER_TURN = 90
HALF_TURN = 180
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
    document_overlay: Gtk.Overlay = Gtk.Template.Child()

    def __init__(self, application: Gtk.Application) -> None:
        """Create a window of the application, showing the welcome page."""
        super().__init__(application=application)
        self.document: OpenDocument | None = None
        self.renderer: Renderer | None = None
        self._saving = False
        self._close_confirmed = False
        self._edit_toast: tuple[Adw.Toast, Command] | None = None
        # Recognizing text, from its dialogue to the edit at the end; it stops if the document is closed meanwhile.
        self._text_recognizing: TextRecognizing | None = None
        # Whether Find showed the hidden panel, so that Esc hides it again.
        self._find_showed_sidebar = False
        self._settings = Gio.Settings(schema_id=config.APP_ID)
        self._history = recent_documents(self._settings)
        self._settings.connect(f"changed::{RESPECT_PERMISSIONS_KEY}", self._on_respect_permissions_changed)
        self.slideshow = Slideshow(self, self.document_view, self._show_around_pages)
        # Whether the panel and the annotation bar were shown before the slides hid them.
        self._shown_around = (True, False)
        # The layout the reader chose last, for the documents that do not impose theirs ("Respect Initial View").
        continuous, two_pages, first_alone = LAYOUT_ACTIONS.values()
        self._reader_layout: LayoutTicks = (continuous, two_pages, first_alone)
        # Whether the window is named after the title of the document shown, as it asked when it was opened.
        self._named_after_title = False
        attach_main_menu(self.welcome_menu_button)
        self._set_up_recent_documents()
        self._add_actions()
        self.document_view.connect("current-page-changed", self._on_current_page_changed)
        self.document_view.connect("zoom-changed", self._on_zoom_changed)
        self.document_view.connect("viewport-changed", self._on_viewport_changed)
        self.document_header.page_entry.connect("page-chosen", self._on_page_chosen)
        drop_target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop_target.connect("drop", self._on_drop)
        self.add_controller(drop_target)
        self.connect("close-request", self._on_close_request)
        self._set_up_sidebar()

    @property
    def is_empty(self) -> bool:
        """Whether the window shows no document (a PDF from the desktop opens in an empty window)."""
        return self.document is None

    def shows(self, path: Path) -> bool:
        """Whether the window shows this PDF, reached by this path or by any other (a link to it); never a new one."""
        document = self.document
        return document is not None and not document.is_new and same_file(document.path, path)

    # Actions.

    def _add_actions(self) -> None:
        close = Gio.SimpleAction(name="close")
        close.connect("activate", lambda _action, _parameter: self.close())
        self.add_action(close)
        # Its tick follows the window, also when the desktop takes it out of full screen.
        self.add_action(Gio.PropertyAction.new("full-screen", self, "fullscreened"))
        handlers = {
            "zoom-in": self.document_view.zoom_in,
            "zoom-out": self.document_view.zoom_out,
            "fit-width": self.document_view.fit_width,
            "fit-page": self.document_view.fit_page,
            "next-page": self.document_view.page_down,
            "previous-page": self.document_view.page_up,
            "first-page": self.document_view.first_page,
            "last-page": self.document_view.last_page,
            "focus-page-entry": self.document_header.page_entry.focus,
            "find": self.open_find,
            "find-next": lambda: self._find_step(1),
            "find-previous": lambda: self._find_step(-1),
            "print-shortcut": self._print_shortcut,
            "slideshow": self.slideshow.start,
            "protection": self._show_protection,
            "properties": self._show_properties,
        }
        for name, handler in handlers.items():
            action = Gio.SimpleAction(name=name, enabled=False)
            action.connect("activate", self._on_document_action, name, handler)
            self.add_action(action)
        editing: dict[str, Callable[[], object]] = {
            "undo": lambda: self._undo_or_redo(redo=False),
            "redo": lambda: self._undo_or_redo(redo=True),
            "rotate-pages-left": lambda: self._rotate_selected_pages(-QUARTER_TURN),
            "rotate-pages-right": lambda: self._rotate_selected_pages(QUARTER_TURN),
            "rotate-pages-180": lambda: self._rotate_selected_pages(HALF_TURN),
            "delete-pages": self._delete_selected_pages,
            "add-pages": self._open_add_pages_dialog,
            "extract-pages": self._open_extract_pages_dialog,
            "recognize-text": lambda: self._open_recognize_text_dialog(selected=False),
            "recognize-pages-text": lambda: self._open_recognize_text_dialog(selected=True),
            "save": self.save,
            "save-as": self.save_as,
            "print": self._open_print_dialog,
        }
        for name, edit in editing.items():
            action = Gio.SimpleAction(name=name, enabled=False)
            action.connect("activate", self._on_editing_action, name, edit)
            self.add_action(action)
        self._add_delete_key()
        for name, state in LAYOUT_ACTIONS.items():
            # Without a parameter, activating it toggles its state.
            layout = Gio.SimpleAction.new_stateful(name, None, GLib.Variant.new_boolean(state))
            layout.set_enabled(False)
            layout.connect("change-state", self._on_layout_changed)
            self.add_action(layout)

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

    def _enable_action(self, name: str, enabled: bool) -> None:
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
            self._enable_action(name, enabled)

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
        self.add_controller(controller)

    def _on_marking_key(self, tool: Tool) -> bool:
        """H or U: mark the text selected, or choose the tool; never while a dialogue is open."""
        if self.get_visible_dialog() is not None or self.document is None:
            return False
        return self.annotating.mark_or_choose(tool)

    def _on_delete_key(self, _widget: Gtk.Widget, _arguments: GLib.Variant | None) -> bool:
        """Delete acts on the view of the panel shown, and never while a dialogue is open."""
        if self.get_visible_dialog() is not None:
            return False
        deleters = {
            sidebar_views.PAGES: self._delete_pages_with_key,
            sidebar_views.BOOKMARKS: self._delete_selected_bookmarks,
            sidebar_views.ANNOTATIONS: self._delete_selected_annotations,
            sidebar_views.ATTACHMENTS: self.attachment_editing.delete_selected,
        }
        delete = deleters.get(self.sidebar.visible_view)
        return delete is not None and delete()

    def _delete_pages_with_key(self) -> bool:
        action = self.lookup_action("delete-pages")
        if action is None or not action.get_enabled():
            return False
        action.activate(None)
        return True

    def _delete_selected_bookmarks(self) -> bool:
        if not self.bookmark_editing.can_delete():
            return False
        self.bookmark_editing.delete_selected()
        return True

    def _delete_selected_annotations(self) -> bool:
        selected = self.annotations_view.selected_annotations()
        if not selected or self.document is None or not self.document.permissions.annotate:
            return False
        self.annotation_editing.delete(selected)
        return True

    def _on_menu_key(self, _widget: Gtk.Widget, _arguments: GLib.Variant | None) -> bool:
        """The Menu key, or Shift+F10, opens the menu of what is selected in the view of the panel shown.

        As Delete, wherever the focus is: a click on a thumbnail or a bookmark leaves it in the document.
        """
        if self.get_visible_dialog() is not None or not self.split_view.get_show_sidebar():
            return False
        if self.sidebar.visible_view == sidebar_views.PAGES:
            return self.pages_view.open_menu()
        if self.sidebar.visible_view == sidebar_views.BOOKMARKS:
            return self.bookmarks_view.open_menu()
        if self.sidebar.visible_view == sidebar_views.ANNOTATIONS:
            return self.annotations_view.open_menu()
        if self.sidebar.visible_view == sidebar_views.ATTACHMENTS:
            return self.attachments_view.open_menu()
        return False

    def _on_rename_key(self, _widget: Gtk.Widget, _arguments: GLib.Variant | None) -> bool:
        """F2 renames the bookmark or the attachment selected in the view shown, and never while a dialogue is open.

        In Annotations, the file of a file attachment selected alone.
        """
        if self.get_visible_dialog() is not None or not self.split_view.get_show_sidebar():
            return False
        if self.sidebar.visible_view == sidebar_views.ATTACHMENTS:
            return self.attachment_editing.rename_selected()
        if self.sidebar.visible_view == sidebar_views.ANNOTATIONS:
            selected = self.annotations_view.selected_annotations()
            return len(selected) == 1 and self.attachment_editing.rename_on_page(selected[0])
        action = self.lookup_action("rename-bookmark")
        if self.sidebar.visible_view != sidebar_views.BOOKMARKS or action is None or not action.get_enabled():
            return False
        action.activate(None)
        return True

    def _update_page_actions(self) -> None:
        """Turning needs pages selected; deleting, too, and never all of them.

        A PDF that does not allow assembling it has all of them off. A signed PDF too, but for extracting. Recognizing
        text changes the content of the pages: a PDF that does not allow it (and a signed one) has it off; from the
        thumbnails, it needs pages selected.
        """
        document = self.document
        assemble = document is not None and document.permissions.assemble
        selected = len(self.pages_view.selected_pages()) if assemble else 0
        page_count = document.page_count if document is not None else 0
        modify = document is not None and document.permissions.modify
        for name, enabled in (
            ("rotate-pages-left", selected > 0),
            ("rotate-pages-right", selected > 0),
            ("rotate-pages-180", selected > 0),
            ("delete-pages", 0 < selected < page_count),
            ("add-pages", assemble),
            ("extract-pages", document is not None and document.can_extract),
            ("recognize-text", modify),
            ("recognize-pages-text", modify and bool(self.pages_view.selected_pages())),
        ):
            self._enable_action(name, enabled)

    def _rotate_selected_pages(self, degrees: int) -> None:
        if self.document is not None:
            self.document.execute(RotatePages(self.document, self.pages_view.selected_pages(), degrees))

    def _on_move_requested(self, _view: PagesView, positions: list[int], before: int) -> None:
        """Move dragged thumbnails; dropping them where they already are changes nothing."""
        if self.document is None or not self.document.permissions.assemble:
            return
        command = MovePages(self.document, positions, before)
        if command.moves_anything:
            self.document.execute(command)

    def _delete_selected_pages(self) -> None:
        """Delete the selected pages at once, with a notice to undo it."""
        document = self.document
        if document is None:
            return
        command = DeletePages(document, self.pages_view.selected_pages())
        had_focus = self.pages_view.has_focus_within
        document.execute(command)
        if had_focus:
            # GTK would give the focus to the first thumbnail, scrolling up to it: keep it where the pages were.
            self.pages_view.focus_page(min(*command.positions, document.page_count - 1))
        count = len(command.positions)
        self._show_undo_toast(ngettext("Page deleted", "{count} pages deleted", count).format(count=count), command)

    def _open_add_pages_dialog(self) -> None:
        """Ask what pages to add and where."""
        if self.document is None:
            return
        document = self.document
        dialog = PenfoldAddPagesDialog(
            document.page_count,
            self.document_view.current_page,
            self.pages_view.selected_pages(),
            document.page_label if document.has_page_labels else None,
        )
        dialog.connect("add-requested", lambda _dialog, choice: self.add_pages(choice))
        dialog.present(self)

    def add_pages(self, choice: PagesToAdd) -> None:
        """Add the pages chosen in the dialogue and go to the first of them; say so, or why they cannot be added."""
        document = self.document
        if document is None:
            return
        source = choice.source
        try:
            added = (
                document.add_blank_page(source)
                if isinstance(source, PaperSize)
                else document.add_source(source, choice.password, check=measure)
            )
        except AssemblyNotAllowedError:
            message = _("The user access permissions of “{name}” do not allow adding its pages")
            self._show_message(message.format(name=source.name))
            return
        except DocumentOpenError:
            self._show_message(_("Could not open “{name}”").format(name=source.name))
            return
        command = AddPages(document, added, choice.position)
        document.execute(command)
        self.document_view.go_to(choice.position)
        count = len(added.pages)
        if isinstance(source, PaperSize):
            message = _("Blank page added")
        else:
            message = ngettext("{count} page added", "{count} pages added", count)
        self._show_edit_toast(Adw.Toast(title=message.format(count=count)), command)

    def _open_extract_pages_dialog(self) -> None:
        """Ask which pages to extract and how, starting with the selected ones."""
        if self.document is None:
            return
        dialog = PenfoldExtractPagesDialog(
            self.document.page_count,
            self.pages_view.selected_pages(),
            has_page_labels=self.document.has_page_labels,
            may_delete=self.document.permissions.assemble,
        )
        dialog.connect("extract-requested", lambda _dialog, request: self.extract_pages(request))
        dialog.present(self)

    def _open_recognize_text_dialog(self, *, selected: bool) -> None:
        """Ask which pages to recognize: from the thumbnails, the selected ones; from the document menu, all."""
        if self.document is None:
            return
        self._text_recognizing = TextRecognizing(self, self.document, self._show_message, self._show_toast)
        self._text_recognizing.open_dialog(self.pages_view.selected_pages() if selected else None)

    def extract_pages(self, request: PagesToExtract) -> None:
        """Extract the pages chosen into a folder; then say so, and delete them if asked, with Undo."""
        document = self.document
        if document is None:
            return
        # The pages to delete after, by source index: the document may change while the files are written.
        sources = [document.pages[position].source_index for position in request.positions]

        def finished(extracted: bool) -> None:
            if extracted and document is self.document:
                self._after_extracting(document, request, sources)

        PageExtraction(self, document, request, finished).start()

    def _after_extracting(self, document: OpenDocument, request: PagesToExtract, sources: list[int]) -> None:
        count = len(request.positions)
        if request.separate:
            message = ngettext(
                "{count} page extracted into its own file", "{count} pages extracted, one file each", count
            )
        else:
            message = ngettext("{count} page extracted", "{count} pages extracted", count)
        positions = [position for source in sources if (position := document.page_position(source)) is not None]
        if not request.delete_after or not positions or len(positions) == document.page_count:
            self.toast_overlay.add_toast(Adw.Toast(title=message.format(count=count)))
            return
        command = DeletePages(document, positions)
        document.execute(command)
        deleted = ngettext("{count} page extracted and deleted", "{count} pages extracted and deleted", count)
        self._show_undo_toast(deleted.format(count=count), command)

    def _show_toast(self, title: str, command: Command | None, overlay: Adw.ToastOverlay | None = None) -> None:
        """Show a notice, with Undo if it is about an edit, in the window or in an overlay of a dialogue over it."""
        if command is not None:
            self._show_undo_toast(title, command, overlay)
        else:
            (overlay or self.toast_overlay).add_toast(Adw.Toast(title=title))

    def _show_undo_toast(self, title: str, command: Command, overlay: Adw.ToastOverlay | None = None) -> None:
        """Show a notice with Undo for an edit, in the window or in an overlay of a dialogue over it."""
        toast = Adw.Toast(title=title, button_label=_("_Undo"))

        def undo(_toast: Adw.Toast) -> None:
            if self.document is not None and self.document.last_edit is command:
                self.document.undo()

        toast.connect("button-clicked", undo)
        self._show_edit_toast(toast, command, overlay)

    def _show_edit_toast(self, toast: Adw.Toast, command: Command, overlay: Adw.ToastOverlay | None = None) -> None:
        """Show a notice about an edit, in the window or in an overlay; it goes once the edit is no longer the last."""

        def forget(dismissed: Adw.Toast) -> None:
            if self._edit_toast is not None and self._edit_toast[0] is dismissed:
                self._edit_toast = None

        toast.connect("dismissed", forget)
        self._edit_toast = (toast, command)
        (overlay or self.toast_overlay).add_toast(toast)

    def _dismiss_stale_edit_toast(self) -> None:
        """Take away the notice about an edit once that edit was undone or another one came after it."""
        if self._edit_toast is None:
            return
        toast, command = self._edit_toast
        if self.document is None or self.document.last_edit is not command:
            self._edit_toast = None
            toast.dismiss()

    # Saving.

    def save(self, then: Callable[[bool], object] | None = None) -> None:
        """Save over the document's file, in the background; then says whether it was saved.

        A new document (merged) has no file yet: it is saved as Save As does.
        """
        if self.document is not None and self.document.is_new:
            self.save_as(then)
        elif self.document is not None:
            self._write(self.document.save_plan(), then)

    def save_as(self, then: Callable[[bool], object] | None = None) -> None:
        """Choose a file and save the document there; it becomes the document's file.

        Asked by the user (without then) for a document with a form, it first asks whether to flatten it, if the PDF
        allows changing its content.
        """
        if self.document is None:
            return
        if then is None and self.document.form_fields and self.document.permissions.modify:
            dialog = PenfoldSaveAsDialog()
            dialog.connect("continue-requested", lambda _dialog, flatten: self._choose_target(None, flatten=flatten))
            dialog.present(self)
        else:
            self._choose_target(then, flatten=False)

    def _choose_target(self, then: Callable[[bool], object] | None, *, flatten: bool) -> None:
        """Choose where to save; a flattened copy is proposed as "name_flattened.pdf"."""
        if self.document is None:
            return
        path = self.document.path
        if flatten:
            path = path.with_name(path.stem + _("_flattened.pdf"))
        dialog = pdf_file_dialog(_("Save As"), Gio.File.new_for_path(str(path)))
        dialog.save(self, None, self._on_save_as_chosen, (then, flatten))

    def _on_save_as_chosen(
        self,
        dialog: Gtk.FileDialog,
        result: Gio.AsyncResult,
        request: tuple[Callable[[bool], object] | None, bool],
    ) -> None:
        then, flatten = request
        try:
            file = dialog.save_finish(result)
        except GLib.Error:
            file = None  # Cancelled.
        path = file.get_path() if file is not None else None
        if self.document is None or path is None:
            if then is not None:
                then(False)
            return
        self._write(self.document.save_plan(Path(path), flatten=flatten), then)

    def _print_shortcut(self) -> None:
        """Ctrl+P prints; in a PDF that does not allow it, where Print is greyed out, it says so."""
        if self.document is not None and not self.document.permissions.print:
            self.toast_overlay.add_toast(Adw.Toast(title=_("This PDF does not allow printing")))
        else:
            self.activate_action("win.print", None)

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

    def _open_print_dialog(self) -> None:
        """Ask which annotations to print, then print with the system's dialogue.

        Without any annotation there is nothing to ask: the system's dialogue opens at once.
        """
        document = self.document
        if document is None:
            return
        printing = DocumentPrinting(self, document, self._show_message)
        if not document.annotations:
            printing.start(frozenset())
            return
        dialog = PenfoldPrintDialog()
        dialog.connect("print-requested", lambda _dialog, left_out: printing.start(left_out))
        dialog.present(self)

    def _write(self, plan: SavePlan, then: Callable[[bool], object] | None) -> None:
        """Write a plan in a worker thread, keeping the window responsive; report how it went in the main thread."""
        document = self.document
        self._saving = True
        self._update_save_actions()

        def work() -> None:
            try:
                failed = save(plan)
            except SaveError:
                logger.exception("Could not save %s", plan.target)
                GLib.idle_add(finish, False, 0)
            else:
                GLib.idle_add(finish, True, failed)

        def finish(saved: bool, failed_fields: int) -> bool:
            self._saving = False
            if failed_fields:
                # A field that fails does not stop the save, but the reader must know.
                message = ngettext(
                    "The value of {count} form field could not be saved",
                    "The values of {count} form fields could not be saved",
                    failed_fields,
                )
                self.toast_overlay.add_toast(Adw.Toast(title=message.format(count=failed_fields)))
            if document is not None and document is self.document:
                if saved and plan.flatten:
                    # An exported copy: the document keeps its file and its changes.
                    message = _("Flattened copy saved as “{name}”").format(name=plan.target.name)
                    self.toast_overlay.add_toast(Adw.Toast(title=message))
                elif saved:
                    document.mark_saved(plan)
                else:
                    self._show_message(_("Could not save “{name}”").format(name=plan.target.name))
            self._update_save_actions()
            if then is not None:
                then(saved)
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, name="penfold-save", daemon=True).start()

    def _update_save_actions(self) -> None:
        """Save while not saving; a PDF with permissions too, keeping them. Print only if the PDF allows it.

        A signed PDF is never saved over (it has no changes to save, and saving would break its signatures).
        """
        document = self.document
        enabled = document is not None and not self._saving
        for name, allowed in (
            ("save", document is not None and not document.signed),
            ("save-as", True),
            ("print", document is not None and document.permissions.print),
        ):
            self._enable_action(name, enabled and allowed)

    def _show_title(self) -> None:
        """The document's title and file name in the header, and in the window's title, with "• " for changes."""
        document = self.document
        if document is None:
            self.set_title("Penfold")
            return
        self.document_header.show_document(document)
        mark = UNSAVED_MARK if document.is_modified else ""
        name = document.title if self._named_after_title and document.title else document.file_name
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
        self._enable_action("continuous", enabled)
        self._enable_action("two-pages", enabled)
        self._enable_action("first-page-alone", enabled and self._layout_tick("two-pages"))

    def _set_document_actions_enabled(self, enabled: bool) -> None:
        for name in DOCUMENT_ACTIONS:
            self._enable_action(name, enabled)
        self._show_signed()
        self._update_layout_actions()
        self._update_zoom_actions()
        self._update_edit_actions()
        self._update_page_actions()
        self.bookmark_editing.update_actions()
        self.annotating.update_actions()
        self._update_save_actions()

    def _show_signed(self) -> None:
        """A signed PDF says so on top, as soon as it opens, and has its protection greyed out: nothing may change it.

        The other tools that change it follow its permissions (OpenDocument.permissions).
        """
        signed = self.document is not None and self.document.signed
        self.signatures_banner.set_revealed(signed)
        if signed:
            self._enable_action("protection", False)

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
            self._enable_action(name, enabled)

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
        """F9 shows or hides the panel; its width is remembered; the main menu ☰ follows it."""
        self.add_action(Gio.PropertyAction.new("show-sidebar", self.split_view, "show-sidebar"))
        self.split_view.bind_property(
            "show-sidebar",
            self.document_header.main_menu_button,
            "visible",
            GObject.BindingFlags.SYNC_CREATE | GObject.BindingFlags.INVERT_BOOLEAN,
        )
        # Before the panel's width, which leaves room for it.
        self.annotation_toolbar = AnnotationToolbar(self._choose_hidden_tools)
        self.annotation_toolbar.show_tools(self._hidden_tools())
        self.document_overlay.add_overlay(self.annotation_toolbar)
        self.document_overlay.connect("get-child-position", self._place_overlay_child)
        self.annotation_toolbar.connect("notify::visible", self._on_annotation_toolbar_shown)
        self._chosen_sidebar_width = clamp_width(self._settings.get_int("sidebar-width"))
        self._fit_sidebar_width()
        # The window's new width is known as soon as it is asked for (default-width); maximized and full-screen
        # windows get theirs from the screen, once they are laid out.
        self.connect("notify::default-width", lambda _window, _property: self._fit_sidebar_width())
        for size_property in ("notify::maximized", "notify::fullscreened"):
            self.connect(size_property, lambda _window, _property: GLib.idle_add(self._fit_sidebar_width))
        self.sidebar.connect("resize-started", lambda _sidebar: self.document_view.defer_fit(True))
        self.sidebar.connect("resized", self._on_sidebar_resized)
        self.sidebar.connect("resize-finished", self._on_sidebar_resize_finished)
        self.pages_view = PagesView()
        self.pages_view.connect("page-activated", lambda _view, page: self.document_view.go_to(page))
        self.pages_view.selection.connect("selection-changed", lambda *_arguments: self._update_page_actions())
        self.pages_view.connect("move-requested", self._on_move_requested)
        self.sidebar.add_view(sidebar_views.PAGES, self.pages_view)
        self.bookmarks_view = BookmarksView()
        self.bookmarks_view.connect("destination-activated", self._on_destination_activated)
        self.sidebar.add_view(sidebar_views.BOOKMARKS, self.bookmarks_view)
        self.bookmark_editing = BookmarkEditing(
            self, self.bookmarks_view, self.document_view, lambda: self.document, self._show_undo_toast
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
        self.attachments_view = AttachmentsView()
        self.attachment_editing = AttachmentEditing(
            self, self.attachments_view, lambda: self.document, self._show_toast
        )
        self.annotation_editing = AnnotationEditing(
            self,
            self.document_view,
            lambda: self.document,
            self._show_toast,
            lambda: self._settings.get_string(AUTHOR_NAME_KEY),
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
        self._set_up_signatures_view()
        self.search_view = SearchView()
        self.search_view.connect("result-chosen", self._on_result_chosen)
        self.search_view.connect("results-added", self._on_results_added)
        self.search_view.connect("results-cleared", lambda _view: self.document_view.clear_matches())
        self.search_view.connect("close-requested", lambda _view: self.close_find())
        self.sidebar.add_view(sidebar_views.SEARCH, self.search_view)
        self.sidebar.connect("view-changed", self._on_sidebar_view_changed)
        self.split_view.connect("notify::show-sidebar", self._on_sidebar_shown_or_hidden)
        escape = Gtk.EventControllerKey()
        escape.connect("key-pressed", self._on_key_pressed)
        self.add_controller(escape)

    def _on_sidebar_resized(self, _sidebar: PenfoldSidebar, width: int) -> None:
        self._chosen_sidebar_width = min(clamp_width(width), self._widest_sidebar())
        self._fit_sidebar_width()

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
        self._fit_sidebar_width()

    def _widest_sidebar(self) -> int:
        """The widest the panel can be in this window: the document keeps the room its header and the bar need.

        The room for the annotation bar, with a margin at each side as below it, is kept whether it is shown or not:
        showing it does not narrow the panel.
        """
        content = self.split_view.get_content()
        document_minimum = content.measure(Gtk.Orientation.HORIZONTAL, -1)[0] if content is not None else 0
        free = not (self.is_maximized() or self.is_fullscreen())
        window_width = self.get_default_size()[0] if free else self.get_width()
        room = max(document_minimum + DOCUMENT_ROOM, self.annotation_toolbar.natural_width() + 2 * BAR_MARGIN)
        return clamp_width(window_width - room)

    def _fit_sidebar_width(self) -> bool:
        """Give the panel the width chosen, or less if the window is too narrow for it (it is not forgotten)."""
        width = min(self._chosen_sidebar_width, self._widest_sidebar())
        self.split_view.set_min_sidebar_width(width)
        self.split_view.set_max_sidebar_width(width)
        return GLib.SOURCE_REMOVE

    # Find.

    def open_find(self) -> None:
        """Show the panel with Find and put the cursor in its box (Ctrl+F)."""
        sidebar_hidden = not self.split_view.get_show_sidebar()
        self.split_view.set_show_sidebar(True)
        self.sidebar.show_view(sidebar_views.SEARCH)
        if sidebar_hidden:
            self._find_showed_sidebar = True
        self.search_view.focus()

    def close_find(self) -> None:
        """Go back to the view Find covered (Esc) and to the document; hide the panel again if Find showed it."""
        hide_sidebar = self._find_showed_sidebar
        self.sidebar.close_search()
        if hide_sidebar:
            self.split_view.set_show_sidebar(False)
        self.document_view.grab_focus()

    def _find_step(self, direction: int) -> None:
        """Ctrl+G and Shift+Ctrl+G: the next or previous match; they open Find if it is closed."""
        if self.sidebar.visible_view != sidebar_views.SEARCH or not self.split_view.get_show_sidebar():
            self.open_find()
            return
        self.search_view.current_page = self.document_view.current_page
        if direction > 0:
            self.search_view.next_result()
        else:
            self.search_view.previous_result()

    def _on_result_chosen(self, view: SearchView, index: int) -> None:
        result = view.result_list[index]
        self.document_view.go_to(result.page, result.top)
        self.document_view.set_current_match(result)

    def _on_results_added(self, view: SearchView) -> None:
        if self.sidebar.visible_view == sidebar_views.SEARCH:
            self.document_view.add_matches(view.last_added)

    def _on_sidebar_shown_or_hidden(self, split_view: Adw.OverlaySplitView, _property: GObject.ParamSpec) -> None:
        """Once the panel is hidden, Find no longer holds it open: if it is shown again by hand, Esc leaves it."""
        if not split_view.get_show_sidebar():
            self._find_showed_sidebar = False

    def _on_sidebar_view_changed(self, sidebar: PenfoldSidebar) -> None:
        """Matches are highlighted while Find is shown; another view chosen keeps the panel open."""
        if sidebar.visible_view != sidebar_views.SEARCH:
            self._find_showed_sidebar = False
        self.document_view.clear_matches()
        if sidebar.visible_view == sidebar_views.SEARCH:
            self.search_view.current_page = self.document_view.current_page
            self.search_view.focus()
            self.document_view.add_matches(self.search_view.result_list)
            current = self.search_view.current
            if 0 <= current < len(self.search_view.result_list):
                self.document_view.set_current_match(self.search_view.result_list[current])

    def _on_key_pressed(
        self, _controller: Gtk.EventControllerKey, keyval: int, _keycode: int, _state: Gdk.ModifierType
    ) -> bool:
        """Esc, when nothing in the window used the key before (a menu, a dialogue…), does the first that applies.

        It closes Find, or else clears the selection of the panel view shown, or else goes back to the tool Select Text
        (from the image tool, to the tool chosen before), or else leaves full screen.
        """
        if keyval != Gdk.KEY_Escape:
            return False
        if self.sidebar.visible_view == sidebar_views.SEARCH:
            self.close_find()
            return True
        if self._unselect_panel_view():
            return True
        if self.annotating.tool is not Tool.SELECT:
            self.annotating.leave_tool()
            return True
        if self.is_fullscreen():
            self.unfullscreen()
            return True
        return False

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

    def _unselect_panel_view(self) -> bool:
        """Clear the selection of the view of the panel shown, if it has one; return whether anything was selected."""
        if not self.split_view.get_show_sidebar():
            return False
        views: dict[str, PagesView | BookmarksView | AnnotationsView | AttachmentsView] = {
            sidebar_views.PAGES: self.pages_view,
            sidebar_views.BOOKMARKS: self.bookmarks_view,
            sidebar_views.ANNOTATIONS: self.annotations_view,
            sidebar_views.ATTACHMENTS: self.attachments_view,
        }
        view = views.get(self.sidebar.visible_view)
        return view is not None and view.unselect_all()

    def _on_sidebar_resize_finished(self, _sidebar: PenfoldSidebar) -> None:
        """The zoom is fitted once, when the border is released, not while dragging."""
        self.document_view.defer_fit(False)
        self._settings.set_int("sidebar-width", self._chosen_sidebar_width)

    # Opening.

    def open_file(self, path: Path) -> bool:
        """Show a PDF in this window and return True; if it cannot be opened, say so and keep what was shown.

        A PDF that needs a password is shown once it is typed: False until then.
        """
        return self._open(path, self._show_document)

    @property
    def opens_in_new_windows(self) -> bool:
        """Whether a PDF chosen here opens in a new window: with a document shown, if Preferences say so."""
        return self.document is not None and self._settings.get_boolean(OPEN_IN_NEW_WINDOWS_KEY)

    def _open_in_new_window(self, path: Path) -> None:
        """Open a PDF in a new window, created only once it is open: a password, or why it cannot be opened, here."""
        self._open(path, self._show_in_new_window)

    def _open(self, path: Path, show: Callable[[OpenDocument], bool]) -> bool:
        try:
            document = OpenDocument.open(path)
        except PasswordRequiredError:
            self._ask_password(path, show)
            return False
        except DocumentOpenError as error:
            self._cannot_open(path, error)
            return False
        return show(document)

    def _show_in_new_window(self, document: OpenDocument) -> bool:
        application = self.get_application()
        assert application is not None
        window = PenfoldWindow(application)
        window.present()
        if window._show_document(document, quiet=True):
            return True
        window.destroy()
        self._show_message(_("Could not open “{name}”").format(name=document.file_name))
        return False

    def open_last_document(self) -> bool:
        """At start, show the last document shown (the first of the history) and return True.

        If there is none, or it no longer exists or cannot be opened, the welcome page stays, saying nothing. One
        that needs a password asks for it, as when opened by hand (False until it is typed).
        """
        documents = self._history.documents()
        if not documents or not documents[0].is_file():
            return False
        path = documents[0]
        try:
            document = OpenDocument.open(path)
        except PasswordRequiredError:
            self._ask_password(path)
            return False
        except DocumentOpenError:
            logger.info("Could not open the last document, %s", path, exc_info=True)
            return False
        return self._show_document(document, quiet=True)

    def open_recent(self, path: Path) -> None:
        """Open a recent document in this window, asking first about unsaved changes.

        One that no longer exists says so, always in the same words, and goes out of the list.
        """
        if not path.is_file():
            self._history.forget(path)
            self.toast_overlay.add_toast(Adw.Toast(title=_("This document no longer exists or has been moved")))
            return
        self.open_chosen(path)

    def open_chosen(self, path: Path, *, asked: bool = False) -> None:
        """Open a PDF chosen in this window (Recent, Open… or dropped).

        A PDF already open in a window is not opened twice: that window comes to the front, and its own does nothing.
        Otherwise it opens in a new window if Preferences say so and there is a document here (once this window has
        the focus back, so that the new one comes to the front), or else here, asking first about unsaved changes,
        unless it was asked already (asked: Open… asks before the file chooser).
        """
        showing = window_showing(self.get_application(), path)
        if showing is not None:
            self.bring_forward(showing)
        elif self.opens_in_new_windows:
            self._once_active(lambda: self._open_in_new_window(path))
        elif asked:
            self.open_file(path)
        else:
            self.confirm_discard(lambda proceed: proceed and self.open_file(path))

    def bring_forward(self, other: "PenfoldWindow") -> None:
        """Bring another window to the front, as soon as this one has the focus (it may be back from a file chooser).

        GNOME brings a window forward only when asked from the one with the focus, right after something the user did.
        When it does not (a PDF dropped from the file manager, which has the focus), a toast here says so, with a button
        that brings it: a click of the user's own. This window itself is already in front: nothing happens.
        """
        if other is not self:
            self._once_active(lambda: self._present_other(other))

    def _once_active(self, then: Callable[[], object]) -> None:
        """Call then at once if the window has the focus, or else once it has it, or after FOCUS_WAIT_MS without it."""
        if self.is_active():
            then()
            return
        waiting: dict[str, int] = {}

        def go() -> None:
            self.disconnect(waiting["handler"])
            then()

        def on_active(_window: Gtk.Window, _property: GObject.ParamSpec) -> None:
            if self.is_active():
                GLib.source_remove(waiting["timeout"])
                go()

        def on_timeout() -> bool:
            go()
            return GLib.SOURCE_REMOVE

        waiting["handler"] = self.connect("notify::is-active", on_active)
        waiting["timeout"] = GLib.timeout_add(FOCUS_WAIT_MS, on_timeout)

    def _present_other(self, other: "PenfoldWindow") -> None:
        self._show_other(other)
        GLib.timeout_add(FORWARD_CHECK_MS, self._offer_to_show, other)

    def _offer_to_show(self, other: "PenfoldWindow") -> bool:
        if self.get_visible() and other.get_visible() and not other.is_active():
            toast = Adw.Toast(title=_("This document is already open in another window"), button_label=_("_Show"))
            toast.connect("button-clicked", lambda _toast: self._show_other(other))
            self.toast_overlay.add_toast(toast)
        return GLib.SOURCE_REMOVE

    @staticmethod
    def _show_other(other: "PenfoldWindow") -> None:
        if other.get_visible():  # It may have been closed meanwhile.
            other.present()

    def _set_up_recent_documents(self) -> None:
        """The clock of the welcome page and Recent in each main menu ☰ open the drop-down of the recent documents.

        Without any to show, they are grey. They follow the file of the history, which other windows and Preferences
        change too.
        """
        self.recent_popover = self._new_recent_popover()
        self.recent_button.set_popover(self.recent_popover)
        # Recent opens it under the button of the menu chosen, once the menu has closed.
        self.menu_recent_popover = self._new_recent_popover()
        self.menu_recent_popover.connect("closed", lambda _popover: GLib.idle_add(self._take_away_menu_recent))
        self._main_menu_button = self.welcome_menu_button
        for button in (self.welcome_menu_button, self.sidebar.main_menu_button, self.document_header.main_menu_button):
            menu = button.get_popover()
            assert menu is not None
            menu.connect("show", lambda _menu, button=button: setattr(self, "_main_menu_button", button))
        self._recent_action = Gio.SimpleAction(name="recent-documents")
        self._recent_action.connect("activate", lambda _action, _parameter: GLib.idle_add(self._show_menu_recent))
        self.add_action(self._recent_action)
        try:  # Watching a file needs its folder: the history makes it only when it first writes.
            self._history.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            logger.warning("Could not make the folder of the history", exc_info=True)
        monitor = Gio.File.new_for_path(str(self._history.path)).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
        monitor.connect("changed", lambda *_args: self._on_history_changed())
        self._history_monitor = monitor
        self._show_recent_documents()

    def _new_recent_popover(self) -> RecentPopover:
        popover = RecentPopover(self._history, self._recent_shown)
        popover.connect("document-chosen", lambda _popover, path: self.open_recent(Path(path)))
        return popover

    def _show_menu_recent(self) -> bool:
        """Open the drop-down of the recent documents under the main menu ☰ it was chosen in."""
        popover = self.menu_recent_popover
        if popover.get_parent() is not self._main_menu_button:
            if popover.get_parent() is not None:
                popover.unparent()
            popover.set_parent(self._main_menu_button)
        popover.popup()
        return GLib.SOURCE_REMOVE

    def _take_away_menu_recent(self) -> bool:
        """Once closed, the drop-down leaves its button; not if it has been opened again meanwhile."""
        if self.menu_recent_popover.get_parent() is not None and not self.menu_recent_popover.get_visible():
            self.menu_recent_popover.unparent()
        return GLib.SOURCE_REMOVE

    def _recent_shown(self) -> list[Path]:
        """The recent documents to show: all but the one in this window, which is already in sight."""
        shown = self.document.path.absolute() if self.document is not None and not self.document.is_new else None
        return [document for document in self._history.documents() if document != shown]

    def _on_history_changed(self) -> None:
        """Follow the history while the window is open; once it is closed, stop watching it.

        A closed window may live on a while (Python still refers to it), but its menus are no longer to be touched.
        """
        if self.get_application() is None:  # Closed: GTK does not emit "destroy" while Python still refers to it.
            self._history_monitor.cancel()
            return
        self._show_recent_documents()

    def _show_recent_documents(self) -> None:
        available = bool(self._recent_shown())
        self.recent_button.set_sensitive(available)
        self._recent_action.set_enabled(available)

    def _ask_password(self, path: Path, show: Callable[[OpenDocument], bool] | None = None) -> None:
        """Ask for the password of a PDF until it opens, or until Cancel; then show it (by default, in this window)."""
        show = show or self._show_document

        def try_password(password: str) -> bool:
            try:
                document = OpenDocument.open(path, password)
            except PasswordRequiredError:
                return False
            except DocumentOpenError as error:
                self._cannot_open(path, error)
                return True
            show(document)
            return True

        password_question(path.name, try_password).present(self)

    def _cannot_open(self, path: Path, error: DocumentOpenError) -> None:
        logger.warning("Could not open %s (%s)", path, type(error).__name__)
        self._show_message(_("Could not open “{name}”").format(name=path.name))

    def merge_files(self, paths: list[Path]) -> None:
        """Open Merge PDFs, with these files in the list, asking first about unsaved changes."""

        def open_dialog(proceed: bool) -> None:
            if not proceed:
                return
            dialog = PenfoldMergeDialog()
            dialog.add_files(paths)
            dialog.connect("merge-requested", lambda _dialog, request: self.merge(request))
            dialog.present(self)

        self.confirm_discard(open_dialog)

    def merge(self, request: PdfsToMerge) -> None:
        """Show the merged PDFs, unsaved, with its bookmarks in sight; say so, or why they cannot be merged."""
        proposed = request.paths[0].parent / _("merged.pdf")
        try:
            document = OpenDocument.merge(
                request.files,
                proposed,
                bookmark_per_file=request.bookmark_per_file,
                keep_bookmarks=request.keep_bookmarks,
                respect_permissions=self._settings.get_boolean(RESPECT_PERMISSIONS_KEY),
            )
        except PenfoldError as error:
            logger.warning("Could not merge (%s)", type(error).__name__)
            self._show_message(_("Could not merge the PDFs"))
            return
        # Its pages may not be drawable (Poppler counts fewer than pikepdf): its file, not saved yet, is not named.
        if not self._show_document(document, quiet=True):
            self._show_message(_("Could not merge the PDFs"))
            return
        self.sidebar.show_view(sidebar_views.BOOKMARKS)
        count = document.page_count
        self.toast_overlay.add_toast(
            Adw.Toast(
                title=ngettext("PDFs merged: {count} page", "PDFs merged: {count} pages", count).format(count=count)
            )
        )

    def _show_document(self, document: OpenDocument, *, quiet: bool = False) -> bool:
        """Show a document in this window, instead of the one shown, and return True; False if it cannot be drawn.

        Then it says so, unless quiet.
        """
        try:
            renderer = Renderer(document.sources.spans)
        except GLib.Error:
            logger.warning("Poppler could not open %s", document.path)
            return self._cannot_show(document, quiet=quiet)
        except Exception:
            # Preparing its pages to be drawn went wrong for a reason not foreseen: Poppler counted fewer pages than
            # pikepdf, say (sources.unforeseen_open_error).
            logger.warning("Could not prepare %s to be drawn, for a reason not foreseen", document.path, exc_info=True)
            return self._cannot_show(document, quiet=quiet)
        self.slideshow.stop()
        self._close_document()
        # Where it was left (once the document shown is closed, which may be the same file), before it is put first in
        # the history; and the initial view it asks for, if it is followed.
        position: Start | None = self._remembered_position(document)
        respected = self._respected_view(document)
        self.document, self.renderer = document, renderer
        renderer.hide_annotations(document.left_out_by_poppler)
        self._remember_document()
        self._show_recent_documents()  # Its own document is not in the list of the window.
        document.respect_permissions(self._settings.get_boolean(RESPECT_PERMISSIONS_KEY))
        document.add_listener(self._on_document_changed)
        self._grow_for_document()
        self._named_after_title = respected is not None and respected.show_title
        self._show_title()
        self.stack.set_visible_child_name("document")
        panel = None if respected is None else requested_panel(respected.panel, document)
        layout = self._reader_layout
        if respected is not None:
            layout = requested_layout(respected.layout, respected.separate_cover, layout)
            # The first time it is opened, or if positions are not remembered, where it asks.
            position = position or requested_destination(document.requested_opening, renderer.layout)
        self._show_layout_ticks(layout)
        if panel == NO_PANEL:
            self.split_view.set_show_sidebar(False)
        elif respected is not None and respected.full_screen:
            self.split_view.set_show_sidebar(True)  # For when the slides are left; they hide it at once.
        else:
            # The panel opens by itself when a PDF is loaded, once the window has grown to make room for it.
            self._show_sidebar_when_it_fits()
        self.document_view.set_document(document, renderer, position, layout)
        self._show_document_in_panel(document, renderer)
        self.attachment_editing.update_actions()
        # A PDF with bookmarks opens with them in sight; any other, with its pages.
        self.sidebar.show_view(panel or (sidebar_views.BOOKMARKS if document.bookmarks else sidebar_views.PAGES))
        self._set_document_actions_enabled(True)
        # "Show Annotation Bar at Start": each document opens with the bar, if it may be annotated.
        if self._settings.get_boolean(SHOW_ANNOTATION_BAR_KEY):
            self.annotating.show_bar()
        self.document_view.grab_focus()
        # What PDFs call full screen are the slides.
        if respected is not None and respected.full_screen:
            self.slideshow.start()
        return True

    def _set_up_signatures_view(self) -> None:
        """The Signatures view, offered only for a signed PDF; a click on a signature shows what it says.

        "View Signatures", in the banner of a signed PDF, shows the view, opening the panel if it is hidden.
        """
        self.signatures_view = SignaturesView()
        self.signatures_view.connect(
            "signature-activated", lambda _view, signature: PenfoldSignatureDialog(signature).present(self)
        )
        self.sidebar.add_view(sidebar_views.SIGNATURES, self.signatures_view)
        self.signatures_banner.connect("button-clicked", lambda _banner: self._show_signatures())

    def _show_signatures(self) -> None:
        self.split_view.set_show_sidebar(True)
        self.sidebar.show_view(sidebar_views.SIGNATURES)

    def _cannot_show(self, document: OpenDocument, *, quiet: bool) -> bool:
        """Close a document that cannot be shown and return False; say so, unless quiet."""
        if not quiet:
            self._show_message(_("Could not open “{name}”").format(name=document.file_name))
        document.close()
        return False

    def _show_document_in_panel(self, document: OpenDocument, renderer: Renderer) -> None:
        """Show a document in every view of the side panel, and offer Signatures only if it is signed; Find is left."""
        self.pages_view.set_document(document, renderer, self.document_view.annotation_layer.kept_looks)
        self.bookmarks_view.set_document(document, renderer)
        assert self.document_view.content is not None
        self.annotations_view.set_document(document, self.document_view.content, renderer)
        self.attachments_view.set_document(document)
        self.signatures_view.set_signatures(document.signatures)
        self.sidebar.set_signatures_offered(bool(document.signatures))
        self.search_view.set_document(
            lambda: renderer.sources,
            lambda: renderer.layout,
            document.page_label,
            ContextReader(renderer.poppler).context,
        )
        self.sidebar.close_search()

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
            self._remember_document()  # Saved under another name: the new file is the one open.
        if Change.PAGES in changes:
            self._update_page_actions()
            self.renderer.set_pages(self.document.pages, self.document.sources.spans)
            # The pages of a PDF added come with their annotations, and their replies folded.
            self.renderer.hide_annotations(self.document.left_out_by_poppler)
            self.document_view.pages_changed()
            self.pages_view.pages_changed()
            self.search_view.pages_changed()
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
            self._update_page_actions()
            self._update_save_actions()
            self.bookmark_editing.update_actions()
            self.annotating.update_actions()
            self.attachment_editing.update_actions()
            self.document_view.permissions_changed()

    def _on_respect_permissions_changed(self, settings: Gio.Settings, key: str) -> None:
        """Turning "Respect Permissions" on or off applies at once: the lock and the tools follow."""
        if self.document is not None:
            self.document.respect_permissions(settings.get_boolean(key))

    def _show_sidebar_when_it_fits(self) -> None:
        """Show the panel as soon as the window is wide enough for it and the document (or after half a second).

        A window that grows from the small welcome size takes a moment to do so; showing the panel before would ask
        for more room than the window has.
        """
        if self.split_view.get_show_sidebar():
            return
        started = GLib.get_monotonic_time()

        def check(_widget: Gtk.Widget, _clock: Gdk.FrameClock) -> bool:
            content = self.split_view.get_content()
            needed = self.split_view.get_max_sidebar_width() + (
                content.measure(Gtk.Orientation.HORIZONTAL, -1)[0] if content is not None else 0
            )
            waited = GLib.get_monotonic_time() - started > SIDEBAR_WAIT_MICROSECONDS
            if self.get_width() >= needed or self.split_view.get_collapsed() or waited:
                self.split_view.set_show_sidebar(True)
                return GLib.SOURCE_REMOVE
            return GLib.SOURCE_CONTINUE

        self.add_tick_callback(check)

    def _remembered_position(self, document: OpenDocument) -> ReadingPosition | None:
        """Where the document was left, if positions are remembered; never for a new one."""
        if document.is_new or not self._settings.get_boolean(REMEMBER_POSITION_KEY):
            return None
        return self._history.position(document.path)

    def _remember_document(self, *, with_position: bool = False) -> None:
        """Put the document shown first in the history; a new one has no file yet.

        It is remembered when shown, when saved under another name and when closed or replaced; then with where it is
        being read, if positions are remembered.
        """
        document = self.document
        if document is None or document.is_new:
            return
        position = None
        if with_position and self._settings.get_boolean(REMEMBER_POSITION_KEY):
            position = self.document_view.reading_position()
        self._history.remember(document.path, position)

    def _close_document(self) -> None:
        if self._text_recognizing is not None:
            self._text_recognizing.stop()
            self._text_recognizing = None
        self._remember_document(with_position=True)
        if self.renderer is not None:
            self.renderer.close()
        if self.document is not None:
            self.document.close()
        self.document, self.renderer = None, None

    def _show_message(self, heading: str, body: str = "") -> None:
        # A single button answers both Enter and Esc, as GNOME's guidelines say.
        dialog = Adw.AlertDialog(heading=heading, body=body, default_response="ok", close_response="ok")
        dialog.add_response("ok", _("_OK"))
        dialog.present(self)

    def _on_drop(self, _target: Gtk.DropTarget, value: Gdk.FileList, _x: float, _y: float) -> bool:
        """A PDF dropped on the window opens as one chosen in it (see open_chosen).

        Several at once open Merge PDFs with them in the list.
        """
        paths = [Path(path) for file in value.get_files() if (path := file.get_path()) is not None]
        if len(paths) > 1:
            self.merge_files(paths)
        elif paths:
            self.open_chosen(paths[0])
        return bool(paths)

    # Unsaved changes.

    def confirm_discard(self, then: Callable[[bool], object]) -> None:
        """Before the document is replaced or closed, ask what to do with unsaved changes; then says whether to go on.

        Without unsaved changes nothing is asked. Save saves (asking where if it has to) and goes on only if it was
        saved; Discard goes on; Cancel, or closing the question, does not. What is being edited on a page counts: it is
        accepted first, as closing the window does (a text box being written, with Ctrl+Q or Ctrl+O).
        """
        self.document_view.finish_editing()
        document = self.document
        if document is None or not document.is_modified:
            then(True)
            return
        dialog = _save_question()
        dialog.connect("response", self._on_unsaved_response, then)
        self.present()
        dialog.present(self)

    def _on_unsaved_response(self, dialog: Adw.AlertDialog, response: str, then: Callable[[bool], object]) -> None:
        # Closing the question answers again with the close response: only the first answer counts.
        dialog.disconnect_by_func(self._on_unsaved_response)
        if response == RESPONSE_SAVE:
            self.save(then)
        else:
            then(response == RESPONSE_DISCARD)

    def close_after_asking(self, then: Callable[[bool], object] | None = None) -> None:
        """Close the window, asking first about unsaved changes; then says whether it closed (Ctrl+Q).

        With a dialogue open (Properties…), it does what closing the window does with libadwaita: it closes the
        dialogue, as Esc does, keeping what was chosen in it, and the window stays. Waiting for the dialogue to close
        the window then would close it without asking about what was changed in the dialogue.
        """
        dialog = self.get_visible_dialog()
        if dialog is not None:
            dialog.close()
            if then is not None:
                then(False)
            return

        def close(proceed: bool) -> None:
            if proceed:
                self._close_confirmed = True
                # The window refuses to close while the question is still on it: close once it has gone.
                question = self.get_visible_dialog()
                if question is None:
                    self.close()
                else:
                    question.connect("closed", lambda _question: self.close())
            if then is not None:
                then(proceed)

        self.confirm_discard(close)

    # Window size: small without a document; with one, the size it had the last time.

    def _grow_for_document(self) -> None:
        if self.document is not None and self.stack.get_visible_child_name() == "document":
            return
        settings = self._settings
        if settings.get_boolean("window-maximized"):
            self.maximize()
        else:
            self.set_default_size(settings.get_int("window-width"), settings.get_int("window-height"))

    def _remember_size(self) -> None:
        if self.stack.get_visible_child_name() != "document":
            return
        settings = self._settings
        settings.set_boolean("window-maximized", self.is_maximized())
        if not self.is_maximized():
            width, height = self.get_default_size()
            settings.set_int("window-width", width)
            settings.set_int("window-height", height)

    def _on_close_request(self, _window: Gtk.Window) -> bool:
        """Closing the window (Ctrl+W, its button) asks first about unsaved changes.

        What is being edited on a page counts: it is accepted first.
        """
        self.document_view.finish_editing()
        if not self._close_confirmed and self.document is not None and self.document.is_modified:
            self.close_after_asking()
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
    """Whether two paths lead to the same file; if one cannot be read (it is gone), whether they are the same path."""
    try:
        return first.samefile(second)
    except OSError:
        return first.absolute() == second.absolute()


def _save_question() -> Adw.AlertDialog:
    """Save, discard or keep the unsaved changes of a document.

    The document's name is in the title of the window behind. In the heading, a long name would wrap, and GTK warns
    about a heading that wraps.
    """
    dialog = Adw.AlertDialog(
        heading=_("Save Changes?"),
        body=_("The document contains unsaved changes. If you don’t save them, they will be permanently lost."),
        close_response=RESPONSE_CANCEL,
        default_response=RESPONSE_SAVE,
    )
    dialog.add_response(RESPONSE_CANCEL, _("_Cancel"))
    dialog.add_response(RESPONSE_DISCARD, _("_Discard"))
    dialog.add_response(RESPONSE_SAVE, _("_Save"))
    dialog.set_response_appearance(RESPONSE_DISCARD, Adw.ResponseAppearance.DESTRUCTIVE)
    dialog.set_response_appearance(RESPONSE_SAVE, Adw.ResponseAppearance.SUGGESTED)
    return dialog
