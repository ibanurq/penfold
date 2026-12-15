"""The languages Penfold reads, and the files Tesseract needs for each, which Penfold has or downloads.

Tesseract reads a language with a file for it, its model. Penfold has those of English and Spanish for normal accuracy
(Tesseract's own folder, where the program is); every other language, and high accuracy for any language, are
downloaded when the user asks, into a folder of Penfold's data: one for each accuracy. models.json says, for each
language, where its two files are and their size and fingerprint, so that Penfold knows them without connecting and
checks what it downloads (build-aux/make-model-list.py writes it).
"""

import enum
import functools
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

from gi.repository import GLib

from penfold.recognition.tesseract import MODEL_SUFFIX

logger = logging.getLogger(__name__)

LIST = Path(__file__).with_name("models.json")
# The languages Penfold has, for normal accuracy, without downloading anything (Tesseract's codes).
BUILT_IN = ("eng", "spa")
# What is left of a download stopped without deleting it (Penfold closed at once): hidden, and older than this.
LEFTOVER_AGE = 60 * 60


class Accuracy(enum.Enum):
    """How carefully Tesseract reads: normal (its fast models) or high (its best ones, slower)."""

    NORMAL = "fast"
    HIGH = "best"


@dataclass(frozen=True)
class ModelFile:
    """The file of a language for an accuracy, to download: where it is, its size in bytes and its Git fingerprint."""

    url: str
    size: int
    fingerprint: str


@dataclass(frozen=True)
class _Listed:
    """What models.json says of an accuracy: where its files are ({language} in place of the language), and each one."""

    url: str
    files: dict[str, tuple[int, str]]


@functools.cache
def _listed() -> dict[Accuracy, _Listed]:
    """What models.json says, by accuracy."""
    listed = json.loads(LIST.read_text(encoding="utf-8"))
    return {
        accuracy: _Listed(
            listed[accuracy.value]["url"],
            {language: (file[0], file[1]) for language, file in listed[accuracy.value]["files"].items()},
        )
        for accuracy in Accuracy
    }


def languages() -> list[str]:
    """The languages Penfold can read, by their Tesseract codes ("cat", "chi_sim"), those it has included."""
    return list(_listed()[Accuracy.NORMAL].files)


def model_file(language: str, accuracy: Accuracy) -> ModelFile:
    """The file to download to read a language with an accuracy."""
    listed = _listed()[accuracy]
    size, fingerprint = listed.files[language]
    return ModelFile(listed.url.format(language=language), size, fingerprint)


def default_folder() -> Path:
    """Where Penfold keeps the files it downloads: in its data folder (in the Flatpak, its own)."""
    return Path(GLib.get_user_data_dir()) / "penfold" / "tessdata"


class Models:
    """The files Penfold has downloaded, in a folder for each accuracy, and those it has included."""

    def __init__(self, folder: Path | None = None) -> None:
        """Keep the files downloaded in this folder; in Penfold's data folder if None."""
        self._folder = default_folder() if folder is None else folder

    def path(self, language: str, accuracy: Accuracy) -> Path:
        """Where the file of a language for an accuracy is, once downloaded."""
        return self._folder / accuracy.value / f"{language}{MODEL_SUFFIX}"

    def has(self, language: str, accuracy: Accuracy) -> bool:
        """Whether Penfold has the file to read a language with an accuracy: included or downloaded."""
        if accuracy is Accuracy.NORMAL and language in BUILT_IN:
            return True
        return self.path(language, accuracy).is_file()

    def readable(self) -> list[str]:
        """The languages Penfold can read now: those included, and those downloaded."""
        return [language for language in languages() if self.has(language, Accuracy.NORMAL)]

    def downloaded(self, language: str) -> int:
        """How many bytes the files downloaded for a language take: those of both accuracies (0 if none)."""
        total = 0
        for accuracy in Accuracy:
            path = self.path(language, accuracy)
            if path.is_file():
                total += path.stat().st_size
        return total

    def data_folder(self, language: str, accuracy: Accuracy) -> Path | None:
        """The folder from which Tesseract reads a language with an accuracy; None for its own (those included)."""
        if accuracy is Accuracy.NORMAL and language in BUILT_IN:
            return None
        return self.path(language, accuracy).parent

    def remove(self, language: str, accuracy: Accuracy | None = None) -> None:
        """Delete the files downloaded for a language: that of an accuracy, or both if None.

        Raises:
            OSError: a file cannot be deleted.
        """
        for each in Accuracy if accuracy is None else (accuracy,):
            self.path(language, each).unlink(missing_ok=True)

    def clear_leftovers(self) -> None:
        """Delete what is left of downloads stopped long ago without deleting it (Penfold was closed at once)."""
        now = time.time()
        for accuracy in Accuracy:
            folder = self._folder / accuracy.value
            try:
                for path in folder.glob(".*"):
                    if now - path.stat().st_mtime > LEFTOVER_AGE:
                        path.unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not clear what is left of downloads in %s", folder, exc_info=True)
