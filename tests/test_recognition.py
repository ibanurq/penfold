"""Recognizing the text of pages with Tesseract, in the background: what is read, what is left out, and stopping."""

import threading
import time
from pathlib import Path

import cairo
import pikepdf
import pytest
from gi.repository import GLib, Poppler

from penfold.document.sources import Spans
from penfold.recognition import tesseract
from penfold.recognition.recognition import (
    MAX_PIXELS,
    MAX_RESOLUTION,
    MIN_RESOLUTION,
    Outcome,
    PageToRead,
    TextRecognition,
    reading_resolution,
    write_picture,
)
from penfold.recognition.tesseract import (
    LanguageMissingError,
    Reading,
    RecognitionError,
    TesseractMissingError,
    check_language,
    find_program,
    installed_languages,
)
from penfold.rendering.renderer import draw_page
from tests.gtk_helpers import wait_until
from tests.sample_pdfs import make_pdf, make_scanned_pdf, make_text_only_pdf, source_spans

LINES = ["Penfold reads scanned pages", "and finds their words"]
A4 = (595.0, 842.0)


def text_of(path: Path, index: int = 0) -> str:
    document = Poppler.Document.new_from_file(GLib.filename_to_uri(str(path.resolve()), None), None)
    return str(document.get_page(index).get_text())


@pytest.mark.parametrize(
    ("scan", "expected"),
    [(None, MAX_RESOLUTION), (200.4, 200), (600.0, MAX_RESOLUTION), (20.0, MIN_RESOLUTION)],
)
def test_a_page_is_read_as_sharp_as_its_scan(scan: float | None, expected: int) -> None:
    assert reading_resolution(scan, A4) == expected


def test_a_very_large_page_is_read_less_sharp() -> None:
    a0 = (2384.0, 3370.0)
    resolution = reading_resolution(None, a0)
    assert resolution < MAX_RESOLUTION
    assert (a0[0] * resolution / 72) * (a0[1] * resolution / 72) <= MAX_PIXELS


def test_a_page_drawn_is_written_as_a_ppm_picture(tmp_path: Path) -> None:
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, 3, 2)
    context = cairo.Context(surface)
    context.set_source_rgb(1, 1, 1)
    context.paint()
    for x, color in enumerate([(1, 0, 0), (0, 1, 0), (0, 0, 1)]):
        context.set_source_rgb(*color)
        context.rectangle(x, 1, 1, 1)
        context.fill()
    surface.flush()
    write_picture(surface, tmp_path / "page.ppm")
    white, red, green, blue = b"\xff\xff\xff", b"\xff\x00\x00", b"\x00\xff\x00", b"\x00\x00\xff"
    assert (tmp_path / "page.ppm").read_bytes() == b"P6\n3 2\n255\n" + white * 3 + red + green + blue


def test_without_tesseract_it_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tesseract.shutil, "which", lambda _program: None)
    with pytest.raises(TesseractMissingError):
        find_program()
    with pytest.raises(TesseractMissingError):
        check_language("eng")


def test_the_languages_tesseract_has() -> None:
    languages = installed_languages(find_program())
    assert {"eng", "spa"} <= languages
    assert "osd" not in languages  # It tells how pages are turned: not a language.
    assert check_language("spa") == find_program()
    with pytest.raises(LanguageMissingError) as missing:
        check_language("xyz")
    assert missing.value.language == "xyz"


def picture_of_scan(tmp_path: Path, turn: int = 0) -> Path:
    """A PNG of a scanned page with LINES, as Penfold draws it to be read."""
    scan = make_scanned_pdf(tmp_path / "scan.pdf", [LINES], turn=turn)
    page = Poppler.Document.new_from_file(GLib.filename_to_uri(str(scan), None), None).get_page(0)
    image = tmp_path / "page.png"
    draw_page(page, (360 - turn) % 360, 150 / 72).write_to_png(str(image))
    return image


def test_tesseract_reads_a_picture_into_a_text_only_pdf(tmp_path: Path) -> None:
    pdf = Reading(find_program(), picture_of_scan(tmp_path), "eng", 150).run()
    assert pdf is not None
    assert "Penfold reads scanned pages" in text_of(pdf)
    with pikepdf.open(pdf) as written:
        box = written.pages[0].mediabox
        assert (float(box[2]), float(box[3])) == pytest.approx((419.52, 297.6), abs=0.5)


def test_a_reading_stopped_before_it_starts_reads_nothing(tmp_path: Path) -> None:
    reading = Reading(find_program(), picture_of_scan(tmp_path), "eng", 150)
    reading.stop()
    assert reading.run() is None
    assert not reading.pdf.exists()


def slow_program(tmp_path: Path) -> str:
    """A program that takes long, standing for Tesseract."""
    program = tmp_path / "slow-tesseract"
    program.write_text("#!/bin/sh\nexec sleep 30\n")
    program.chmod(0o755)
    return str(program)


def test_a_reading_is_stopped_while_it_runs(tmp_path: Path) -> None:
    reading = Reading(slow_program(tmp_path), tmp_path / "page.png", "eng", 150)
    threading.Timer(0.3, reading.stop).start()
    started = time.monotonic()
    assert reading.run() is None
    assert time.monotonic() - started < 10


def test_a_picture_tesseract_cannot_read_is_an_error(tmp_path: Path) -> None:
    broken = tmp_path / "page.png"
    broken.write_bytes(b"not a picture")
    with pytest.raises(RecognitionError):
        Reading(find_program(), broken, "eng", 150).run()


def recognize(
    spans: Spans, pages: list[PageToRead], program: str | None = None, *, cancel: bool = False
) -> tuple[Outcome, list[tuple[int, int]]]:
    """Recognize some pages and wait for the outcome, with the progress reported."""
    progress: list[tuple[int, int]] = []
    outcomes: list[Outcome] = []
    recognition = TextRecognition(
        program or find_program(),
        spans,
        pages,
        "eng",
        progress=lambda number, count: progress.append((number, count)),
        finished=outcomes.append,
    )
    recognition.start()
    if cancel:
        recognition.cancel()
    wait_until(lambda: bool(outcomes), timeout=60)
    return outcomes[0], progress


def test_the_pages_without_text_are_read_and_written_in_new_versions(tmp_path: Path) -> None:
    scan = make_scanned_pdf(tmp_path / "scan.pdf", [LINES, ["A second page"]])
    typed = make_text_only_pdf(tmp_path / "text.pdf", A4, "Typed", (10, 10))
    with pikepdf.open(scan, allow_overwriting_input=True) as pdf, pikepdf.open(typed) as text:
        pdf.pages.append(text.pages[0])
        pdf.save(scan)
    spans = source_spans(scan)
    outcome, progress = recognize(spans, [PageToRead(0), PageToRead(2), PageToRead(1)])
    try:
        assert (outcome.recognized, outcome.to_read, outcome.cancelled, outcome.error) == (2, 2, False, None)
        assert progress == [(1, 2), (2, 2)]
        [version] = outcome.versions.values()
        assert "Penfold reads scanned pages" in text_of(version.path, 0)
        assert "second page" in text_of(version.path, 1)
        assert text_of(version.path, 2) == text_of(scan, 2)  # It had text: left as it was.
    finally:
        for version in outcome.versions.values():
            version.close()


def test_a_page_is_read_as_it_is_shown(tmp_path: Path) -> None:
    """A page scanned on its side, turned upright in Penfold, is read upright."""
    spans = source_spans(make_scanned_pdf(tmp_path / "scan.pdf", [LINES], turn=90))
    outcome, _progress = recognize(spans, [PageToRead(0, turn=270)])
    try:
        assert "Penfold reads scanned pages" in text_of(outcome.versions[0].path)
    finally:
        for version in outcome.versions.values():
            version.close()


def test_when_every_page_has_text_nothing_is_read(tmp_path: Path) -> None:
    spans = source_spans(make_text_only_pdf(tmp_path / "text.pdf", A4, "Typed", (10, 10)))
    outcome, progress = recognize(spans, [PageToRead(0)])
    assert (outcome.recognized, outcome.to_read, outcome.versions, progress) == (0, 0, {}, [])


def test_cancelling_keeps_what_was_read(tmp_path: Path) -> None:
    spans = source_spans(make_scanned_pdf(tmp_path / "scan.pdf", [LINES, LINES]))
    outcome, _progress = recognize(spans, [PageToRead(0), PageToRead(1)], cancel=True)
    assert outcome.cancelled
    assert outcome.error is None
    assert outcome.recognized < outcome.to_read == 2
    assert len(outcome.versions) == (1 if outcome.recognized else 0)
    for version in outcome.versions.values():
        version.close()


def failing_program(tmp_path: Path) -> str:
    """A program that fails with a message, standing for Tesseract."""
    program = tmp_path / "failing-tesseract"
    program.write_text("#!/bin/sh\necho 'cannot read' >&2\nexit 1\n")
    program.chmod(0o755)
    return str(program)


def test_when_tesseract_fails_it_says_so(tmp_path: Path) -> None:
    spans = source_spans(make_scanned_pdf(tmp_path / "scan.pdf", [LINES]))
    outcome, _progress = recognize(spans, [PageToRead(0)], failing_program(tmp_path))
    assert isinstance(outcome.error, RecognitionError)
    assert "cannot read" in str(outcome.error)
    assert (outcome.recognized, outcome.versions) == (0, {})


def test_blank_pages_are_read_too(tmp_path: Path) -> None:
    spans = source_spans(make_pdf(tmp_path / "blank.pdf", page_count=1))
    outcome, _progress = recognize(spans, [PageToRead(0)])
    try:
        assert (outcome.recognized, outcome.error) == (1, None)
    finally:
        for version in outcome.versions.values():
            version.close()
