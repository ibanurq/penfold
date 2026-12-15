"""Whether Penfold may connect to the internet: always, unless the Flatpak was given no network.

The Flatpak describes its permissions in /.flatpak-info, with the changes made by the user (with Flatseal, for
example) already applied: the network is one of those "shared". Anywhere else, Penfold may always connect. Having the
permission is not having a connection: that is only known when a download fails.
"""

import configparser
import functools
import logging
from pathlib import Path

from penfold.home_access import FLATPAK_INFO

logger = logging.getLogger(__name__)


@functools.cache
def may_connect() -> bool:
    """Whether Penfold may connect to the internet; looked at once, as permissions apply at start."""
    return connects(FLATPAK_INFO)


def connects(flatpak_info: Path) -> bool:
    """Whether the permissions in flatpak_info share the network; without that file, it is not a Flatpak."""
    info = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        with flatpak_info.open(encoding="utf-8") as content:
            info.read_file(content)
    except FileNotFoundError:
        return True
    except (OSError, UnicodeError, configparser.Error):
        # As if it may: a download that cannot connect fails, and says so.
        logger.warning("Could not read the permissions in %s", flatpak_info, exc_info=True)
        return True
    shared = info.get("Context", "shared", fallback="").split(";")
    return "network" in shared and "!network" not in shared
