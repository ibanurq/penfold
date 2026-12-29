"""How the system treats a connection that is cut while a thread waits to receive from it."""

import sys

if sys.platform == "win32":
    from penfold.system.windows.connections import SHUTTING_WAKES
else:
    from penfold.system.linux.connections import SHUTTING_WAKES

__all__ = ["SHUTTING_WAKES"]
