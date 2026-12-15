"""Recognizing the text of some pages, in a thread of its own: each page is drawn as a picture and read by Tesseract.

Pages that already have text are left out: only the others are read. A scanned page is drawn as sharp as its scan
(drawing it larger reads worse), at most 300 pixels per inch; any other page, at 300. Before reading a page, it is
turned upright if it is upside down or on its side and Tesseract is sure of it (tesseract.py), and then, if it is a
scanned page, straightened if it is crooked (skew.py): it is read as it will look. When it ends, cancelled or not, the
text of the pages read goes into new versions of their source PDFs (text_layers.py), turned and straightened as they
were read, for the window to put on the document as one edit (commands/text.py).
"""

import contextlib
import math
import tempfile
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import cairo
import pikepdf
from gi.repository import GLib, Poppler

from penfold.document.geometry import Size
from penfold.document.page_images import scan_resolution
from penfold.document.pages import FULL_TURN
from penfold.document.sources import SourceFile, Spans, locate
from penfold.document.text_layers import TextLayer, TextLayerError, new_versions
from penfold.errors import PenfoldError
from penfold.recognition.skew import straightening_angle
from penfold.recognition.tesseract import OrientationCheck, Reading, RecognitionError
from penfold.rendering.poppler_sources import PopplerSources
from penfold.rendering.renderer import POPPLER_DRAWING, draw_page

POINTS_PER_INCH = 72
# How sharp a page is drawn to be read, in pixels per inch: at most this (more is no better, and slower)…
MAX_RESOLUTION = 300
# …at least this, for a scan of a picture too small to read anyway…
MIN_RESOLUTION = 72
# …and with at most this many pixels, for a very large page (an A2 page at 300 pixels per inch has 35 million).
MAX_PIXELS = 40_000_000
BYTES_PER_RGB = 3


class _Stoppable[T](Protocol):
    """Tesseract run on a page (tesseract.py): it can be stopped from another thread, and then run returns None."""

    def run(self) -> T | None: ...

    def stop(self) -> None: ...


@dataclass(frozen=True)
class PageToRead:
    """A page of the document to recognize: its source index, and the turn Penfold gives it (it is read as shown)."""

    source_index: int
    turn: int = 0


@dataclass(frozen=True)
class Outcome:
    """How recognizing ended.

    Attributes:
        versions: the new versions of the source PDFs with the text of the pages read, by the position of their source;
            the one who gets them puts them on the document or closes them.
        turned: how much the pages turned upright are turned, by their source index, in degrees clockwise: in the new
            versions, on top of the turn they had (their own and Penfold's).
        recognized: how many pages were read.
        to_read: how many pages had no text and were to be read; 0 if all of them had text.
        cancelled: whether it was stopped before reading them all.
        error: what went wrong, if something did; the pages read before are kept.
    """

    versions: dict[int, SourceFile] = field(default_factory=dict)
    turned: dict[int, int] = field(default_factory=dict)
    recognized: int = 0
    to_read: int = 0
    cancelled: bool = False
    error: PenfoldError | None = None


def reading_resolution(scan: float | None, size: Size) -> int:
    """How sharp a page of a size (in points) is drawn to be read, in pixels per inch; scan, that of its scan if any."""
    resolution = MAX_RESOLUTION if scan is None else max(MIN_RESOLUTION, min(scan, MAX_RESOLUTION))
    width, height = size
    pixels = (width * resolution / POINTS_PER_INCH) * (height * resolution / POINTS_PER_INCH)
    if pixels > MAX_PIXELS:
        resolution *= math.sqrt(MAX_PIXELS / pixels)
    return max(1, math.floor(resolution))


class TextRecognition:
    """Recognizes the text of some pages in a thread of its own, saying how it goes, and can be cancelled.

    The functions it is given are called in the main thread: progress with the number of the page being read (from 1)
    and how many there are to read, before reading each; finished, once, with the outcome.
    """

    def __init__(  # noqa: PLR0913 (what to read, how, and whom to tell)
        self,
        program: str,
        spans: Spans,
        pages: Sequence[PageToRead],
        language: str,
        *,
        data_folder: Path | None = None,
        progress: Callable[[int, int], None],
        finished: Callable[[Outcome], None],
    ) -> None:
        """Prepare reading some pages of the sources (spans, as they are now) in a language, with Tesseract.

        data_folder is where the file of the language is, if not in Tesseract's own folder (a file downloaded).
        """
        self._program = program
        self._spans = spans
        self._pages = list(pages)
        self._language = language
        self._data_folder = data_folder
        self._progress = progress
        self._finished = finished
        self._cancelled = threading.Event()
        self._lock = threading.Lock()
        self._running: _Stoppable[object] | None = None
        self._thread = threading.Thread(target=self._work, name="penfold-recognition", daemon=True)

    def start(self) -> None:
        """Start reading, in the background."""
        self._thread.start()

    def cancel(self) -> None:
        """Stop reading as soon as possible: the pages read are kept, and finished is called all the same."""
        with self._lock:
            self._cancelled.set()
            if self._running is not None:
                self._running.stop()

    def _work(self) -> None:
        # Whatever happens, finished is called: the window waits for it.
        outcome = Outcome(error=RecognitionError("the recognition stopped unexpectedly"))
        try:
            outcome = self._recognize()
        finally:
            GLib.idle_add(_once, self._finished, outcome)

    def _recognize(self) -> Outcome:
        """Read the pages without text, one after another, and write the new versions with what was read."""
        with tempfile.TemporaryDirectory(prefix="penfold-") as folder, contextlib.ExitStack() as opened:
            pages = _Pages(self._spans, opened)
            try:
                to_read = [page for page in self._pages if not pages.has_text(page.source_index)]
            except RecognitionError as unreadable:
                return Outcome(error=unreadable)
            layers: dict[int, TextLayer] = {}
            problem: PenfoldError | None = None
            for number, page in enumerate(to_read, start=1):
                GLib.idle_add(_once, self._progress, number, len(to_read))
                try:
                    layer = self._read(pages, page, Path(folder) / f"page-{number}.ppm")
                except RecognitionError as failed:
                    problem = failed
                    break
                if layer is None:
                    break  # Cancelled.
                layers[page.source_index] = layer
            turned = {
                page.source_index: (layers[page.source_index].turn - page.turn) % FULL_TURN
                for page in to_read
                if page.source_index in layers and layers[page.source_index].turn != page.turn
            }
            versions: dict[int, SourceFile] = {}
            if layers:
                try:
                    versions = new_versions(self._spans, layers)
                except TextLayerError as not_written:
                    problem, layers = problem or not_written, {}
            cancelled = self._cancelled.is_set() and len(layers) < len(to_read)
            return Outcome(versions, turned if versions else {}, len(layers), len(to_read), cancelled, problem)

    def _read(self, pages: "_Pages", page: PageToRead, image: Path) -> TextLayer | None:
        """Draw a page as a picture, turn it upright and straighten it if need be, and have Tesseract read it.

        Returns what was read, with how the page was turned and straightened to be read; None if cancelled.

        Raises:
            RecognitionError: the page cannot be drawn, or Tesseract cannot tell how it is turned or read it.
        """
        index = page.source_index
        resolution = pages.resolution(index)
        try:
            turn, drawn = page.turn, pages.draw(index, page.turn, resolution, image)
            orientation = self._run(OrientationCheck(self._program, image, resolution))
            if orientation is None:
                return None
            if orientation.sure and orientation.turn:
                turn = (turn + orientation.turn) % FULL_TURN
                drawn = pages.draw(index, turn, resolution, image)
            angle = straightening_angle(drawn) if pages.is_scanned(index) else 0.0
            if angle:
                pages.draw(index, turn, resolution, image, straighten=angle)
            pdf = self._run(Reading(self._program, image, self._language, resolution, self._data_folder))
            return None if pdf is None else TextLayer(pdf, turn, angle)
        finally:
            image.unlink(missing_ok=True)

    def _run[T](self, run: "_Stoppable[T]") -> T | None:
        """Run Tesseract, unless cancelled; cancelling stops it. None if cancelled.

        Raises:
            RecognitionError: Tesseract could not do it.
        """
        with self._lock:
            if self._cancelled.is_set():
                return None
            self._running = run
        return run.run()


class _Pages:
    """The pages of the sources, read in the recognition's thread: with Poppler, and with pikepdf for their scans."""

    def __init__(self, spans: Spans, opened: contextlib.ExitStack) -> None:
        """Read the sources of these spans, keeping the PDFs pikepdf opens until the stack is closed."""
        self._spans = spans
        self._poppler = PopplerSources(lambda: spans)
        self._opened = opened
        self._pdfs: dict[int, pikepdf.Pdf] = {}

    def has_text(self, source_index: int) -> bool:
        """Whether a page has text already (anything but spaces).

        Raises:
            RecognitionError: Poppler cannot read the page.
        """
        with POPPLER_DRAWING:
            return bool(self._page(source_index).get_text().strip())

    def resolution(self, source_index: int) -> int:
        """How sharp a page is drawn to be read, in pixels per inch.

        Raises:
            RecognitionError: Poppler cannot read the page.
        """
        return reading_resolution(self._scan_resolution(source_index), self._page(source_index).get_size())

    def draw(
        self, source_index: int, turn: int, resolution: int, image: Path, *, straighten: float = 0.0
    ) -> cairo.ImageSurface:
        """Draw a page, turned on top of its own turn and straightened (see draw_page), into a picture file; return it.

        Raises:
            RecognitionError: Poppler cannot read the page, or the file cannot be written.
        """
        surface = draw_page(self._page(source_index), turn, resolution / POINTS_PER_INCH, straighten=straighten)
        try:
            write_picture(surface, image)
        except OSError as error:
            raise RecognitionError(str(image)) from error
        return surface

    def is_scanned(self, source_index: int) -> bool:
        """Whether a page is a scanned page: a picture covers almost all of it (page_images.py)."""
        return self._scan_resolution(source_index) is not None

    def _page(self, source_index: int) -> Poppler.Page:
        try:
            return self._poppler.page(source_index)
        except GLib.Error as error:
            raise RecognitionError(str(source_index)) from error

    def _scan_resolution(self, source_index: int) -> float | None:
        """How sharp the picture of a scanned page is (read with pikepdf); None for another page, or if unreadable."""
        source, index = locate(self._spans, source_index)
        try:
            if source not in self._pdfs:
                span = self._spans[source]
                self._pdfs[source] = self._opened.enter_context(pikepdf.open(span.path, password=span.password))
            return scan_resolution(self._pdfs[source].pages[index])
        except (pikepdf.PdfError, OSError):
            return None


def write_picture(surface: cairo.ImageSurface, path: Path) -> None:
    """Write a page drawn (RGB24) as a PPM file, which Tesseract reads.

    Not compressed: writing a PNG took a quarter of the time Tesseract takes to read a page, and the file lives only
    while it is read.

    Raises:
        OSError: the file cannot be written.
    """
    width, height, stride = surface.get_width(), surface.get_height(), surface.get_stride()
    pixels = bytes(surface.get_data())
    rgb = bytearray(width * height * BYTES_PER_RGB)
    for row in range(height):
        # Each pixel is four bytes, blue, green, red and one unused (cairo's RGB24 on little-endian computers).
        line = pixels[row * stride : row * stride + width * 4]
        start = row * width * BYTES_PER_RGB
        rgb[start : start + width * BYTES_PER_RGB : 3] = line[2::4]
        rgb[start + 1 : start + width * BYTES_PER_RGB : 3] = line[1::4]
        rgb[start + 2 : start + width * BYTES_PER_RGB : 3] = line[0::4]
    with path.open("wb") as file:
        file.write(f"P6\n{width} {height}\n255\n".encode())
        file.write(rgb)


def _once(function: Callable[..., None], *arguments: object) -> bool:
    """Call a function in the main loop, once."""
    function(*arguments)
    return GLib.SOURCE_REMOVE
