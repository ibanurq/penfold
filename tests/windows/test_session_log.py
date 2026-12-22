"""The log of a session on Windows: in files in the user's folder, also when Penfold runs without a console."""

import os
import subprocess
import sys
from pathlib import Path

from penfold import config

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"

PROJECT_DIRECTORY = Path(__file__).parent.parent.parent
# The Python of programs with windows: without a console, as Penfold will run (sys.stderr is None).
PYTHONW = Path(sys.executable).with_name("pythonw.exe")
# Penfold without a console: it keeps its log in a file, a message of its own and one of GTK, and then crashes.
SESSION = """
import faulthandler
import logging
import sys
from pathlib import Path

from gi.repository import GLib

from penfold import session_log

assert sys.stderr is None
session_log.start()
session_log.keep_in_file()
logging.getLogger("penfold.test").warning("Could not save %s", Path(GLib.get_home_dir()) / "factura.pdf")
fields = {"MESSAGE": GLib.Variant("s", "a warning of GTK")}
GLib.log_variant("Gtk", GLib.LogLevelFlags.LEVEL_WARNING, GLib.Variant("a{sv}", fields))
faulthandler._sigsegv()
"""


def test_without_a_console_the_log_and_a_crash_go_to_a_file_in_the_users_folder(tmp_path: Path) -> None:
    """In GLib's state folder, the user's local application data, here in a folder of the test's (XDG_STATE_HOME)."""
    environment = {**os.environ, "XDG_STATE_HOME": str(tmp_path)}
    crashed = subprocess.run([PYTHONW, "-c", SESSION], cwd=PROJECT_DIRECTORY, env=environment, timeout=60, check=False)
    assert crashed.returncode != 0
    log = (tmp_path / "penfold" / "logs" / "penfold.log").read_text(encoding="utf-8", errors="replace")
    lines = log.splitlines()
    assert lines[0].startswith(f"Penfold {config.VERSION} on Windows ")
    assert lines[1].endswith(" WARNING penfold.test: Could not save <file 1.pdf>")
    assert lines[2].endswith(" WARNING Gtk: a warning of GTK")
    assert "Fatal Python error: Segmentation fault" in lines[3:]
