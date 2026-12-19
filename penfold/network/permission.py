"""Whether Penfold may connect to the internet: always, unless the Flatpak was given no network.

What the Flatpak lets Penfold do is read in penfold/system/flatpak.py. Having the permission is not having a
connection: that is only known when a download fails.
"""

from penfold.system.flatpak import permissions


def may_connect() -> bool:
    """Whether Penfold may connect to the internet; looked at once, as permissions apply at start."""
    return permissions().network
