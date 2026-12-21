"""Opening a file with the system's application for its type, and the private folders for the copies opened."""

import sys

if sys.platform == "win32":
    from penfold.system.windows.opening import folder_for_opening, open_with_system
else:
    from penfold.system.linux.opening import folder_for_opening, open_with_system

__all__ = ["folder_for_opening", "open_with_system"]
