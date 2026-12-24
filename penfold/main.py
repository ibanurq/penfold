"""Entry point: prepares translations and resources, then runs the application."""

import sys
from pathlib import Path

import gi
from gi.repository import Gio

from penfold import config, session_log
from penfold.system.localization import set_up_translations

REQUIRED_LIBRARY_VERSIONS = {
    "Gtk": "4.0",
    "Gdk": "4.0",
    "Gsk": "4.0",
    "Graphene": "1.0",
    "Pango": "1.0",
    "PangoCairo": "1.0",
    "Adw": "1",
    "Poppler": "0.18",
}


def require_library_versions() -> None:
    """Tell PyGObject which versions of the libraries to load; it must happen before they are first imported."""
    for namespace, version in REQUIRED_LIBRARY_VERSIONS.items():
        gi.require_version(namespace, version)
    # Poppler draws on cairo contexts made with pycairo.
    gi.require_foreign("cairo")


def load_resources(pkgdatadir: str) -> None:
    """Register the compiled interface files and icons so that GTK can find them."""
    resource = Gio.Resource.load(str(Path(pkgdatadir) / config.RESOURCE_FILE_NAME))
    Gio.resources_register(resource)


def main(pkgdatadir: str, localedir: str) -> int:
    """Run Penfold and return its exit status."""
    # Every message, kept for About and shown in the terminal; and where every thread was, if Penfold crashes.
    session_log.start()
    require_library_versions()
    set_up_translations(localedir)
    load_resources(pkgdatadir)
    # The window templates are read when their modules are imported, and the library versions must be known before:
    # this import has to come last.
    from penfold.application import PenfoldApplication  # noqa: PLC0415

    status = PenfoldApplication().run(sys.argv)
    session_log.close()
    return status
