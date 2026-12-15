"""Tesseract, the program that reads the text of an image: run apart, so the window never waits and it can be stopped.

Penfold asks it how each page it reads is turned, to turn it upright first if it is sure (recognition.py), and then for
a text-only PDF of it (text_layers.py): a PDF of one page with only the text it found, invisible, each word where it is
on the image.
"""

import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

from penfold.document.pages import FULL_TURN
from penfold.errors import PenfoldError

PROGRAM = "tesseract"
# The language Tesseract has that is not one: the one it uses to tell how a page is turned.
ORIENTATION_DATA = "osd"
# What Tesseract says when a page has too little text to tell how it is turned (it ends badly then).
TOO_LITTLE_TEXT = b"Too few characters"
# How sure Tesseract has to be of how a page is turned to turn it (measured 2026-12-15 on pages drawn at 300 pixels per
# inch: it got all of them right, about 2.4 sure with one line of text, 4.8 with two, 7 with three, 20 to 24 on a full
# page; wrong only on pages drawn too small to read, and then at most 2.5 sure). A page with little text stays as is.
SURE_ORIENTATION = 5.0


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


class _Run:
    """Tesseract run on one image, in a process of its own that can be stopped from another thread."""

    def __init__(self, arguments: list[str]) -> None:
        """Prepare running Tesseract with these arguments (the program first)."""
        self._arguments = arguments
        self._process: subprocess.Popen[bytes] | None = None
        self._stopped = threading.Event()
        self._lock = threading.Lock()

    def _run(self) -> subprocess.CompletedProcess[bytes] | None:
        """Run Tesseract until it ends and return how it ended; None if it was stopped.

        Raises:
            RecognitionError: Tesseract cannot be run.
        """
        with self._lock:
            if self._stopped.is_set():
                return None
            try:
                self._process = subprocess.Popen(self._arguments, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            except OSError as error:
                raise RecognitionError(PROGRAM) from error
        output, errors = self._process.communicate()
        if self._stopped.is_set():
            return None
        return subprocess.CompletedProcess(self._arguments, self._process.returncode, output, errors)

    def stop(self) -> None:
        """Stop it, from any thread: run returns None."""
        with self._lock:
            self._stopped.set()
            if self._process is not None and self._process.poll() is None:
                self._process.terminate()


def _failure(ended: subprocess.CompletedProcess[bytes]) -> RecognitionError:
    """What went wrong when Tesseract ended badly: what it said, or how it ended."""
    message = ended.stderr.decode(errors="replace").strip() or f"{PROGRAM} ended with {ended.returncode}"
    return RecognitionError(message)


class Reading(_Run):
    """Tesseract reading one image into a text-only PDF."""

    def __init__(self, program: str, image: Path, language: str, resolution: int) -> None:
        """Prepare reading an image of some pixels per inch; the PDF goes next to it, with the same name."""
        self.pdf = image.with_suffix(".pdf")
        output = str(image.with_suffix(""))
        super().__init__(
            [program, str(image), output, "-l", language, "--dpi", str(resolution), "-c", "textonly_pdf=1", "pdf"]
        )

    def run(self) -> Path | None:
        """Read the image and return the text-only PDF; None if it was stopped (from another thread).

        Raises:
            RecognitionError: Tesseract could not read it.
        """
        ended = self._run()
        if ended is None:
            return None
        if ended.returncode != 0 or not self.pdf.is_file():
            raise _failure(ended)
        return self.pdf


@dataclass(frozen=True)
class Orientation:
    """How a page is turned, as Tesseract tells it from its text.

    Attributes:
        turn: how much to turn the page to have its text upright, in degrees clockwise (0, 90, 180 or 270).
        confidence: how sure Tesseract is; the more text, the surer (a page full of text, about 20; three lines, 7).
    """

    turn: int
    confidence: float

    @property
    def sure(self) -> bool:
        """Whether Tesseract is sure enough to turn the page."""
        return self.confidence >= SURE_ORIENTATION


class OrientationCheck(_Run):
    """Tesseract telling how one image is turned, from its text (orientation and script detection)."""

    def __init__(self, program: str, image: Path, resolution: int) -> None:
        """Prepare checking an image of some pixels per inch."""
        super().__init__([program, str(image), "-", "--dpi", str(resolution), "--psm", "0"])

    def run(self) -> Orientation | None:
        """Tell how the image is turned; turned by 0 and not sure if it has too little text to tell. None if stopped.

        Raises:
            RecognitionError: Tesseract could not check it.
        """
        ended = self._run()
        if ended is None:
            return None
        if ended.returncode != 0:
            if TOO_LITTLE_TEXT in ended.stderr:
                return Orientation(0, 0.0)
            raise _failure(ended)
        said = dict(line.split(": ", 1) for line in ended.stdout.decode(errors="replace").splitlines() if ": " in line)
        try:
            return Orientation(int(said["Rotate"]) % FULL_TURN, float(said["Orientation confidence"]))
        except (KeyError, ValueError) as error:
            raise RecognitionError(ended.stdout.decode(errors="replace").strip()) from error
