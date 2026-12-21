"""Opening a file with the system's application for its type, and the private folders for the copies opened."""

import sys
from collections.abc import Callable
from pathlib import Path

from gi.repository import Gio, GLib, Gtk

from penfold.system.linux import flatpak
from penfold.system.shared import copies

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"


def open_with_system(path: Path, window: Gtk.Window, on_failed: Callable[[], None]) -> None:
    """Open a file with the system's application for its type, without asking which; on_failed, if it cannot.

    In the Flatpak, through the portal (Gtk.FileLauncher), the only way out of it. Anywhere else, directly: GTK would
    use the portal too, which cannot tell which application asks when Penfold runs from the source, so it cannot
    remember the application chosen and asks every time.
    """
    file = Gio.File.new_for_path(str(path))
    if flatpak.in_flatpak():

        def on_launched(launcher: Gtk.FileLauncher, result: Gio.AsyncResult) -> None:
            try:
                launcher.launch_finish(result)
            except GLib.Error as error:
                if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    on_failed()

        Gtk.FileLauncher.new(file).launch(window, None, on_launched)
        return

    def on_opened(_source: object, result: Gio.AsyncResult) -> None:
        try:
            Gio.AppInfo.launch_default_for_uri_finish(result)
        except GLib.Error:
            on_failed()

    context = window.get_display().get_app_launch_context()
    Gio.AppInfo.launch_default_for_uri_async(file.get_uri(), context, None, on_opened)


def folder_for_opening() -> Path:
    """A new folder, only the user's, for the copy of one file opened; they are all removed when Penfold stops."""
    return copies.folder_for_opening(_place_for_copies)


def _place_for_copies() -> Path | None:
    """Where to make the folder of the copies opened; None, the system's temporary folder.

    In the Flatpak, its cache folder: its temporary folder is its own, out of the system's sight, so the portal cannot
    open a copy there. The copies left by a Penfold that did not stop properly are removed: only one Penfold runs at a
    time.
    """
    if not flatpak.in_flatpak():
        return None
    place = Path(GLib.get_user_cache_dir())
    place.mkdir(parents=True, exist_ok=True)
    copies.remove_left_copies(place)
    return place
