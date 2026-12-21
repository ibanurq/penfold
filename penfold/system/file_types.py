"""The icon of a file's type: on Linux, GIO's; on Windows, built from its MIME type as GIO builds it on Linux."""

import sys

if sys.platform == "win32":
    from penfold.system.windows.file_types import symbolic_type_icon
else:
    from penfold.system.linux.file_types import symbolic_type_icon

__all__ = ["symbolic_type_icon"]
