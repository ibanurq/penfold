"""What Penfold tells of Windows to whoever looks into a problem, and where it keeps the log of a session."""

import platform
import sys
from pathlib import Path

from gi.repository import GLib

from penfold.system.windows.installation import installed_folder

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"


def system_name() -> str:
    """Its version, its edition and its build: "Windows 11 Professional (10.0.26100)"."""
    release, version, _service_pack, _processors = platform.win32_ver()
    name = " ".join(filter(None, ("Windows", release, platform.win32_edition())))
    return f"{name} ({version})" if version else name


def package_name() -> str | None:
    """The package Penfold came in, "Windows installer"; None run from its code, with MSYS2's libraries."""
    return None if installed_folder() is None else "Windows installer"


def log_folder() -> Path | None:
    r"""Penfold's own, in the user's local application data (%LOCALAPPDATA%\penfold\logs).

    Windows has no terminal for the programs started from it: the log of each session goes to a file there too.
    """
    return Path(GLib.get_user_state_dir()) / "penfold" / "logs"
