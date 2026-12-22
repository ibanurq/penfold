"""Tesseract, the program that reads the text of an image: run apart, so the window never waits and it can be stopped.

Penfold asks it how each page it reads is turned, to turn it upright first if it is sure (recognition.py), and then for
a text-only PDF of it (text_layers.py): a PDF of one page with only the text it found, invisible, each word where it is
on the image.
"""

import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

from penfold.document.pages import FULL_TURN
from penfold.errors import PenfoldError
from penfold.system import programs

PROGRAM = "tesseract"
# How the file Tesseract reads a language with ends, after the language's code.
MODEL_SUFFIX = ".traineddata"
# The language Tesseract has that is not one: the one it uses to tell how a page is turned.
ORIENTATION_DATA = "osd"
# What Tesseract says when a page has too little text to tell how it is turned (it ends badly then).
TOO_LITTLE_TEXT = b"Too few characters"
# How sure Tesseract has to be of how a page is turned to turn it (measured 2026-12-15 on pages drawn at 300 pixels per
# inch: it got all of them right, about 2.4 sure with one line of text, 4.8 with two, 7 with three, 20 to 24 on a full
# page; wrong only on pages drawn too small to read, and then at most 2.5 sure). A page with little text stays as is.
SURE_ORIENTATION = 5.0
# How long Tesseract may take to say its version, in seconds: it takes hundredths, and About waits for it.
VERSION_WAIT = 5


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
    program = programs.find_program(PROGRAM)
    if program is None:
        raise TesseractMissingError(PROGRAM)
    return program


def version(program: str) -> str | None:
    """Tesseract's version ("5.5.0"), for whoever looks into a problem; None if it does not say it."""
    try:
        asked = programs.start_program([program, "--version"])
    except OSError:
        return None
    try:
        written, errors = asked.communicate(timeout=VERSION_WAIT)
    except subprocess.TimeoutExpired:
        asked.kill()
        asked.communicate()
        return None
    # "tesseract 5.5.0" first, then the versions of its libraries; in its output (Tesseract 4, in its errors).
    words = (written or errors).decode(errors="replace").split()
    return words[1] if len(words) > 1 and words[0] == PROGRAM else None


def installed_languages(program: str) -> set[str]:
    """The languages Tesseract can read, by their codes ("eng", "spa"): those that come with it.

    Raises:
        RecognitionError: Tesseract does not say.
    """
    data_folder = programs.tessdata_folder()
    places = _Places(data_folder)
    try:
        listing = programs.start_program([program, "--list-langs", *places.data_arguments(data_folder)], places.folder)
        listed, _errors = listing.communicate()
    except OSError as error:
        raise RecognitionError(PROGRAM) from error
    if listing.returncode != 0:
        raise RecognitionError(PROGRAM)
    # The first line says where they are; then one code a line.
    codes = {line.strip() for line in listed.decode(errors="replace").splitlines()[1:]}
    return {code for code in codes if code and code != ORIENTATION_DATA}


def check_language(language: str, data_folder: Path | None = None) -> str:
    """Make sure Tesseract is installed and can read a language; return where it is.

    data_folder is where the file of the language is, if not in Tesseract's own folder (a file downloaded).

    Raises:
        TesseractMissingError: it is not installed.
        LanguageMissingError: it cannot read that language.
        RecognitionError: it does not say what it can read.
    """
    program = find_program()
    if data_folder is not None:
        has_it = (data_folder / f"{language}{MODEL_SUFFIX}").is_file()
    else:
        has_it = language in installed_languages(program)
    if not has_it:
        raise LanguageMissingError(language)
    return program


class _Places:
    r"""Where Tesseract runs, and the paths it is given from there: without the folders that hold what it reads.

    On Windows, Tesseract takes its arguments in the system's old code page, and then reads some of its paths as if
    they were UTF-8: one with a letter such as the ñ of a user's own folder (C:\Users\Iñaki) fails ("Illegal byte
    sequence"), and one with a letter that code page lacks could not even be given. The folder a program runs in goes
    to Windows apart, with any letter: run in the deepest folder that holds all it reads and writes, Tesseract is given
    only the paths from there, with the names Penfold gives (Temp\penfold-…\page-1.ppm and penfold\tessdata\fast).
    """

    def __init__(self, *folders: Path | None) -> None:
        """Find where to run Tesseract to reach these folders, leaving out None (a folder it finds by itself)."""
        # Their long names: Windows may give the temporary folder with short ones (C:\Users\INAKIP~1).
        resolved = [folder.resolve() for folder in folders if folder is not None]
        common = resolved[0] if resolved else None
        while common is not None and not all(folder.is_relative_to(common) for folder in resolved):
            # None past the root: on different drives, Tesseract runs in Penfold's folder, given the whole paths.
            common = None if common.parent == common else common.parent
        self.folder = common

    def path(self, path: Path) -> str:
        """How Tesseract, run in the folder, is given a path."""
        if self.folder is None:
            return str(path)
        return str(path.resolve().relative_to(self.folder))

    def data_arguments(self, data_folder: Path | None) -> list[str]:
        """How Tesseract is told where the files of the languages are; nothing if it finds them by itself (None)."""
        return [] if data_folder is None else ["--tessdata-dir", self.path(data_folder)]


class _Run:
    """Tesseract run on one image, in a process of its own that can be stopped from another thread."""

    def __init__(self, arguments: list[str], folder: Path | None) -> None:
        """Prepare running Tesseract with these arguments (the program first), in a folder (Penfold's own if None)."""
        self._arguments = arguments
        self._folder = folder
        self._process: programs.RunningProgram | None = None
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
                self._process = programs.start_program(self._arguments, self._folder)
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

    def __init__(
        self, program: str, image: Path, language: str, resolution: int, data_folder: Path | None = None
    ) -> None:
        """Prepare reading an image of some pixels per inch; the PDF goes next to it, with the same name.

        data_folder is where the file of the language is, if not in Tesseract's own folder (a file downloaded).
        """
        self.pdf = image.with_suffix(".pdf")
        data_folder = data_folder or programs.tessdata_folder()
        places = _Places(image.parent, data_folder)
        output = places.path(image.with_suffix(""))
        # A PDF asked for with its setting, not with Tesseract's "pdf" configuration file, which only sets it: that file
        # is in Tesseract's own folder, and not in that of the files downloaded.
        arguments = [program, places.path(image), output, "-l", language, "--dpi", str(resolution)]
        arguments += places.data_arguments(data_folder)
        super().__init__([*arguments, "-c", "textonly_pdf=1", "-c", "tessedit_create_pdf=1"], places.folder)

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
        data_folder = programs.tessdata_folder()
        places = _Places(image.parent, data_folder)
        arguments = [program, places.path(image), "-", "--dpi", str(resolution), "--psm", "0"]
        super().__init__([*arguments, *places.data_arguments(data_folder)], places.folder)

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
