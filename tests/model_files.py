"""Files of languages for Tesseract, like those Penfold downloads, made from those it has (the tests never download).

And a download the tests move on by hand, in place of the one that connects.
"""

import subprocess
from collections.abc import Callable
from pathlib import Path

from penfold.network.download import DownloadError, RemoteFile
from penfold.recognition.tesseract import find_program


def english_as(folder: Path, language: str) -> Path:
    """Put Tesseract's English in a folder as the file of another language; return the folder."""
    listed = subprocess.run([find_program(), "--list-langs"], capture_output=True, text=True, check=True)
    # Its first line says where Tesseract's own files are: List of available languages in "/usr/share/…/tessdata/".
    own_folder = Path(listed.stdout.splitlines()[0].split('"')[1])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{language}.traineddata").write_bytes((own_folder / "eng.traineddata").read_bytes())
    return folder


class FakeDownload:
    """A download the test moves on by hand: progress, arriving (the file appears) or failing."""

    made: list["FakeDownload"]

    def __init__(  # noqa: D107 (as Download's)
        self,
        remote: RemoteFile,
        destination: Path,
        *,
        progress: Callable[[int, int], None],
        finished: Callable[[DownloadError | None], None],
    ) -> None:
        self.remote, self.destination = remote, destination
        self._progress, self._finished = progress, finished
        self.started = self.cancelled = False
        FakeDownload.made.append(self)

    def start(self) -> None:
        """As Download's: nothing to do."""
        self.started = True

    def cancel(self) -> None:
        """As Download's: noted."""
        self.cancelled = True

    def go_on(self, received: int) -> None:
        """Say that so many bytes were received."""
        self._progress(received, self.remote.size)

    def arrive(self, content: bytes = b"model") -> None:
        """Put the file in place, with this content, and say so."""
        self.destination.parent.mkdir(parents=True, exist_ok=True)
        self.destination.write_bytes(content)
        self._finished(None)

    def fail(self) -> None:
        """Say that the download failed."""
        self._finished(DownloadError("no connection"))
