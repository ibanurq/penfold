"""Opening a file with the system's application for its type, and the private folders for the copies opened."""

import atexit
import itertools
import shutil
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from gi.repository import Gio, GLib, Gtk

from penfold.system.linux.flatpak import in_flatpak

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"

# The start of the name of the folder of the copies opened.
OPENED_PREFIX = "penfold-opened-"
_opened_folder: Path | None = None
_opened_numbers = itertools.count(1)


def open_with_system(path: Path, window: Gtk.Window, on_failed: Callable[[], None]) -> None:
    """Open a file with the system's application for its type, without asking which; on_failed, if it cannot.

    In the Flatpak, through the portal (Gtk.FileLauncher), the only way out of it. Anywhere else, directly: GTK would
    use the portal too, which cannot tell which application asks when Penfold runs from the source, so it cannot
    remember the application chosen and asks every time.
    """
    file = Gio.File.new_for_path(str(path))
    if in_flatpak():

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
    """A new folder, only the user's, for the copy of one file opened; they are all removed when Penfold stops.

    Not before: the application that opened a copy may still be reading it when the document is closed.
    """
    global _opened_folder  # noqa: PLW0603 (one folder for the whole application, made when first needed)
    if _opened_folder is None:
        _opened_folder = Path(tempfile.mkdtemp(prefix=OPENED_PREFIX, dir=_place_for_copies()))
        atexit.register(shutil.rmtree, _opened_folder, ignore_errors=True)
    folder = _opened_folder / str(next(_opened_numbers))
    folder.mkdir()
    return folder


def _place_for_copies() -> Path | None:
    """Where to make the folder of the copies opened; None, the system's temporary folder.

    In the Flatpak, its cache folder: its temporary folder is its own, out of the system's sight, so the portal cannot
    open a copy there. The copies left by a Penfold that did not stop properly are removed: only one Penfold runs at a
    time.
    """
    if not in_flatpak():
        return None
    place = Path(GLib.get_user_cache_dir())
    place.mkdir(parents=True, exist_ok=True)
    for left in place.glob(f"{OPENED_PREFIX}*"):
        shutil.rmtree(left, ignore_errors=True)
    return place
