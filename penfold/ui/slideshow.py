"""Present as Slides: the pages alone on black, filling the screen, one at a time or in pairs as the layout says.

Only the keys that change slide or leave work meanwhile, so that nothing changes the document unseen; the pointer
hides when it rests. The view draws the slides (DocumentView.set_presenting); the window hides everything else.
"""

from collections.abc import Callable

from gi.repository import Gdk, GLib, Gtk

from penfold.ui.document_view import DocumentView

# How long the pointer may rest on the slides before it is hidden.
POINTER_REST_MS = 2000
NEXT_KEYS = frozenset({Gdk.KEY_Right, Gdk.KEY_Down, Gdk.KEY_space, Gdk.KEY_Page_Down, Gdk.KEY_KP_Page_Down})
PREVIOUS_KEYS = frozenset({Gdk.KEY_Left, Gdk.KEY_Up, Gdk.KEY_Page_Up, Gdk.KEY_KP_Page_Up, Gdk.KEY_BackSpace})
FIRST_KEYS = frozenset({Gdk.KEY_Home, Gdk.KEY_KP_Home})
LAST_KEYS = frozenset({Gdk.KEY_End, Gdk.KEY_KP_End})
LEAVING_KEYS = frozenset({Gdk.KEY_Escape, Gdk.KEY_F5})


class Slideshow:
    """The slides of a window: start and stop them, and turn them with the keys."""

    def __init__(self, window: Gtk.Window, view: DocumentView, show_around: Callable[[bool], None]) -> None:
        """Present the view of a window; show_around(False) hides what is around the pages, show_around(True) shows it.

        show_around brings back what was shown before, as it was.
        """
        self._window = window
        self._view = view
        self._show_around = show_around
        self._keys: Gtk.EventControllerKey | None = None
        self._motion: Gtk.EventControllerMotion | None = None
        self._was_full_screen = False
        self._pointer_timeout = 0
        self._pointer: tuple[float, float] | None = None

    @property
    def running(self) -> bool:
        """Whether the slides are being presented."""
        return self._keys is not None

    def start(self) -> None:
        """Present the slides, from the page being read, in full screen on the monitor of the window."""
        if self.running:
            return
        self._view.finish_editing()
        self._was_full_screen = self._window.is_fullscreen()
        self._show_around(False)
        self._view.set_presenting(True)
        self._window.fullscreen()
        # Before every other key handler of the window, its shortcuts included.
        self._keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        self._keys.connect("key-pressed", self._on_key_pressed)
        self._window.add_controller(self._keys)
        self._motion = Gtk.EventControllerMotion()
        self._motion.connect("motion", self._on_motion)
        self._view.add_controller(self._motion)
        self._view.grab_focus()
        self._rest_pointer()

    def stop(self) -> None:
        """Leave the slides: the view stays on the last page shown, and the window as it was."""
        if self._keys is None or self._motion is None:
            return
        self._window.remove_controller(self._keys)
        self._view.remove_controller(self._motion)
        self._keys = self._motion = None
        self._pointer = None
        if self._pointer_timeout:
            GLib.source_remove(self._pointer_timeout)
            self._pointer_timeout = 0
        if not self._was_full_screen:
            self._window.unfullscreen()
        self._view.set_presenting(False)
        self._show_around(True)

    def _on_key_pressed(
        self, _controller: Gtk.EventControllerKey, keyval: int, _keycode: int, _state: Gdk.ModifierType
    ) -> bool:
        """Turn the slides or leave them; every other key does nothing."""
        view = self._view
        if keyval in LEAVING_KEYS:
            self.stop()
        elif keyval in NEXT_KEYS:
            view.next_page()
        elif keyval in PREVIOUS_KEYS:
            view.previous_page()
        elif keyval in FIRST_KEYS:
            view.first_page()
        elif keyval in LAST_KEYS:
            view.last_page()
        return True

    def _on_motion(self, _controller: Gtk.EventControllerMotion, x: float, y: float) -> None:
        """Show the pointer while it moves; GTK also tells of motion where it did not move, as the slide changes."""
        if self._pointer == (x, y):
            return
        self._pointer = (x, y)
        self._view.view_pointer.show_slide_pointer(True)
        self._rest_pointer()

    def _rest_pointer(self) -> None:
        """Hide the pointer if it does not move for a while."""
        if self._pointer_timeout:
            GLib.source_remove(self._pointer_timeout)
        self._pointer_timeout = GLib.timeout_add(POINTER_REST_MS, self._hide_pointer)

    def _hide_pointer(self) -> bool:
        self._pointer_timeout = 0
        self._view.view_pointer.show_slide_pointer(False)
        return GLib.SOURCE_REMOVE
