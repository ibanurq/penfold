"""The fonts Penfold draws text boxes and stamps with, Liberation Sans and Liberation Mono: Pango is told of them."""

import sys

if sys.platform == "win32":
    from penfold.system.windows.fonts import add_fonts
else:
    from penfold.system.linux.fonts import add_fonts

__all__ = ["add_fonts"]
