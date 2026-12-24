"""The files the desktop gives Penfold: opened with it, dropped on it or chosen in a file chooser."""

from collections.abc import Iterable
from pathlib import Path

from gi.repository import Gio


def paths_of(files: Iterable[Gio.File]) -> tuple[list[Path], list[str]]:
    """The paths of the files, and the names of those that have none: on a phone or on the web, say, not in a folder."""
    paths: list[Path] = []
    without_path: list[str] = []
    for file in files:
        path = file.get_path()
        if path is not None:
            paths.append(Path(path))
        else:
            without_path.append(file.get_basename() or file.get_uri())
    return paths, without_path
