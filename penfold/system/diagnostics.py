"""What Penfold tells of the system it runs on to whoever looks into a problem, and where it keeps the log of a session.

On Linux, the log is in the terminal (or in the journal, started from the desktop), as for any program of GNOME; on
Windows, which has none for the programs started from it, also in files in the user's folder (penfold/session_log.py).
"""

import sys

if sys.platform == "win32":
    from penfold.system.windows.diagnostics import log_folder, package_name, system_name
else:
    from penfold.system.linux.diagnostics import log_folder, package_name, system_name

__all__ = ["log_folder", "package_name", "system_name"]
