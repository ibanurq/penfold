"""Start the Penfold installed on Windows: what Penfold.exe runs (penfold/penfold.in does it elsewhere)."""

import ctypes
import importlib
import os
import subprocess
import sys
from pathlib import Path


def set_up() -> Path:
    """Prepare the process for Penfold's libraries, before any of them is loaded; return Penfold's shared data."""
    folder = Path(sys.executable).parent
    # PyInstaller has Windows look for libraries in Penfold's folder also for the programs Penfold starts, which could
    # take them for theirs. Penfold does not need it: its libraries are next to Penfold.exe, where Windows looks first.
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    os.environ["FONTCONFIG_FILE"] = str(folder / "etc" / "fonts" / "fonts.conf")
    return folder / "share"


def start_again_without_msystem() -> int:
    """Start Penfold with the variable MSYSTEM empty, as if not set, and return how it ends.

    The terminals of MSYS2, and Git's, set it: MSYS2's Python, which comes with Penfold, then writes paths with "/". It
    looks at it before running anything, so changing it here is too late.
    """
    environment = {**os.environ, "MSYSTEM": "", "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    return subprocess.call([sys.executable, *sys.argv[1:]], env=environment)


def run_module(name: str) -> int:
    """Run a module of Penfold in place of Penfold, as it does with what it runs apart, and return its exit status."""
    module = importlib.import_module(name)
    status: int = module.main()
    return status


def start() -> int:
    """Run Penfold and return its exit status."""
    if os.environ.get("MSYSTEM"):
        return start_again_without_msystem()
    shared_data = set_up()
    # Once the process is prepared for its libraries.
    from penfold.system.windows.installation import RUN_MODULE  # noqa: PLC0415

    if sys.argv[1:2] == [RUN_MODULE]:
        return run_module(sys.argv[2])
    from penfold import main  # noqa: PLC0415

    return main.main(pkgdatadir=str(shared_data / "penfold"), localedir=str(shared_data / "locale"))


if __name__ == "__main__":
    sys.exit(start())
