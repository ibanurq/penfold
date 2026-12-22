"""How Penfold writes a folder for the user to read, as in the list of recent documents.

On Linux, with the home folder as "~", as GNOME does; on Windows, whole, as its File Explorer gives it.
"""

import sys

if sys.platform == "win32":
    from penfold.system.windows.folders import shown_folder
else:
    from penfold.system.linux.folders import shown_folder

__all__ = ["shown_folder"]
