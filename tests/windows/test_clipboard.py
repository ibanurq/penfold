"""What is copied stays in the clipboard of Windows when Penfold quits."""

import io
import sys

from gi.repository import Gdk, Gio, GLib, Gtk
from PIL import Image

from penfold.ui.area_selecting import _picture_content
from tests.gtk_helpers import wait_until

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"


def test_the_picture_of_an_area_is_left_in_the_clipboard_as_on_quitting() -> None:
    """GTK does it as Penfold quits. With a format that cannot be written, it crashes: these tests would end here."""
    written = io.BytesIO()
    Image.new("RGB", (600, 300), "red").save(written, "PNG", dpi=(300, 300))
    display = Gtk.Window().get_display()
    clipboard = display.get_clipboard()
    clipboard.set_content(_picture_content(written.getvalue()))
    stored: list[bool] = []

    def on_stored(_clipboard: Gdk.Clipboard, result: Gio.AsyncResult) -> None:
        stored.append(clipboard.store_finish(result))

    clipboard.store_async(GLib.PRIORITY_DEFAULT, None, on_stored)
    wait_until(lambda: bool(stored))
    assert stored == [True]
