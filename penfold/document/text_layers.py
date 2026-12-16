"""Recognized text: an invisible layer of text on top of a page, so that a scanned page can be searched.

Tesseract writes the text it reads on a page as a PDF of one page with only that text, invisible, each word where it is
on the page (a text-only PDF). Penfold puts that page on top of the page of the document, like tracing paper: what is
seen stays the same, and the text can be selected, copied, searched and underlined.

A page that was turned upright or straightened to be read is turned or straightened in the new version too, so that it
looks as it was read: turned with its own turn (/Rotate), straightened by turning how its content is drawn (its images
stay as they are, byte for byte).

The source PDFs are not changed while the document is open (sources.py): the text goes into a new version of each source
PDF, written apart, that the document reads from then on; undoing goes back to the version before.
"""

import contextlib
import math
import shutil
import tempfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

import pikepdf

from penfold.document.page_frame import PageFrame
from penfold.document.pages import FULL_TURN
from penfold.document.sources import SourceFile, SourceSpan, Spans, locate
from penfold.errors import DocumentOpenError, PenfoldError

VERSION_NAME = "version.pdf"
# The invisible font of Tesseract's text-only PDFs says its letters go from the baseline up the whole size of the text
# (/Ascent 1000, /Descent -1), so the boxes Poppler gives them leave out the tails of g, p or y and reach above the
# capitals: an underline crossed the tails, and a highlight went too high and left them out. With these, in thousandths
# of the size, as those of most fonts, the boxes go from the tails up to the capitals (measured on scans, 1.8).
INVISIBLE_FONT = "/GlyphLessFont"
LETTER_ASCENT = 900
LETTER_DESCENT = -200


class TextLayerError(PenfoldError):
    """The text recognized could not be put on the pages: a text-only PDF cannot be read, or a version written."""


@dataclass(frozen=True)
class TextLayer:
    """The text recognized on a page: Tesseract's text-only PDF of it, and how the page was turned to be read.

    Attributes:
        path: a PDF of one page with the text, the size of the page as it was read: its crop box, turned.
        turn: how the page was turned to be read, on top of its own turn, in degrees clockwise: the turn Penfold gives
            it (pages.Page.rotation), as it is read as it is shown, and the one that turned it upright, if any. In the
            new version, the page has it as its own too (write_with_text_layers).
        straighten: how many degrees counterclockwise the page was turned about its centre to be read straight (as
            draw_page does); in the new version, its content is drawn turned so.
    """

    path: Path
    turn: int = 0
    straighten: float = 0.0


def new_versions(spans: Spans, layers: Mapping[int, TextLayer]) -> dict[int, SourceFile]:
    """Write a new version of each source PDF with text layers on some of its pages, by their source index.

    Returns the new versions by the position of their source, to be read from (commands/text.py). They are written from
    the files of the spans, never from the PDFs the document has open, so this may run in any thread.

    Raises:
        TextLayerError: a text-only PDF cannot be read, or a version cannot be written.
    """
    by_source: dict[int, dict[int, TextLayer]] = {}
    for source_index, layer in layers.items():
        source, index = locate(spans, source_index)
        by_source.setdefault(source, {})[index] = layer
    versions: dict[int, SourceFile] = {}
    try:
        for source, pages in sorted(by_source.items()):
            versions[source] = _new_version(spans[source], pages)
    except TextLayerError:
        for version in versions.values():
            version.close()
        raise
    return versions


def _new_version(span: SourceSpan, layers: Mapping[int, TextLayer]) -> SourceFile:
    """Write a source PDF again with text layers on some of its pages (by their index in it), and open it.

    Raises:
        TextLayerError: a text-only PDF cannot be read, or the version cannot be written.
    """
    folder = Path(tempfile.mkdtemp(prefix="penfold-"))
    try:
        written = folder / VERSION_NAME
        write_with_text_layers(span, layers, written)
        return SourceFile(written, span.password, moved=True)
    except DocumentOpenError as error:
        raise TextLayerError(str(span.path)) from error
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def write_with_text_layers(span: SourceSpan, layers: Mapping[int, TextLayer], target: Path) -> None:
    """Write a source PDF to another file with a text layer on top of some of its pages, by their index in it.

    Each layer covers the crop box of its page, turned back from the way the page was read (its own turn and the turn
    of the layer). A page read with a turn keeps it as its own (/Rotate), so that it shows as it was read, its text
    upright: Poppler selects badly text that is turned within its page. The edit then takes Penfold's turn away from it
    (commands/text.py): the page looks the same, or upright if it was turned upright to be read. A page straightened to
    be read has its content drawn straightened, under the layer. The file keeps the encryption of the PDF, with its
    passwords and permissions, and its metadata as it is.

    Raises:
        TextLayerError: the PDF or a text-only PDF cannot be read, or the file cannot be written.
    """
    try:
        # The text-only PDFs stay open until the file is written: the text is copied from them then.
        with pikepdf.open(span.path, password=span.password) as pdf, contextlib.ExitStack() as texts:
            for index, layer in sorted(layers.items()):
                page = pdf.pages[index]
                if layer.straighten:
                    _straighten(pdf, page, layer.straighten)
                _put_layer(page, texts.enter_context(pikepdf.open(layer.path)), layer.turn)
            # The XMP metadata as it is: pikepdf would empty one that cannot be read (properties.settle_metadata).
            pdf.save(target, encryption=pdf.is_encrypted, fix_metadata_version=False)
    except (pikepdf.PdfError, OSError, ValueError, IndexError) as error:
        raise TextLayerError(str(span.path)) from error


def _put_layer(page: pikepdf.Page, text: pikepdf.Pdf, turn: int) -> None:
    """Put the text of a page's text-only PDF on top of it, like tracing paper.

    The text-only page shows the page as it was read: turned by its own turn, which placing it undoes (qpdf takes it
    into account), and then by Penfold's, which the text-only page undoes with a turn of its own the other way. The
    page then adds Penfold's turn to its own.
    """
    frame = PageFrame.of(page)
    text_page = text.pages[0]
    _fit_letters(text_page)
    text_page.obj.Rotate = (FULL_TURN - turn) % FULL_TURN
    page.add_overlay(text_page, pikepdf.Rectangle(*frame.crop_box))
    if turn:
        page.obj.Rotate = (frame.rotation + turn) % FULL_TURN


def _fit_letters(text_page: pikepdf.Page) -> None:
    """Have the letters of Tesseract's invisible font go as far above and below the baseline as the text it reads.

    Only the font's description changes: the text and where it is stay the same.
    """
    for descriptor in _invisible_font_descriptors(text_page.obj.get("/Resources")):
        descriptor.Ascent = LETTER_ASCENT
        descriptor.Descent = LETTER_DESCENT


def _invisible_font_descriptors(resources: object) -> Iterator[pikepdf.Dictionary]:
    """The descriptions of Tesseract's invisible font among the fonts of a text-only page's resources."""
    fonts = resources.get("/Font") if isinstance(resources, pikepdf.Dictionary) else None
    if not isinstance(fonts, pikepdf.Dictionary):
        return
    for _name, font in fonts.items():
        descendants = font.get("/DescendantFonts") if isinstance(font, pikepdf.Dictionary) else None
        if not isinstance(descendants, pikepdf.Array):
            continue
        for index in range(len(descendants)):  # pikepdf's types do not let an array be walked
            descendant = descendants[index]
            descriptor = descendant.get("/FontDescriptor") if isinstance(descendant, pikepdf.Dictionary) else None
            if isinstance(descriptor, pikepdf.Dictionary) and descriptor.get("/FontName") == INVISIBLE_FONT:
                yield descriptor


def _straighten(pdf: pikepdf.Pdf, page: pikepdf.Page, degrees: float) -> None:
    """Have the content of a page drawn turned some degrees counterclockwise about the centre of its crop box.

    Turns of the page itself (its own and Penfold's) do not change which way it looks turned: they turn it all.
    """
    left, bottom, right, top = PageFrame.of(page).crop_box
    x, y = (left + right) / 2, (bottom + top) / 2
    angle = math.radians(degrees)
    cos, sin = math.cos(angle), math.sin(angle)
    # Turn about (x, y): move it to the origin, turn, and move it back.
    matrix = (cos, sin, -sin, cos, x - cos * x + sin * y, y - sin * x - cos * y)
    page.contents_add(
        pikepdf.Stream(pdf, b"q " + " ".join(f"{value:.6f}" for value in matrix).encode() + b" cm\n"), prepend=True
    )
    page.contents_add(pikepdf.Stream(pdf, b"\nQ\n"))
