"""Running a module of Penfold apart, in a process of its own, and what the one that signs needs of the system."""

import ctypes
import resource
import subprocess
import sys
from pathlib import Path

from penfold.system.shared.own_modules import python_arguments

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"

# GnuTLS 3, which Debian and the GNOME runtime have (GTK needs it).
GNUTLS = "libgnutls.so.30"
# prctl: whether the system may write down the memory of the process if it fails, or let another program look at it.
PR_SET_DUMPABLE = 4


def start_own_module(module: str) -> subprocess.Popen[bytes]:
    """Run the main() of a module of Penfold in a process of its own, to be written to and read from.

    Raises:
        OSError: it cannot be started.
    """
    arguments = [sys.executable, *python_arguments(Path(__file__).parents[3], module)]
    pipe = subprocess.PIPE
    return subprocess.Popen(arguments, stdin=pipe, stdout=pipe, stderr=pipe)


def keep_memory_private() -> None:
    """Have the system never write down the memory of this process, nor let other programs of the user read it."""
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    prctl = ctypes.CDLL(None).prctl
    prctl.argtypes = (ctypes.c_int, *[ctypes.c_ulong] * 4)
    prctl.restype = ctypes.c_int
    prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)


def load_gnutls() -> ctypes.CDLL:
    """GnuTLS, the library that signs.

    Raises:
        OSError: it is not there.
    """
    return ctypes.CDLL(GNUTLS)
