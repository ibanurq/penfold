"""The "Reduce Size" dialogue: the color and the quality of the images, and the size the document would have.

It says the size for what is chosen, once it is known ("Calculating…" until then), and how much that changes it, however
little: whether it is worth it is up to the user, so "Reduce" is always on. While the images are reduced it shows the
image it is at, a bar and Cancel. Closing it, with Cancel or Esc, stops whatever is being done, and the document stays
as it was; whoever reduces it closes it (finish) at the end.
"""

from gettext import gettext as _

from gi.repository import Adw, GLib, GObject, Gtk

from penfold import config
from penfold.document.size_reduction import SizeChange
from penfold.document.smaller_images import ImageColor, ImageQuality, Reduction

PROGRESS = "progress"


def described(size: SizeChange) -> str:
    """The size a document has once reduced, with how much it changed: "3.8 MB (-81%)"."""
    percentage = f"{size.percentage:+d}" if size.percentage else "0"
    return _("{size} ({percentage}%)").format(size=GLib.format_size(size.after), percentage=percentage)


@Gtk.Template(resource_path=f"{config.RESOURCE_BASE_PATH}/ui/dialogs/reduce_size_dialog.ui")
class PenfoldReduceSizeDialog(Adw.Dialog):
    """Asks how to reduce the size of the document, telling the size it would have, then shows the progress.

    "choice-changed" is emitted when something else is chosen (chosen), to tell its size; "reduce-requested", with the
    Reduction chosen, to reduce the document.
    """

    __gtype_name__ = "PenfoldReduceSizeDialog"
    __gsignals__ = {  # noqa: RUF012 (GObject reads it)
        "choice-changed": (GObject.SignalFlags.RUN_LAST, None, ()),
        "reduce-requested": (GObject.SignalFlags.RUN_LAST, None, (object,)),
    }

    views: Gtk.Stack = Gtk.Template.Child()
    options: Adw.PreferencesPage = Gtk.Template.Child()
    reduce_button: Gtk.Button = Gtk.Template.Child()
    size_label: Gtk.Label = Gtk.Template.Child()
    color_check: Gtk.CheckButton = Gtk.Template.Child()
    grayscale_check: Gtk.CheckButton = Gtk.Template.Child()
    black_and_white_check: Gtk.CheckButton = Gtk.Template.Child()
    high_check: Gtk.CheckButton = Gtk.Template.Child()
    medium_check: Gtk.CheckButton = Gtk.Template.Child()
    low_check: Gtk.CheckButton = Gtk.Template.Child()
    image_label: Gtk.Label = Gtk.Template.Child()
    progress_bar: Gtk.ProgressBar = Gtk.Template.Child()
    cancel_button: Gtk.Button = Gtk.Template.Child()

    @property
    def chosen(self) -> Reduction:
        """What is chosen now."""
        color = ImageColor.COLOR
        if self.grayscale_check.get_active():
            color = ImageColor.GRAYSCALE
        elif self.black_and_white_check.get_active():
            color = ImageColor.BLACK_AND_WHITE
        quality = ImageQuality.MEDIUM
        if self.high_check.get_active():
            quality = ImageQuality.HIGH
        elif self.low_check.get_active():
            quality = ImageQuality.LOW
        return Reduction(color, quality)

    def show_size(self, size: SizeChange) -> None:
        """Say the size the document would have with what is chosen."""
        self.size_label.set_label(described(size))

    def show_progress(self, done: int, count: int) -> None:
        """Show the progress view, with how many images are reduced of how many: it says the one it is at.

        Without images, it only has the bar.
        """
        self.views.set_visible_child_name(PROGRESS)
        self.image_label.set_visible(count > 0)
        number = min(done + 1, count)
        self.image_label.set_label(_("Image {number} of {count}").format(number=number, count=count))
        self.progress_bar.set_fraction(done / count if count else 0.0)

    def show_done(self) -> None:
        """Show the bar full: every image is reduced."""
        self.progress_bar.set_fraction(1.0)

    def finish(self) -> None:
        """Close the dialogue: the document is reduced, or could not be."""
        self.force_close()

    @Gtk.Template.Callback()
    def _on_choice_toggled(self, button: Gtk.CheckButton) -> None:
        # Choosing another toggles two buttons: the one chosen and the one that no longer is.
        if button.get_active():
            self.size_label.set_label(_("Calculating…"))
            self.emit("choice-changed")

    @Gtk.Template.Callback()
    def _on_cancel_clicked(self, _button: Gtk.Button) -> None:
        self.close()

    @Gtk.Template.Callback()
    def _on_reduce_clicked(self, _button: Gtk.Button) -> None:
        # Off until the progress is shown, while the images are looked for: it is asked once, and as it is now.
        self.reduce_button.set_sensitive(False)
        self.options.set_sensitive(False)
        self.emit("reduce-requested", self.chosen)
