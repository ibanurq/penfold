"""How far the work on some images went, in the dialogue that asked for it: the image it is at, a bar and Cancel.

"Reduce Size" shows it while the images are reduced; "Merge Files" and "Add Pages", while they are made pages.
"""

from gettext import gettext as _

from gi.repository import Adw, GObject, Gtk

from penfold import config


@Gtk.Template(resource_path=f"{config.RESOURCE_BASE_PATH}/ui/dialogs/image_progress.ui")
class PenfoldImageProgress(Adw.Bin):
    """The progress view of a dialogue; "cancelled" is emitted when Cancel is pressed."""

    __gtype_name__ = "PenfoldImageProgress"
    __gsignals__ = {  # noqa: RUF012 (GObject reads it)
        "cancelled": (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    image_label: Gtk.Label = Gtk.Template.Child()
    progress_bar: Gtk.ProgressBar = Gtk.Template.Child()
    cancel_button: Gtk.Button = Gtk.Template.Child()

    def show_progress(self, done: int, count: int) -> None:
        """Show how many images are done of how many: it says the one it is at. Without images, it only has the bar."""
        self.image_label.set_visible(count > 0)
        number = min(done + 1, count)
        self.image_label.set_label(_("Image {number} of {count}").format(number=number, count=count))
        self.progress_bar.set_fraction(done / count if count else 0.0)

    def show_done(self) -> None:
        """Show the bar full: every image is done."""
        self.progress_bar.set_fraction(1.0)

    @Gtk.Template.Callback()
    def _on_cancel_clicked(self, _button: Gtk.Button) -> None:
        self.emit("cancelled")
