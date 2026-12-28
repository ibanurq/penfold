"""Running a module of Penfold apart, in a process of its own, and what the one that signs needs, on Windows."""

import ctypes
import subprocess
import sys
from pathlib import Path

from penfold.system.shared.own_modules import python_arguments
from penfold.system.windows.installation import RUN_MODULE, installed_folder

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"

# The program of the Penfold installed.
PENFOLD = "Penfold.exe"
# GnuTLS 3, of MSYS2: in the installer, next to Penfold.exe.
GNUTLS = "libgnutls-30.dll"
# SetErrorMode: Windows tells nobody that the process failed, so it does not write down its memory to report it.
SEM_FAILCRITICALERRORS = 0x1
SEM_NOGPFAULTERRORBOX = 0x2


def start_own_module(module: str) -> subprocess.Popen[bytes]:
    """Run the main() of a module of Penfold in a process of its own, to be written to and read from.

    The Penfold installed has no Python apart: Penfold.exe itself runs the module (build-aux/windows/start.py).

    Raises:
        OSError: it cannot be started.
    """
    folder = installed_folder()
    if folder is None:
        arguments = [sys.executable, *python_arguments(Path(__file__).parents[3], module)]
    else:
        arguments = [str(folder / PENFOLD), RUN_MODULE, module]
    pipe = subprocess.PIPE
    # Without a window: Windows would open one, black, for Python's console program.
    hidden = subprocess.CREATE_NO_WINDOW
    return subprocess.Popen(arguments, stdin=pipe, stdout=pipe, stderr=pipe, creationflags=hidden)


def keep_memory_private() -> None:
    """Have the system never write down the memory of this process."""
    ctypes.windll.kernel32.SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX)


def load_gnutls() -> ctypes.CDLL:
    """GnuTLS, the library that signs.

    Raises:
        OSError: it is not there.
    """
    return ctypes.CDLL(GNUTLS)
