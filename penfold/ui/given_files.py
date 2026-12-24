"""The files the desktop gives Penfold: opened with it, dropped on it or chosen in a file chooser."""

import logging
from collections.abc import Iterable
from pathlib import Path

from gi.repository import Gdk, Gio

logger = logging.getLogger(__name__)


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


def dropped_files(value: Gdk.FileList | None) -> list[Gio.File]:
    """The files dropped, from the value GTK gives; none for None, the value of a list without files.

    On Windows, the files dragged from a phone, which are on no disk, come so. The log keeps it.
    """
    if value is None:
        logger.warning("Something was dropped, but GTK gave no files")
        return []
    return value.get_files()
