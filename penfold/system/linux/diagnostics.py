"""What Penfold tells of Linux to whoever looks into a problem; the log of a session is in the terminal there."""

import os
import shlex
import sys
from pathlib import Path

from penfold.system.linux import flatpak

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"

# Where Linux writes its name, the first one there is: in the Flatpak, the computer's own is in /run/host (/etc has the
# runtime's there).
RELEASE_FILES = (Path("/run/host/os-release"), Path("/etc/os-release"), Path("/usr/lib/os-release"))


def system_name() -> str:
    """The name of the system and of its desktop: "Debian GNU/Linux 13 (trixie), GNOME"."""
    name = next(filter(None, map(release_name, RELEASE_FILES)), "Linux")
    desktop = os.environ.get("XDG_CURRENT_DESKTOP")
    return f"{name}, {desktop}" if desktop else name


def package_name() -> str | None:
    """The package Penfold came in, "Flatpak"; None run from its code."""
    return "Flatpak" if flatpak.in_flatpak() else None


def log_folder() -> Path | None:
    """None: the log of a session is in the terminal, as for any program of GNOME, or in the journal."""
    return None


def release_name(release_file: Path) -> str | None:
    """The name an os-release file gives the system (its PRETTY_NAME); None if it cannot be read or gives none."""
    try:
        lines = release_file.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return None
    for line in lines:
        key, equals, value = line.partition("=")
        if equals and key.strip() == "PRETTY_NAME":
            # In quotes, as in a shell: "Debian GNU/Linux 13 (trixie)".
            try:
                return " ".join(shlex.split(value)) or None
            except ValueError:
                return None
    return None
