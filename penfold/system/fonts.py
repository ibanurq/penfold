"""The fonts Penfold lays out and draws its own text with (text boxes, stamps), and the font of its interface.

Its own text is in Liberation Sans and Liberation Mono: on Linux, with Pango's map of the system's fonts; on Windows,
with one of its own, with FreeType as on Linux, given those fonts. The interface is in the desktop's font on Linux, and
in GNOME's on Windows.
"""

import sys

if sys.platform == "win32":
    from penfold.system.windows.fonts import font_map, use_interface_font
else:
    from penfold.system.linux.fonts import font_map, use_interface_font

__all__ = ["font_map", "use_interface_font"]
