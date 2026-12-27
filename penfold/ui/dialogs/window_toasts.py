"""The notices of a dialogue, at the bottom of the window, where those of the window are.

Those of the window itself are under any dialogue open over it: they are seen dimmed, and their button cannot be
clicked. These belong to the dialogue, which takes the whole window (what is seen of it is only a part), and are above
all it shows.
"""

from gi.repository import Adw, Gtk


def window_toasts(dialog: Adw.Dialog) -> Adw.ToastOverlay:
    """Give a dialogue where to show its notices, at the bottom of the window it opens over."""
    overlay = Adw.ToastOverlay(valign=Gtk.Align.END)
    overlay.set_parent(dialog)

    def take_place(dialog: Adw.Dialog) -> None:
        overlay.insert_before(dialog, None)  # Above what the dialogue shows, which is put in it when it opens.
        window = dialog.get_root()
        shown = window.get_content() if isinstance(window, Adw.ApplicationWindow) else None
        if isinstance(shown, Adw.ToastOverlay):
            overlay.set_css_classes(shown.get_css_classes())  # As high as the window's: above the annotation bar.

    dialog.connect("map", take_place)
    dialog.connect("destroy", lambda _dialog: overlay.unparent())
    return overlay
