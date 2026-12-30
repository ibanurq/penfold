"""The types of files on Linux, from the system's MIME database (shared-mime-info)."""

import sys
from collections.abc import Iterable

from gi.repository import Gio, Gtk

# Only for Linux, where penfold/system/ picks it: checking the types for Windows skips the rest of this file.
assert sys.platform != "win32"


def symbolic_type_icon(mime_type: str | None, name: str) -> Gio.Icon:
    """The symbolic icon of a file's type: that of its MIME type, if given and known, or else of what its name says."""
    content_type = Gio.content_type_from_mime_type(mime_type) if mime_type else None
    if not content_type or Gio.content_type_is_unknown(content_type):
        content_type, _uncertain = Gio.content_type_guess(name, None)
    return Gio.content_type_get_symbolic_icon(content_type)


def show_types(file_filter: Gtk.FileFilter, mime_types: Iterable[str]) -> None:
    """Have a file chooser's filter show the files of some types, whatever their names end in."""
    for mime_type in mime_types:
        file_filter.add_mime_type(mime_type)
