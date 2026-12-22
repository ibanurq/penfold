"""Files of languages for Tesseract, like those Penfold downloads, made from those it has (the tests never download).

And a download the tests move on by hand, in place of the one that connects; and programs that stand for Tesseract.
"""

import subprocess
import sys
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


def fake_tesseract(folder: Path, name: str, code: str) -> Path:
    """Write a program in Python that stands for Tesseract and return the path to run it by, as Tesseract is run.

    On Linux, the script itself: its first line has it run by the Python of the tests. Windows only runs programs and
    batch files: there, a batch file next to it runs it, and stopping the program ends the batch file, not the Python it
    started (see TAKING_LONG).
    """
    script = folder / f"{name}.py"
    script.write_text(f"#!{sys.executable}\n{code}", encoding="utf-8")
    if sys.platform == "win32":
        program = folder / f"{name}.cmd"
        program.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
    else:
        program = script
        program.chmod(0o755)
    return program


# For a stand-in for Tesseract that takes long: take_long() lets go of the folder it runs in and of where it writes,
# then waits. On Windows, the Python a batch file started outlives the batch file stopped. Penfold reads what Tesseract
# writes until it ends: that Python would keep it waiting for as long as it waits. And Tesseract runs in Penfold's
# temporary folder, which Windows does not let delete while a program runs in it: that Python, still there, would keep
# Penfold from deleting it. It leaves first, so that it is gone by the time Penfold stops reading.
TAKING_LONG = """\
import os
import time


def take_long():
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    for written in (1, 2):
        os.close(written)
    time.sleep(30)
"""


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
