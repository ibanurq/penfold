"""The debugging information of About → Troubleshooting: Penfold, the system, the libraries and the log of the session.

In English, for whoever looks into a problem, as other programs of GNOME write it (libadwaita's page around it is
translated), and without the names of documents (penfold/session_log.py).
"""

import sys

import gi
import lxml
import pikepdf
import PIL
from gi.repository import Adw, Gdk, GLib, Gtk, Poppler

from penfold import config
from penfold.recognition import tesseract
from penfold.session_log import KEPT_SESSIONS, SessionLog
from penfold.system import diagnostics

# The name of the file it is saved in, as libadwaita offers it.
FILE_NAME = "penfold-debug-info.txt"


def debug_info(window: Gtk.Window | None, log: SessionLog) -> str:
    """What About shows for a window: Penfold and the system, the versions of the libraries, and the log so far."""
    return "\n\n".join((_penfold_and_system(window, log), _library_versions(), _session(log)))


def _penfold_and_system(window: Gtk.Window | None, log: SessionLog) -> str:
    """Penfold's version and package, the system with its kind of screen, the language, and how GTK draws the window.

    Also where the files of the log are, if it has them (on Windows), with the user's folder hidden.
    """
    package = diagnostics.package_name()
    lines = [
        f"Penfold {config.VERSION}" + (f" ({package})" if package else ""),
        f"System: {diagnostics.system_name()}, {screen_kind()}",
        f"Language: {GLib.get_language_names()[0]}",
    ]
    renderer = window.get_renderer() if window is not None else None
    if renderer is not None:
        lines.append(f"Renderer: {renderer.__gtype__.name}")
    if log.folder is not None:
        lines.append(f"Log files: {log.hider.hide(str(log.folder))} (this session and the {KEPT_SESSIONS - 1} before)")
    return "\n".join(lines)


def screen_kind() -> str:
    """The kind of screen GTK draws on: "Wayland", "X11", "Win32" (Windows)…, by GDK's name for it."""
    display = Gdk.Display.get_default()
    if display is None:
        return "no screen"
    return display.__gtype__.name.removeprefix("Gdk").removesuffix("Display")


def _library_versions() -> str:
    """The version of each library Penfold uses, one a line."""
    versions = (
        ("Python", ".".join(map(str, sys.version_info[:3]))),
        ("GTK", _version(Gtk.get_major_version(), Gtk.get_minor_version(), Gtk.get_micro_version())),
        ("libadwaita", _version(Adw.get_major_version(), Adw.get_minor_version(), Adw.get_micro_version())),
        ("GLib", _version(GLib.MAJOR_VERSION, GLib.MINOR_VERSION, GLib.MICRO_VERSION)),
        ("PyGObject", gi.__version__),
        ("Poppler", Poppler.get_version()),
        ("pikepdf", pikepdf.__version__),
        ("qpdf", pikepdf.__libqpdf_version__),
        ("Pillow", PIL.__version__),
        ("lxml", lxml.__version__),
        ("Tesseract", _tesseract_version()),
    )
    return "\n".join(f"{library} {version}" for library, version in versions)


def _version(major: int, minor: int, micro: int) -> str:
    return f"{major}.{minor}.{micro}"


def _tesseract_version() -> str:
    """Tesseract's, if it is installed and says it."""
    try:
        program = tesseract.find_program()
    except tesseract.TesseractMissingError:
        return "not installed"
    return tesseract.version(program) or "unknown"


def _session(log: SessionLog) -> str:
    """The log of the session so far, under its title."""
    text = log.text()
    return f"Log of this session:\n{text}" if text else "Log of this session: empty"
