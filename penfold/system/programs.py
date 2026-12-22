"""Finding the programs Penfold runs apart, such as Tesseract, and starting them."""

import subprocess
import sys

if sys.platform == "win32":
    from penfold.system.windows.programs import find_program, start_program
else:
    from penfold.system.linux.programs import find_program, start_program

# A program started apart with start_program, the same on every system.
type RunningProgram = subprocess.Popen[bytes]

__all__ = ["RunningProgram", "find_program", "start_program"]
