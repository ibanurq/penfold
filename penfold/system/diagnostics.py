"""What Penfold tells of the system it runs on to whoever looks into a problem (About → Troubleshooting)."""

import sys

if sys.platform == "win32":
    from penfold.system.windows.diagnostics import package_name, system_name
else:
    from penfold.system.linux.diagnostics import package_name, system_name

__all__ = ["package_name", "system_name"]
