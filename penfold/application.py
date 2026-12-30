"""The application: a single instance that owns every Penfold window."""

import logging
from collections.abc import Callable, Sequence
from gettext import gettext as _
from pathlib import Path

from gi.repository import Adw, Gio, GLib, Gtk

from penfold import config, session_log
from penfold.system.focus import bring_to_front, hand_over_focus
from penfold.ui.about import DONATION_URL, present_about_dialog
from penfold.ui.dark_pages import NIGHT_MODE_KEY
from penfold.ui.file_dialogs import pdf_file_dialog
from penfold.ui.given_files import paths_of
from penfold.ui.preferences_dialog import OPEN_LAST_DOCUMENT_KEY, PenfoldPreferencesDialog
from penfold.ui.recent_documents import REMEMBERED_DOCUMENTS_KEY, recent_documents
from penfold.ui.shortcuts_dialog import present_shortcuts_dialog
from penfold.ui.window import WINDOW_ACCELERATORS, PenfoldWindow, window_showing

ACCELERATORS = {
    "app.open": ["<Control>o"],
    "app.quit": ["<Control>q"],
    "app.preferences": ["<Control>comma"],
    "app.shortcuts": ["<Control>question"],
    "app.night-mode": ["<Control>i"],
    **WINDOW_ACCELERATORS,
}
# What a Penfold started again tells the one running, along with what it asks for: whether the system let it hand over
# the focus. Only for the log.
FOCUS_ALLOWED = "penfold-focus-allowed"

logger = logging.getLogger(__name__)


class PenfoldApplication(Adw.Application):
    """Penfold's single running instance.

    Launching Penfold again hands the files (or the request for a new window) to the instance already running.
    """

    def __init__(self) -> None:
        """Create the application with Penfold's identifier, its actions and its command-line options."""
        super().__init__(application_id=config.APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.set_resource_base_path(config.RESOURCE_BASE_PATH)
        self._focus_allowed: bool | None = None
        self._add_action("about", self._on_about)
        self._add_action("donate", self._on_donate)
        self._add_action("preferences", self._on_preferences)
        self._add_action("shortcuts", self._on_shortcuts)
        self._add_action("open", self._on_open)
        self._add_action("merge", self._on_merge)
        self._add_action("new-window", self.new_window)
        self._add_action("quit", self._on_quit)
        for action, accelerators in ACCELERATORS.items():
            self.set_accels_for_action(action, accelerators)
        self.add_main_option(
            "new-window",
            0,
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open a new window"),
            None,
        )

    def do_startup(self) -> None:
        """Show night mode in the main menu, and follow it: the interface is dark while it is on.

        Lowering "Documents to Remember" forgets the documents beyond it at once. Only the instance that shows the
        windows gets here: it writes the log of its session in a file too, where the system keeps them (Windows).
        """
        session_log.keep_in_file()
        Adw.Application.do_startup(self)
        self._settings = Gio.Settings(schema_id=config.APP_ID)
        self._settings.connect(
            f"changed::{REMEMBERED_DOCUMENTS_KEY}", lambda settings, _key: recent_documents(settings).trim()
        )
        self._settings.get_int(REMEMBERED_DOCUMENTS_KEY)  # GSettings only says it changed once it has been read.
        self.add_action(self._settings.create_action(NIGHT_MODE_KEY))
        self._settings.connect(f"changed::{NIGHT_MODE_KEY}", lambda _settings, _key: self._show_style())
        self._show_style()

    def do_handle_local_options(self, options: GLib.VariantDict) -> int:
        """Open an empty window with --new-window (New Window in the dock's menu), even from a second launch.

        A second launch hands over the focus before anything else, so that the window that shows what it asks for, of
        the Penfold running, comes to the front.
        """
        self.register(None)
        if self.get_is_remote():
            self._focus_allowed = hand_over_focus()
        if options.contains("new-window"):
            self.activate_action("new-window", None)
            return 0
        return -1

    def do_add_platform_data(self, builder: GLib.VariantBuilder) -> None:
        """Send to the Penfold running, with what GTK sends, the answer of the system, which only that one can log."""
        Adw.Application.do_add_platform_data(self, builder)
        if self._focus_allowed is not None:
            builder.add_value(GLib.Variant("{sv}", (FOCUS_ALLOWED, GLib.Variant("b", self._focus_allowed))))

    def do_before_emit(self, platform_data: GLib.Variant) -> None:
        """Before doing what a Penfold started again asks for, log the answer it got from the system."""
        allowed = platform_data.lookup_value(FOCUS_ALLOWED, GLib.VariantType("b"))
        if allowed is not None:
            logger.info("Penfold was started again; the system let it hand over the focus: %s", allowed.get_boolean())
        Adw.Application.do_before_emit(self, platform_data)

    def do_activate(self) -> None:
        """Bring the open window to the front, or open the first one, with the last document if wanted.

        Only Penfold started without files gets here: "Open With" and the terminal with files go to do_open.
        """
        window = self.get_active_window()
        if window is None:
            window = self.new_window()
            if self._settings.get_boolean(OPEN_LAST_DOCUMENT_KEY):
                window.document_opening.open_last_document()
        bring_to_front(window)

    def do_open(self, files: Sequence[Gio.File], _n_files: int, _hint: str) -> None:
        """Open a PDF from the desktop in an empty window, the active one first, or else in a new window.

        One already open in a window is not opened twice. Several at once open Merge Files with them in the list, in an
        empty window. Whichever window it is, it comes to the front: from the desktop, the system lets it, as the file
        manager hands over its permission.
        """
        paths, without_path = paths_of(files)
        if len(paths) > 1:
            self._empty_window().document_opening.merge_files(paths, without_path)
        elif paths:
            showing = window_showing(self, paths[0])
            if showing is not None:
                bring_to_front(showing)
            else:
                self._empty_window().document_opening.open_file(paths[0])

    def new_window(self) -> PenfoldWindow:
        """Open an empty window and return it."""
        window = PenfoldWindow(self)
        bring_to_front(window)
        return window

    def _empty_window(self) -> PenfoldWindow:
        """Bring an empty window to the front, the active one first, or else open a new one, and return it."""
        windows = [window for window in self.get_windows() if isinstance(window, PenfoldWindow) and window.is_empty]
        if not windows:
            return self.new_window()
        active = self.get_active_window()
        window = next((window for window in windows if window is active), windows[0])
        bring_to_front(window)
        return window

    def _show_style(self) -> None:
        """Dark in night mode, as the pages; otherwise the style of the system."""
        night = self._settings.get_boolean(NIGHT_MODE_KEY)
        scheme = Adw.ColorScheme.FORCE_DARK if night else Adw.ColorScheme.DEFAULT
        Adw.StyleManager.get_default().set_color_scheme(scheme)

    def _add_action(self, name: str, callback: Callable[[], object]) -> None:
        action = Gio.SimpleAction(name=name)
        action.connect("activate", lambda _action, _parameter: callback())
        self.add_action(action)

    def _on_about(self) -> None:
        present_about_dialog(self.get_active_window())

    def _on_donate(self) -> None:
        """Open the donation page in the browser."""
        Gtk.UriLauncher(uri=DONATION_URL).launch(self.get_active_window(), None, None)

    def _on_preferences(self) -> None:
        PenfoldPreferencesDialog().present(self.get_active_window())

    def _on_shortcuts(self) -> None:
        present_shortcuts_dialog(self.get_active_window(), self)

    def _on_open(self) -> None:
        """Choose a PDF (Ctrl+O) and open it as one chosen in the active window (see DocumentOpening.open_chosen).

        If it replaces the document, it asks first about unsaved changes: before the file chooser, so that no one looks
        for a PDF, perhaps far away, only to be asked afterwards.
        """
        window = self.get_active_window()

        def choose(proceed: bool) -> None:
            if proceed:
                pdf_file_dialog(_("Open a PDF")).open(window, None, self._on_open_chosen, window)

        if isinstance(window, PenfoldWindow) and not window.document_opening.opens_in_new_windows:
            window.document_saving.confirm_discard(choose)
        else:
            choose(True)

    def _on_merge(self) -> None:
        """Open Merge Files in the active window, asking first about unsaved changes."""
        window = self.get_active_window()
        target = window if isinstance(window, PenfoldWindow) else self._empty_window()
        target.document_opening.merge_files([])

    def _on_open_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult, window: Gtk.Window | None) -> None:
        try:
            file = dialog.open_finish(result)
        except GLib.Error:
            return  # Cancelled.
        path = file.get_path() if file else None
        if path is None:
            return
        target = window if isinstance(window, PenfoldWindow) else self._empty_window()
        target.document_opening.open_chosen(Path(path), asked=True)

    def _on_quit(self) -> None:
        """Close every window in turn (Ctrl+Q), asking in each with unsaved changes; Cancel stops quitting."""
        windows = [window for window in self.get_windows() if isinstance(window, PenfoldWindow)]

        def close_next(proceed: bool = True) -> None:
            if proceed and windows:
                windows.pop(0).document_saving.close_after_asking(close_next)

        close_next()
