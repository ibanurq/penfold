"""The types of files on Windows: their icons, built from the MIME type as GIO builds them on Linux; and their endings.

GIO on Windows knows the types by their extensions, and gives as their icons Windows' own: generic ones, or pictures
inside Windows' programs, which GTK cannot draw. The MIME database that comes with GTK (share/mime, Linux's) says the
rest: the main name of each type, and the generic icon of many.
"""

import functools
import mimetypes
import sys
from collections.abc import Iterable
from pathlib import Path

from gi.repository import Gio, GLib, Gtk

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"

# The type of a file nothing is known of.
UNKNOWN_TYPE = "application/octet-stream"
# The endings of the files of each type that Penfold opens.
ENDINGS = {
    "application/pdf": ("pdf",),
    "image/jpeg": ("jpg", "jpeg", "jfif"),
    "image/png": ("png",),
    "image/webp": ("webp",),
    "image/gif": ("gif",),
    "image/bmp": ("bmp",),
    "image/tiff": ("tif", "tiff"),
}


def show_types(file_filter: Gtk.FileFilter, mime_types: Iterable[str]) -> None:
    """Have a file chooser's filter show the files of some types, those of ENDINGS, by the endings of their names.

    Given the type, GTK would ask Windows for its ending, and Windows knows only one of each: ".tiff" and not ".tif".
    """
    for mime_type in mime_types:
        for ending in ENDINGS[mime_type]:
            file_filter.add_suffix(ending)


def symbolic_type_icon(mime_type: str | None, name: str) -> Gio.Icon:
    """The symbolic icon of a file's type: that of its MIME type, if given, or else of what its name says.

    As on Linux: the type's own icon (application-pdf), then the generic one of its kind (x-office-document; if the
    database has none, application-x-generic), each first in its symbolic form.
    """
    mime_type = mime_type or mimetypes.guess_type(name, strict=False)[0] or UNKNOWN_TYPE
    mime_type = _aliases().get(mime_type, mime_type)
    own = mime_type.replace("/", "-")
    generic = _generic_icons().get(mime_type) or f"{mime_type.partition('/')[0]}-x-generic"
    return Gio.ThemedIcon.new_from_names([f"{own}-symbolic", f"{generic}-symbolic", own, generic])


@functools.cache
def _aliases() -> dict[str, str]:
    """The main name of each type known by others (audio/x-wav: audio/vnd.wave)."""
    return _database("aliases", " ")


@functools.cache
def _generic_icons() -> dict[str, str]:
    """The generic icon of each type that has one (application/pdf: x-office-document)."""
    return _database("generic-icons", ":")


def _database(name: str, separator: str) -> dict[str, str]:
    """A file of the MIME database, of lines "type<separator>value", from every data folder it is in.

    The user's own folder first, as GLib reads them: what the first one says of a type is taken.
    """
    found: dict[str, str] = {}
    for folder in (GLib.get_user_data_dir(), *GLib.get_system_data_dirs()):
        try:
            text = (Path(folder) / "mime" / name).read_text(encoding="utf-8")
        except OSError:
            continue
        for line in text.splitlines():
            mime_type, given, value = line.strip().partition(separator)
            if given and value:
                found.setdefault(mime_type, value)
    return found
