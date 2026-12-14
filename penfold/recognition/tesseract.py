"""Tesseract, the program that reads the text of an image: run apart, so the window never waits and it can be stopped.

Penfold asks it for a text-only PDF of each page it reads (text_layers.py): a PDF of one page with only the text it
found, invisible, each word where it is on the image.
"""

import shutil
import subprocess
import threading
from pathlib import Path

from penfold.errors import PenfoldError

PROGRAM = "tesseract"
# The language Tesseract has that is not one: the one it uses to tell how a page is turned.
ORIENTATION_DATA = "osd"


class TesseractMissingError(PenfoldError):
    """Tesseract is not installed (only when Penfold is run from its code: the Flatpak has it)."""


class LanguageMissingError(PenfoldError):
    """Tesseract does not have the data to read a language."""

    def __init__(self, language: str) -> None:
        """Name the language missing, by its Tesseract code ("spa")."""
        super().__init__(language)
        self.language = language


class RecognitionError(PenfoldError):
    """Tesseract could not read an image."""


def find_program() -> str:
    """Where Tesseract is.

    Raises:
        TesseractMissingError: it is not installed.
    """
    program = shutil.which(PROGRAM)
    if program is None:
        raise TesseractMissingError(PROGRAM)
    return program


def installed_languages(program: str) -> set[str]:
    """The languages Tesseract can read, by their codes ("eng", "spa").

    Raises:
        RecognitionError: Tesseract does not say.
    """
    try:
        listed = subprocess.run([program, "--list-langs"], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        raise RecognitionError(PROGRAM) from error
    # The first line says where they are; then one code a line.
    codes = {line.strip() for line in listed.stdout.splitlines()[1:]}
    return {code for code in codes if code and code != ORIENTATION_DATA}


def check_language(language: str) -> str:
    """Make sure Tesseract is installed and can read a language; return where it is.

    Raises:
        TesseractMissingError: it is not installed.
        LanguageMissingError: it cannot read that language.
        RecognitionError: it does not say what it can read.
    """
    program = find_program()
    if language not in installed_languages(program):
        raise LanguageMissingError(language)
    return program


class Reading:
    """Tesseract reading one image into a text-only PDF, in a process of its own that can be stopped."""

    def __init__(self, program: str, image: Path, language: str, resolution: int) -> None:
        """Prepare reading an image of some pixels per inch; the PDF goes next to it, with the same name."""
        self.pdf = image.with_suffix(".pdf")
        self._arguments = [
            program,
            str(image),
            str(image.with_suffix("")),
            "-l",
            language,
            "--dpi",
            str(resolution),
            "-c",
            "textonly_pdf=1",
            "pdf",
        ]
        self._process: subprocess.Popen[bytes] | None = None
        self._stopped = threading.Event()
        self._lock = threading.Lock()

    def run(self) -> Path | None:
        """Read the image and return the text-only PDF; None if it was stopped (from another thread).

        Raises:
            RecognitionError: Tesseract could not read it.
        """
        with self._lock:
            if self._stopped.is_set():
                return None
            try:
                self._process = subprocess.Popen(self._arguments, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            except OSError as error:
                raise RecognitionError(PROGRAM) from error
        _output, errors = self._process.communicate()
        if self._stopped.is_set():
            return None
        if self._process.returncode != 0 or not self.pdf.is_file():
            message = errors.decode(errors="replace").strip() or f"{PROGRAM} ended with {self._process.returncode}"
            raise RecognitionError(message)
        return self.pdf

    def stop(self) -> None:
        """Stop reading, from any thread: run returns None."""
        with self._lock:
            self._stopped.set()
            if self._process is not None and self._process.poll() is None:
                self._process.terminate()
