"""Whether Penfold can open the user's documents again after a restart, which the history needs.

Only the Flatpak may not: without access to the home folder, every document comes through the document portal, whose
permission is lost when the computer restarts. The Flatpak describes its permissions in /.flatpak-info, with the
changes made by the user (with Flatseal, for example) already applied. Anywhere else (from the source, or an installer
for another system), Penfold can always open them again.
"""

import configparser
import functools
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

FLATPAK_INFO = Path("/.flatpak-info")

# The filesystem permissions that include the whole home folder, read-only or not.
HOME_FILESYSTEMS = {"home", "host", "~"}


@functools.cache
def can_reopen_documents() -> bool:
    """Whether the documents can be opened again after a restart; looked at once, as permissions apply at start."""
    return reopens_documents(FLATPAK_INFO)


def reopens_documents(flatpak_info: Path) -> bool:
    """Whether the permissions in flatpak_info include the home folder; without that file, it is not a Flatpak."""
    info = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        with flatpak_info.open(encoding="utf-8") as content:
            info.read_file(content)
    except FileNotFoundError:
        return True
    except (OSError, UnicodeError, configparser.Error):
        # As before this check: the history may then fail to open a document, which it already explains.
        logger.warning("Could not read the permissions in %s", flatpak_info, exc_info=True)
        return True
    filesystems = info.get("Context", "filesystems", fallback="").split(";")
    # Each one may end with :ro, :rw or :create; one starting with ! is taken away.
    return any(filesystem.split(":")[0].rstrip("/") in HOME_FILESYSTEMS for filesystem in filesystems)
