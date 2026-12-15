"""The files of languages being downloaded for the "Recognize Text" dialogue: how each one goes, and stopping them.

Each file is that of a language for an accuracy (models.py), downloaded only when the user asks (penfold/network/).
Several can be downloaded at once; they go on while the dialogue is open, and closing it cancels them. "changed" is
emitted with the language and the accuracy whenever one of them goes further, ends or fails.
"""

import logging
from dataclasses import dataclass
from typing import ClassVar

from gi.repository import GObject

from penfold.network.download import Download, DownloadError, RemoteFile
from penfold.recognition.models import Accuracy, Models, model_file

logger = logging.getLogger(__name__)


@dataclass
class _Going:
    """A download going on, and how far it went: bytes received, of its size."""

    download: Download
    received: int
    size: int


class LanguageDownloads(GObject.Object):
    """The files of languages being downloaded, and those whose download failed."""

    __gtype_name__ = "PenfoldLanguageDownloads"
    __gsignals__: ClassVar = {"changed": (GObject.SignalFlags.RUN_FIRST, None, (str, str))}

    def __init__(self, models: Models) -> None:
        """Download into the folders of these models."""
        super().__init__()
        self._models = models
        self._going: dict[tuple[str, Accuracy], _Going] = {}
        self._failed: set[tuple[str, Accuracy]] = set()

    def start(self, language: str, accuracy: Accuracy) -> None:
        """Start downloading the file of a language for an accuracy, unless it is being downloaded already."""
        key = (language, accuracy)
        if key in self._going:
            return
        self._failed.discard(key)
        file = model_file(language, accuracy)
        download = Download(
            RemoteFile(file.url, file.size, file.fingerprint),
            self._models.path(language, accuracy),
            progress=lambda received, _size: self._on_progress(key, received),
            finished=lambda error: self._on_finished(key, error),
        )
        self._going[key] = _Going(download, 0, file.size)
        download.start()
        self._changed(key)

    def cancel(self, language: str, accuracy: Accuracy) -> None:
        """Stop downloading the file of a language for an accuracy; nothing is kept."""
        going = self._going.pop((language, accuracy), None)
        if going is not None:
            going.download.cancel()
            self._changed((language, accuracy))

    def cancel_all(self) -> None:
        """Stop every download (the dialogue closes)."""
        for language, accuracy in list(self._going):
            self.cancel(language, accuracy)

    def progress(self, language: str, accuracy: Accuracy) -> tuple[int, int] | None:
        """How far the download of a file went: bytes received and its size; None if it is not being downloaded."""
        going = self._going.get((language, accuracy))
        return None if going is None else (going.received, going.size)

    def failed(self, language: str, accuracy: Accuracy) -> bool:
        """Whether the last download of a file failed (until it is started again)."""
        return (language, accuracy) in self._failed

    def _on_progress(self, key: tuple[str, Accuracy], received: int) -> None:
        going = self._going.get(key)
        if going is not None:
            going.received = received
            self._changed(key)

    def _on_finished(self, key: tuple[str, Accuracy], error: DownloadError | None) -> None:
        if self._going.pop(key, None) is None:
            return
        if error is not None:
            language, accuracy = key
            logger.warning("Could not download the file of %s for %s accuracy: %s", language, accuracy.value, error)
            self._failed.add(key)
        self._changed(key)

    def _changed(self, key: tuple[str, Accuracy]) -> None:
        language, accuracy = key
        self.emit("changed", language, accuracy.value)
