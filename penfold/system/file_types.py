"""The types of files: their icons, and showing only some of them in a file chooser."""

import sys

if sys.platform == "win32":
    from penfold.system.windows.file_types import show_types, symbolic_type_icon
else:
    from penfold.system.linux.file_types import show_types, symbolic_type_icon

__all__ = ["show_types", "symbolic_type_icon"]
