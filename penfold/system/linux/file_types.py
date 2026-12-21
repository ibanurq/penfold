"""The icon of a file's type on Linux: GIO's, from the system's MIME database (shared-mime-info)."""

import sys

from gi.repository import Gio

# Only for Linux, where penfold/system/ picks it: checking the types for Windows skips the rest of this file.
assert sys.platform != "win32"


def symbolic_type_icon(mime_type: str | None, name: str) -> Gio.Icon:
    """The symbolic icon of a file's type: that of its MIME type, if given and known, or else of what its name says."""
    content_type = Gio.content_type_from_mime_type(mime_type) if mime_type else None
    if not content_type or Gio.content_type_is_unknown(content_type):
        content_type, _uncertain = Gio.content_type_guess(name, None)
    return Gio.content_type_get_symbolic_icon(content_type)
