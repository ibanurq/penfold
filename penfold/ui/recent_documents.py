"""The history: the documents opened most recently and, for each one, where it was left.

The history is kept on the user's computer, in a small file of Penfold's own (never in the PDFs), with the most
recent document first; "Documents to Remember" says how many it keeps. Each change reads the file again before
writing it, so that several windows do not undo each other's changes. A file that cannot be read or written is only
logged: remembering is a convenience.

Documents that come through the document portal are never remembered: in the Flatpak, those are the ones outside the
home folder, and the permission to open them again is lost when the computer restarts. For the same reason, when the
Flatpak has no access to the home folder, the history offers nothing and changes nothing: what it keeps stays for when
the access comes back, and can only be cleared.
"""

import json
import logging
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from gi.repository import Gio, GLib

from penfold.system.sandbox import can_reopen_documents, from_document_portal
from penfold.ui.document_view import Fit, ReadingPosition

logger = logging.getLogger(__name__)

# "Documents to Remember": how many documents the history keeps.
REMEMBERED_DOCUMENTS_KEY = "remembered-documents"
FILE_NAME = "history.json"


def history_file() -> Path:
    """The file with the history, in the user's data folder (in the Flatpak, the app's own one)."""
    return Path(GLib.get_user_data_dir()) / "penfold" / FILE_NAME


def can_remember(document: Path) -> bool:
    """Whether the document could be opened again later: not one that came through the document portal."""
    return not from_document_portal(document)


@dataclass(frozen=True)
class _Entry:
    """A document of the history, and where it was left if that is known."""

    key: str
    position: ReadingPosition | None = None


class RecentDocuments:
    """The documents opened most recently, the most recent first, with their reading positions."""

    def __init__(self, limit: Callable[[], int], path: Path | None = None, *, reopens: bool = True) -> None:
        """Keep up to limit() documents in path; by default, in history_file().

        If the documents cannot be opened again after a restart (reopens is False), it offers and remembers none.
        """
        self._limit = limit
        self._path = path
        self._reopens = reopens

    @property
    def reopens(self) -> bool:
        """Whether the documents can be opened again after a restart, so that the history is of use."""
        return self._reopens

    @property
    def path(self) -> Path:
        """The file with the history."""
        return self._path or history_file()

    def documents(self) -> list[Path]:
        """The documents remembered, the most recent first; none if they cannot be opened again."""
        return [Path(entry.key) for entry in self._read()] if self._reopens else []

    def remembers_anything(self) -> bool:
        """Whether anything is kept in the file, even if it cannot be offered now: something to clear."""
        return bool(self._read())

    def position(self, document: Path) -> ReadingPosition | None:
        """Where the document was left, if it is remembered (and can be opened again)."""
        if not self._reopens:
            return None
        key = _key(document)
        return next((entry.position for entry in self._read() if entry.key == key), None)

    def remember(self, document: Path, position: ReadingPosition | None = None) -> None:
        """Put the document first; with a position, keep it too (without one, the one known stays).

        The oldest documents beyond the limit are forgotten. A document from the portal is not remembered, and none
        is if they cannot be opened again.
        """
        if not self._reopens or not can_remember(document):
            return
        entries = self._read()
        key = _key(document)
        known = next((entry for entry in entries if entry.key == key), None)
        if position is None and known is not None:
            position = known.position
        entries = [_Entry(key, position), *(entry for entry in entries if entry.key != key)]
        self._write(entries[: max(self._limit(), 0)])

    def forget(self, document: Path) -> None:
        """Take the document out of the list, with its position (the file itself is not touched)."""
        if not self._reopens:
            return
        entries = self._read()
        key = _key(document)
        if any(entry.key == key for entry in entries):
            self._write([entry for entry in entries if entry.key != key])

    def trim(self) -> None:
        """Forget at once the oldest documents beyond the limit, with their positions (the limit went down)."""
        if not self._reopens:
            return
        entries = self._read()
        if len(entries) > max(self._limit(), 0):
            self._write(entries[: max(self._limit(), 0)])

    def clear(self) -> None:
        """Forget every document, with its position: nothing of them is left on the computer."""
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not clear the history in %s", self.path, exc_info=True)

    def watch(self, changed: Callable[[], None]) -> Gio.FileMonitor:
        """Call changed whenever the file with the history changes (another window remembers a document, say).

        Return what watches it, to cancel it. Its folder is watched, made first if need be (it cannot be watched
        otherwise), and not the file: each change puts a new file in its place, and on Windows a watcher of the file
        is not told when a file takes its place.
        """
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            logger.warning("Could not make the folder of the history", exc_info=True)
        folder = Gio.File.new_for_path(str(self.path.parent))
        monitor = folder.monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
        name = self.path.name

        def on_changed(_monitor: Gio.FileMonitor, file: Gio.File, other: Gio.File | None, _event: object) -> None:
            # Put in place, the file written aside is renamed to it: the history is then the other file.
            if name in (file.get_basename(), other.get_basename() if other is not None else None):
                changed()

        monitor.connect("changed", on_changed)
        return monitor

    def _read(self) -> list[_Entry]:
        try:
            content = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            logger.warning("Could not read the history in %s", self.path, exc_info=True)
            return []
        documents = content.get("documents") if isinstance(content, dict) else None
        if not isinstance(documents, list):
            return []
        entries: list[_Entry] = []
        for value in documents:
            entry = _entry(value)
            if entry is not None and all(entry.key != other.key for other in entries):
                entries.append(entry)
        return entries

    def _write(self, entries: list[_Entry]) -> bool:
        """Keep the entries in the file; say whether it could be written."""
        content = {"documents": [_written(entry) for entry in entries]}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Written aside and then put in place, so that a file cut halfway never replaces the good one.
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=self.path.parent, prefix=".history-", delete=False
            ) as written:
                json.dump(content, written)
            Path(written.name).replace(self.path)
        except OSError:
            logger.warning("Could not keep the history in %s", self.path, exc_info=True)
            return False
        return True


def recent_documents(settings: Gio.Settings) -> RecentDocuments:
    """The history, keeping as many documents as the settings say, if they can be opened again after a restart."""
    return RecentDocuments(lambda: settings.get_int(REMEMBERED_DOCUMENTS_KEY), reopens=can_reopen_documents())


def _key(document: Path) -> str:
    return str(document.absolute())


def _written(entry: _Entry) -> dict[str, object]:
    written: dict[str, object] = {"path": entry.key}
    if entry.position is not None:
        position = entry.position
        written["position"] = {
            "page": position.page,
            "depth": position.depth,
            "fit": position.fit.value,
            "zoom": position.zoom,
        }
    return written


def _entry(value: object) -> _Entry | None:
    """The document written in the file, or None if it is not a valid one; a wrong position is left out."""
    if not isinstance(value, dict):
        return None
    path = value.get("path")
    if not isinstance(path, str) or not path:
        return None
    return _Entry(path, _position(value.get("position")))


def _position(value: object) -> ReadingPosition | None:
    """The position written in the file, or None if it is not a valid one."""
    if not isinstance(value, dict):
        return None
    page, depth, fit, zoom = (value.get(name) for name in ("page", "depth", "fit", "zoom"))
    if (
        not isinstance(page, int)
        or isinstance(page, bool)
        or page < 0
        or not isinstance(depth, int | float)
        or not isinstance(zoom, int | float)
        or zoom <= 0
        or fit not in {item.value for item in Fit}
    ):
        return None
    return ReadingPosition(page, float(depth), Fit(fit), float(zoom))
