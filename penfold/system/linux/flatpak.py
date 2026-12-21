"""The Flatpak, seen from inside: whether Penfold runs in it, what it lets Penfold do, and its document portal.

The Flatpak describes its permissions in /.flatpak-info, with the changes made by the user (with Flatseal, for
example) already applied. Anywhere else (from the source, or an installer for another system), there is no such file,
and nothing is taken away from Penfold.
"""

import configparser
import functools
import logging
import sys
from dataclasses import dataclass
from pathlib import Path

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"

logger = logging.getLogger(__name__)

FLATPAK_INFO = Path("/.flatpak-info")

# The filesystem permissions that include the whole home folder, read-only or not.
HOME_FILESYSTEMS = {"home", "host", "~"}


@dataclass(frozen=True)
class Permissions:
    """What the Flatpak lets Penfold do, of what Penfold needs to know; everything, outside it.

    Attributes:
        home_folder: whether it reaches the whole home folder. Without it, every document comes through the document
            portal, whose permission is lost when the computer restarts: the documents cannot be opened again then.
        network: whether it may connect to the internet.
    """

    home_folder: bool = True
    network: bool = True


def in_flatpak() -> bool:
    """Whether Penfold runs in the Flatpak."""
    return FLATPAK_INFO.exists()


@functools.cache
def permissions() -> Permissions:
    """What the Flatpak lets Penfold do; looked at once, as permissions apply at start."""
    return read_permissions(FLATPAK_INFO)


def can_reopen_documents() -> bool:
    """Whether documents can be opened again after a restart, which the history needs: not without the home folder."""
    return permissions().home_folder


def may_connect() -> bool:
    """Whether Penfold may connect to the internet: not if the Flatpak was given no network."""
    return permissions().network


def read_permissions(flatpak_info: Path) -> Permissions:
    """The permissions in flatpak_info; without that file, it is not a Flatpak: everything."""
    info = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        with flatpak_info.open(encoding="utf-8") as content:
            info.read_file(content)
    except FileNotFoundError:
        return Permissions()
    except (OSError, UnicodeError, configparser.Error):
        # As if nothing were taken away: the history may then fail to open a document, and a download fail to
        # connect, and both already say so.
        logger.warning("Could not read the permissions in %s", flatpak_info, exc_info=True)
        return Permissions()
    filesystems = info.get("Context", "filesystems", fallback="").split(";")
    shared = info.get("Context", "shared", fallback="").split(";")
    return Permissions(
        # Each one may end with :ro, :rw or :create; one starting with ! is taken away.
        home_folder=any(filesystem.split(":")[0].rstrip("/") in HOME_FILESYSTEMS for filesystem in filesystems),
        network="network" in shared and "!network" not in shared,
    )


def from_document_portal(path: Path) -> bool:
    """Whether a file came through the document portal, whose permission to open it is lost on restarting."""
    # The portal shows its files in /run/user/<user>/doc on the host, and also in /run/flatpak/doc in the Flatpak.
    parts = path.absolute().parts
    return parts[1:4] == ("run", "flatpak", "doc") or (parts[1:3] == ("run", "user") and parts[4:5] == ("doc",))
