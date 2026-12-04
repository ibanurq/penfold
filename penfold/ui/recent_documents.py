"""The history: the documents opened most recently and, for each one, where it was left.

The history is kept on the user's computer, in a small file of Penfold's own (never in the PDFs), with the most
recent document first; "Documents to Remember" says how many it keeps. Each change reads the file again before
writing it, so that several windows do not undo each other's changes. A file that cannot be read or written is only
logged: remembering is a convenience.

Documents that come through the document portal are never remembered: in the Flatpak, those are the ones outside the
home folder, and the permission to open them again is lost when the computer restarts.
"""

import json
import logging
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from gettext import gettext as _
from pathlib import Path

from gi.repository import Gio, GLib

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
    # The portal shows its files in /run/user/<user>/doc on the host, and also in /run/flatpak/doc in the Flatpak.
    parts = document.absolute().parts
    in_portal = parts[1:4] == ("run", "flatpak", "doc") or (parts[1:3] == ("run", "user") and parts[4:5] == ("doc",))
    return not in_portal


@dataclass(frozen=True)
class _Entry:
    """A document of the history, and where it was left if that is known."""

    key: str
    position: ReadingPosition | None = None


class RecentDocuments:
    """The documents opened most recently, the most recent first, with their reading positions."""

    def __init__(self, limit: Callable[[], int], path: Path | None = None) -> None:
        """Keep up to limit() documents in path; by default, in history_file()."""
        self._limit = limit
        self._path = path

    @property
    def path(self) -> Path:
        """The file with the history."""
        return self._path or history_file()

    def documents(self) -> list[Path]:
        """The documents remembered, the most recent first."""
        return [Path(entry.key) for entry in self._read()]

    def position(self, document: Path) -> ReadingPosition | None:
        """Where the document was left, if it is remembered."""
        key = _key(document)
        return next((entry.position for entry in self._read() if entry.key == key), None)

    def remember(self, document: Path, position: ReadingPosition | None = None) -> None:
        """Put the document first; with a position, keep it too (without one, the one known stays).

        The oldest documents beyond the limit are forgotten. A document from the portal is not remembered.
        """
        if not can_remember(document):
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
        entries = self._read()
        key = _key(document)
        if any(entry.key == key for entry in entries):
            self._write([entry for entry in entries if entry.key != key])

    def trim(self) -> None:
        """Forget at once the oldest documents beyond the limit, with their positions (the limit went down)."""
        entries = self._read()
        if len(entries) > max(self._limit(), 0):
            self._write(entries[: max(self._limit(), 0)])

    def clear(self) -> None:
        """Forget every document, with its position: nothing of them is left on the computer."""
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not clear the history in %s", self.path, exc_info=True)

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
    """The history, keeping as many documents as the settings say."""
    return RecentDocuments(lambda: settings.get_int(REMEMBERED_DOCUMENTS_KEY))


def shown_names(documents: Sequence[Path]) -> list[str]:
    """The name to show for each document: its file name, with its folder when another one has the same name.

    If the folders have the same name too, the ones above are added until they differ: "Invoice.pdf (2025/Home)".
    """
    names: list[str] = []
    for document in documents:
        alike = [other for other in documents if other.name == document.name and other != document]
        if alike:
            # Translators: a recent document's file name, and the folders that tell it from another with the same name.
            names.append(_("{name} ({folder})").format(name=document.name, folder=_telling_folders(document, alike)))
        else:
            names.append(document.name)
    return names


def _telling_folders(document: Path, alike: Sequence[Path]) -> str:
    """The last folders of the document's path, as many as needed for no other document to end in the same ones."""
    folders = document.parent.parts
    for depth in range(1, len(folders) + 1):
        last = folders[-depth:]
        if all(other.parent.parts[-depth:] != last for other in alike):
            return str(Path(*last))
    return str(document.parent)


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
