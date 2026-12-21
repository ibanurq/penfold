"""Finding the programs Penfold runs apart, such as Tesseract."""

import sys

if sys.platform == "win32":
    from penfold.system.windows.programs import find_program
else:
    from penfold.system.linux.programs import find_program

__all__ = ["find_program"]
