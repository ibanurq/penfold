"""Whether Penfold may connect to the internet: always, unless the Flatpak was given no network.

What the sandbox Penfold may run in (the Flatpak) lets it do is read in penfold/system/sandbox.py. Having the
permission is not having a connection: that is only known when a download fails.
"""

from penfold.system.sandbox import permissions


def may_connect() -> bool:
    """Whether Penfold may connect to the internet; looked at once, as permissions apply at start."""
    return permissions().network
