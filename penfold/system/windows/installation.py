"""The folder Penfold's installer for Windows puts it in, with the libraries and the programs that come with it."""

import contextlib
import os
import sys
from collections.abc import Iterator
from pathlib import Path

# Only for Windows, as the rest of this folder. It has nothing that only Windows has, and is checked on Linux too: the
# others import it before saying they are only for Windows.

# What Penfold.exe is given to run the main() of a module of Penfold, whose name follows, in place of Penfold
# (own_processes.py, build-aux/windows/start.py).
RUN_MODULE = "--run-module"


def installed_folder() -> Path | None:
    """The folder of the Penfold installed; None if it runs from its code, with MSYS2's libraries."""
    # Both are set by PyInstaller, which makes that folder (build-aux/windows/penfold.spec).
    folder: str | None = getattr(sys, "_MEIPASS", None)
    return Path(folder) if getattr(sys, "frozen", False) and folder else None


@contextlib.contextmanager
def without_own_variables() -> Iterator[None]:
    """Meanwhile, the environment variables without what leads to the Penfold installed.

    PyInstaller tells GTK and its libraries where their files are with variables, which every program Penfold starts is
    given too: another one made with GTK would look for its own files in Penfold's folder.
    """
    folder = installed_folder()
    before = dict(os.environ)
    if folder is not None:
        for name, value in before.items():
            paths = value.split(os.pathsep)
            others = [path for path in paths if not _is_in(path, folder)]
            if not others:
                del os.environ[name]
            elif others != paths:
                os.environ[name] = os.pathsep.join(others)
    try:
        yield
    finally:
        os.environ.update(before)


def _is_in(path: str, folder: Path) -> bool:
    """Whether a path, as a variable has it, is a folder or something in it."""
    return bool(path) and Path(path).is_relative_to(folder)
