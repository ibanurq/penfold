"""The debugging information of About → Troubleshooting: Penfold, the system, its libraries, the log without names."""

import logging
import re
from pathlib import Path
from typing import TYPE_CHECKING

from gi.repository import Adw, Gtk

from penfold import config
from penfold.session_log import SessionLog
from tests.gtk_helpers import process_pending_events

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication

LIBRARIES = ("Python", "GTK", "libadwaita", "GLib", "PyGObject", "Poppler", "pikepdf", "qpdf", "Pillow", "lxml")


def open_window(application: "PenfoldApplication") -> Gtk.Window:
    application.activate()
    process_pending_events()
    window = application.get_active_window()
    assert window is not None
    return window


def test_it_says_penfold_the_system_the_language_and_how_the_window_is_drawn(
    application: "PenfoldApplication",
) -> None:
    from penfold.ui.debug_info import debug_info

    penfold, system, language, renderer = debug_info(open_window(application), SessionLog("/home/alex")).split("\n")[:4]
    assert re.fullmatch(rf"Penfold {re.escape(config.VERSION)}( \(Flatpak\))?", penfold)
    assert re.fullmatch(r"System: .+, (X11|Wayland|Win32)", system)
    assert re.fullmatch(r"Language: \S+", language)
    assert re.fullmatch(r"Renderer: Gsk\w+Renderer", renderer)


def test_it_gives_the_version_of_each_library(application: "PenfoldApplication") -> None:
    from penfold.ui.debug_info import debug_info

    versions = debug_info(open_window(application), SessionLog("/home/alex")).split("\n\n")[1].split("\n")
    assert [line.split()[0] for line in versions] == [*LIBRARIES, "Tesseract"]
    assert all(re.fullmatch(r"\S+ \d+\.\d+\S*", line) for line in versions), versions


def test_with_files_of_the_log_it_says_where_they_are_without_the_users_folder(
    application: "PenfoldApplication",
) -> None:
    from penfold.ui.debug_info import debug_info

    # Both written as the system writes paths: on Windows, with backslashes.
    home = Path("/home/alex")
    log = SessionLog(str(home))
    log.folder = home / ".local" / "state" / "penfold" / "logs"
    penfold_and_system = debug_info(open_window(application), log).split("\n\n")[0].split("\n")
    folder = Path("~", ".local", "state", "penfold", "logs")
    assert penfold_and_system[-1] == f"Log files: {folder} (this session and the 4 before)"


def test_without_files_of_the_log_it_does_not_say_where_they_are(application: "PenfoldApplication") -> None:
    from penfold.ui.debug_info import debug_info

    assert "Log files:" not in debug_info(open_window(application), SessionLog("/home/alex"))


def test_without_a_window_it_does_not_say_how_one_is_drawn() -> None:
    from penfold.ui.debug_info import debug_info

    assert "Renderer:" not in debug_info(None, SessionLog("/home/alex"))


def test_a_log_with_nothing_says_so(application: "PenfoldApplication") -> None:
    from penfold.ui.debug_info import debug_info

    assert debug_info(open_window(application), SessionLog("/home/alex")).endswith("\n\nLog of this session: empty")


def test_the_log_comes_last_without_the_names_of_documents(application: "PenfoldApplication") -> None:
    from penfold.ui.debug_info import debug_info

    log = SessionLog("/home/alex")
    record = logging.makeLogRecord(
        {"name": "penfold.ui", "levelname": "WARNING", "msg": "Could not save %s", "args": (Path("/a/factura.pdf"),)}
    )
    log.kept.handle(record)
    title, message = debug_info(open_window(application), log).split("\n\n")[-1].split("\n")
    assert title == "Log of this session:"
    assert re.fullmatch(r"\d\d:\d\d:\d\d WARNING penfold\.ui: Could not save <file 1\.pdf>", message)


def test_about_gives_it_to_libadwaita_with_the_name_of_its_file(application: "PenfoldApplication") -> None:
    window = open_window(application)
    assert isinstance(window, Adw.ApplicationWindow)
    application.activate_action("about", None)
    process_pending_events()
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, Adw.AboutDialog)
    assert dialog.get_debug_info().startswith(f"Penfold {config.VERSION}")
    assert dialog.get_debug_info_filename() == "penfold-debug-info.txt"
    dialog.force_close()
