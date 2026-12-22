"""The fonts Penfold lays out and draws its own text with (text boxes, stamps), Liberation Sans and Liberation Mono.

On Linux, Pango's map of the system's fonts; on Windows, one of its own, with FreeType as on Linux, given those fonts.
"""

import sys

if sys.platform == "win32":
    from penfold.system.windows.fonts import font_map
else:
    from penfold.system.linux.fonts import font_map

__all__ = ["font_map"]
