"""Recognizing the text of pages with Tesseract, in the background: what is read, what is left out, and stopping."""

import json
import re
import threading
import time
from pathlib import Path

import cairo
import pikepdf
import pytest
from gi.repository import GLib, Poppler

from penfold.document.page_frame import PageFrame
from penfold.document.sources import Spans
from penfold.document.text_layers import TextLayer, write_with_text_layers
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
from penfold.recognition.skew import straightening_angle
from penfold.recognition.tesseract import (
    SURE_ORIENTATION,
    LanguageMissingError,
    Orientation,
    OrientationCheck,
    Reading,
    RecognitionError,
    TesseractMissingError,
    check_language,
    find_program,
    installed_languages,
)
from penfold.rendering.renderer import draw_page
from penfold.system import programs
from tests.gtk_helpers import wait_until
from tests.model_files import TAKING_LONG, english_as, fake_tesseract
from tests.sample_pdfs import make_pdf, make_scanned_pdf, make_text_only_pdf, source_spans

LINES = ["Penfold reads scanned pages", "and finds their words"]
# Enough text for Tesseract to be sure how a page is turned.
PARAGRAPH = [
    "Penfold reads scanned pages and finds their words,",
    "turning upright the pages scanned upside down",
    "or on their side, and straightening the crooked ones,",
    "so that their text can be selected, copied",
    "and searched like the text of any other page.",
]
A4 = (595.0, 842.0)
# A pixel darker than this is ink.
DARK = 128
# How far, in points, the box of a letter read may stop short of its ink: the scan's edges are soft.
INK_MARGIN = 0.5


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
    monkeypatch.setattr(programs, "find_program", lambda _program: None)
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


def test_a_language_downloaded_is_looked_for_in_its_folder(tmp_path: Path) -> None:
    folder = english_as(tmp_path / "fast", "cat")
    assert check_language("cat", folder) == find_program()
    with pytest.raises(LanguageMissingError):
        check_language("eus", folder)
    with pytest.raises(LanguageMissingError):
        check_language("eng", tmp_path)  # not in Tesseract's folder: in the one given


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


def ink_from_top_to_bottom(page: Poppler.Page, left: float, right: float) -> tuple[float, float]:
    """How far down a page its ink goes between two places across: where it starts and ends, in points from the top."""
    scale = 4.0
    surface = draw_page(page, 0, scale)
    data, stride = surface.get_data(), surface.get_stride()
    columns = range(int(left * scale), int(right * scale))
    rows = [y for y in range(surface.get_height()) if any(data[y * stride + x * 4] < DARK for x in columns)]
    return rows[0] / scale, (rows[-1] + 1) / scale


def test_the_letters_read_cover_their_ink(tmp_path: Path) -> None:
    """On the page, the text read goes from the tails of q, p or y up to the capitals, as any other text does.

    So an underline goes under the tails, and a highlight covers them.
    """
    scan = make_scanned_pdf(tmp_path / "scan.pdf", [["The quiet typist"]])
    page = Poppler.Document.new_from_file(GLib.filename_to_uri(str(scan), None), None).get_page(0)
    image = tmp_path / "page.png"
    draw_page(page, 0, 150 / 72).write_to_png(str(image))
    text = Reading(find_program(), image, "eng", 150).run()
    assert text is not None
    version = tmp_path / "version.pdf"
    write_with_text_layers(source_spans(scan)[0], {0: TextLayer(text)}, version)
    read = Poppler.Document.new_from_file(GLib.filename_to_uri(str(version), None), None).get_page(0)
    words = read.get_text()
    _found, boxes = read.get_text_layout()
    start = words.index("typist")
    letters = boxes[start : start + len("typist")]
    top, bottom = min(box.y1 for box in letters), max(box.y2 for box in letters)
    ink_top, ink_bottom = ink_from_top_to_bottom(page, min(box.x1 for box in letters), max(box.x2 for box in letters))
    assert top <= ink_top
    assert bottom >= ink_bottom - INK_MARGIN


def test_tesseract_reads_with_a_language_downloaded(tmp_path: Path) -> None:
    # Only Tesseract's own folder has its "pdf" configuration file: the PDF is asked for without it.
    folder = english_as(tmp_path / "fast", "cat")
    pdf = Reading(find_program(), picture_of_scan(tmp_path), "cat", 150, folder).run()
    assert pdf is not None
    assert "Penfold reads scanned pages" in text_of(pdf)


def test_tesseract_reads_in_folders_whose_names_have_accents(tmp_path: Path) -> None:
    r"""As the user's own may be named (C:\Users\Iñaki on Windows), where the pages to read and the languages are.

    Penfold draws the pages to be read in the temporary folder, and keeps the languages downloaded in its data folder:
    both are in the user's own.
    """
    user = tmp_path / "Iñaki Peñalver"
    folder = english_as(user / "fast", "cat")
    scan = make_scanned_pdf(tmp_path / "scan.pdf", [LINES])
    page = Poppler.Document.new_from_file(GLib.filename_to_uri(str(scan), None), None).get_page(0)
    image = user / "page-1.ppm"
    write_picture(draw_page(page, 0, 150 / 72), image)
    assert check_language("cat", folder) == find_program()
    orientation = OrientationCheck(find_program(), image, 150).run()
    assert orientation is not None
    assert orientation.turn == 0
    pdf = Reading(find_program(), image, "cat", 150, folder).run()
    assert pdf is not None
    assert "Penfold reads scanned pages" in text_of(pdf)


# A stand-in for Tesseract that writes down the folder it runs in and what it is given, then does as Tesseract: tells
# how the page is turned (to "-") or writes the PDF (where its second argument says).
TELLING = """\
import json
import os
import sys
from pathlib import Path

arguments = sys.argv[1:]
Path(os.environ["TOLD"]).write_text(json.dumps([os.getcwd(), arguments]), encoding="utf-8")
if arguments[1] == "-":
    print("Rotate: 0\\nOrientation confidence: 9.0")
else:
    Path(arguments[1] + ".pdf").write_bytes(b"%PDF-1.7\\n")
"""


def test_tesseract_is_given_no_path_with_the_users_own_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    r"""Only the folder it runs in names it: on Windows, Tesseract reads the ñ of C:\Users\Iñaki wrong in a path.

    Penfold draws the page to read in the temporary folder, and keeps the languages downloaded in its data folder.
    """
    user = tmp_path / "Iñaki Peñalver"
    image = user / "AppData" / "Local" / "Temp" / "penfold-1" / "page-1.ppm"
    data_folder = user / "AppData" / "Local" / "penfold" / "tessdata" / "fast"
    image.parent.mkdir(parents=True)
    data_folder.mkdir(parents=True)
    image.write_bytes(b"P6\n1 1\n255\n\xff\xff\xff")
    told = tmp_path / "told.json"
    monkeypatch.setenv("TOLD", str(told))
    program = str(fake_tesseract(tmp_path, "telling-tesseract", TELLING))

    def where_and_what() -> tuple[Path, list[str]]:
        folder, arguments = json.loads(told.read_text(encoding="utf-8"))
        assert not [argument for argument in arguments if "Iñaki" in argument]
        return Path(folder), arguments

    assert OrientationCheck(program, image, 150).run() == Orientation(0, 9.0)
    folder, arguments = where_and_what()
    assert (folder / arguments[0]).resolve() == image.resolve()
    pdf = Reading(program, image, "cat", 150, data_folder).run()
    assert pdf == image.with_suffix(".pdf")
    assert pdf.is_file()  # Written where it was told, from the folder it ran in.
    folder, arguments = where_and_what()
    assert (folder / arguments[0]).resolve() == image.resolve()
    assert (folder / arguments[arguments.index("--tessdata-dir") + 1]).resolve() == data_folder.resolve()


def test_tesseract_is_told_where_its_own_languages_are_if_it_has_to_be(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As in the Penfold installed on Windows, in the user's own folder: it is told so whatever it is run for."""
    user = tmp_path / "Iñaki"
    temporary = user / "Temp"
    temporary.mkdir(parents=True)
    folder = english_as(user / "Penfold" / "tessdata", "eus")
    english_as(folder, "eng")
    monkeypatch.setattr(programs, "tessdata_folder", lambda: folder)
    assert installed_languages(find_program()) == {"eng", "eus"}  # Those of the folder, not those of Tesseract's own.
    pdf = Reading(find_program(), picture_of_scan(temporary), "eus", 150).run()
    assert pdf is not None
    assert "Penfold reads scanned pages" in text_of(pdf)
    # A language downloaded is still read from its folder.
    downloaded = english_as(user / "fast", "cat")
    assert Reading(find_program(), picture_of_scan(temporary), "cat", 150, downloaded).run() is not None
    with pytest.raises(RecognitionError):  # Without the one that tells how a page is turned.
        OrientationCheck(find_program(), picture_of_scan(temporary), 150).run()


def test_tesseract_says_its_version() -> None:
    said = tesseract.version(find_program())
    assert said is not None
    assert re.fullmatch(r"\d+\.\d+\S*", said)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("import sys\nprint('tesseract 4.1.1', file=sys.stderr)", "4.1.1"),  # Tesseract 4, in its errors
        ("print('another 1.0')", None),
        ("print()", None),
    ],
)
def test_the_version_is_what_the_program_says_after_its_name(tmp_path: Path, code: str, expected: str | None) -> None:
    assert tesseract.version(str(fake_tesseract(tmp_path, "tesseract", code))) == expected


def test_a_tesseract_that_does_not_say_its_version_is_not_waited_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tesseract, "VERSION_WAIT", 0.3)
    started = time.monotonic()
    assert tesseract.version(slow_program(tmp_path)) is None
    assert time.monotonic() - started < 10


def test_a_reading_stopped_before_it_starts_reads_nothing(tmp_path: Path) -> None:
    reading = Reading(find_program(), picture_of_scan(tmp_path), "eng", 150)
    reading.stop()
    assert reading.run() is None
    assert not reading.pdf.exists()


def slow_program(tmp_path: Path) -> str:
    """A program that takes long, standing for Tesseract."""
    return str(fake_tesseract(tmp_path, "slow-tesseract", f"{TAKING_LONG}\ntake_long()\n"))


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


def picture_of(tmp_path: Path, scan: Path) -> Path:
    """A PNG of the first page of a scan, drawn at 150 pixels per inch as Penfold draws it to be read."""
    page = Poppler.Document.new_from_file(GLib.filename_to_uri(str(scan), None), None).get_page(0)
    image = tmp_path / "page.png"
    draw_page(page, 0, 150 / 72).write_to_png(str(image))
    return image


@pytest.mark.parametrize(("turn", "upright"), [(0, 0), (90, 270), (180, 180), (270, 90)])
def test_tesseract_tells_how_a_page_is_turned(tmp_path: Path, turn: int, upright: int) -> None:
    """A page scanned turned clockwise is turned upright the other way."""
    image = picture_of(tmp_path, make_scanned_pdf(tmp_path / "scan.pdf", [PARAGRAPH], turn=turn))
    orientation = OrientationCheck(find_program(), image, 150).run()
    assert orientation is not None
    assert orientation.turn == upright
    assert orientation.sure


def test_tesseract_is_not_sure_of_a_page_with_little_text(tmp_path: Path) -> None:
    image = picture_of(tmp_path, make_pdf(tmp_path / "blank.pdf", page_count=1))
    assert OrientationCheck(find_program(), image, 150).run() == Orientation(0, 0.0)
    assert not Orientation(180, SURE_ORIENTATION - 0.1).sure


def test_a_check_stopped_tells_nothing(tmp_path: Path) -> None:
    check = OrientationCheck(slow_program(tmp_path), tmp_path / "page.png", 150)
    threading.Timer(0.3, check.stop).start()
    assert check.run() is None


def test_a_check_tesseract_cannot_do_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(RecognitionError, match="cannot read"):
        OrientationCheck(failing_program(tmp_path), tmp_path / "page.png", 150).run()
    talkative = fake_tesseract(tmp_path, "talkative-tesseract", 'print("Something else")\n')
    with pytest.raises(RecognitionError, match="Something else"):
        OrientationCheck(str(talkative), tmp_path / "page.png", 150).run()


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
    """A page scanned on its side, turned upright in Penfold, is read upright, and not turned more."""
    spans = source_spans(make_scanned_pdf(tmp_path / "scan.pdf", [PARAGRAPH], turn=90))
    outcome, _progress = recognize(spans, [PageToRead(0, turn=270)])
    try:
        assert "Penfold reads scanned pages" in text_of(outcome.versions[0].path)
        assert outcome.turned == {}
    finally:
        for version in outcome.versions.values():
            version.close()


def own_turn(path: Path, index: int = 0) -> int:
    with pikepdf.open(path) as pdf:
        return PageFrame.of(pdf.pages[index]).rotation


def test_a_page_upside_down_is_turned_upright_to_be_read(tmp_path: Path) -> None:
    spans = source_spans(make_scanned_pdf(tmp_path / "scan.pdf", [PARAGRAPH, PARAGRAPH], turn=180))
    outcome, _progress = recognize(spans, [PageToRead(0), PageToRead(1, turn=90)])
    try:
        # The second page is shown on its side: it turns a quarter more.
        assert outcome.turned == {0: 180, 1: 90}
        assert (own_turn(outcome.versions[0].path, 0), own_turn(outcome.versions[0].path, 1)) == (180, 180)
        assert "Penfold reads scanned pages" in text_of(outcome.versions[0].path)
    finally:
        for version in outcome.versions.values():
            version.close()


def test_a_page_with_little_text_is_not_turned(tmp_path: Path) -> None:
    spans = source_spans(make_scanned_pdf(tmp_path / "scan.pdf", [["Penfold"]], turn=180))
    outcome, _progress = recognize(spans, [PageToRead(0)])
    try:
        assert (outcome.recognized, outcome.turned, own_turn(outcome.versions[0].path)) == (1, {}, 0)
    finally:
        for version in outcome.versions.values():
            version.close()


def crookedness(path: Path, index: int = 0) -> float:
    """How crooked a page looks, as Penfold measures it to straighten it."""
    page = Poppler.Document.new_from_file(GLib.filename_to_uri(str(path), None), None).get_page(index)
    return straightening_angle(draw_page(page, 0, 150 / 72))


def test_a_crooked_scanned_page_is_straightened_to_be_read(tmp_path: Path) -> None:
    scan = make_scanned_pdf(tmp_path / "scan.pdf", [PARAGRAPH], tilt=2, turn=180)
    assert crookedness(scan) == pytest.approx(-2, abs=0.05)
    outcome, _progress = recognize(source_spans(scan), [PageToRead(0)])
    try:
        read = outcome.versions[0].path
        assert crookedness(read) == 0
        assert outcome.turned == {0: 180}
        assert "and straightening the crooked" in text_of(read)
    finally:
        for version in outcome.versions.values():
            version.close()


def test_a_page_that_is_not_scanned_is_not_straightened(tmp_path: Path) -> None:
    """A picture that does not fill the page may be crooked on purpose."""
    scan = make_scanned_pdf(tmp_path / "scan.pdf", [PARAGRAPH], tilt=2)
    with pikepdf.open(scan, allow_overwriting_input=True) as pdf:
        box = pdf.pages[0].mediabox
        left, bottom, right, top = (float(box[index]) for index in range(4))
        pdf.pages[0].MediaBox = [left, bottom - (top - bottom), right, top]
        pdf.save(scan)
    outcome, _progress = recognize(source_spans(scan), [PageToRead(0)])
    try:
        assert crookedness(outcome.versions[0].path) != 0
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
    code = 'import sys\n\nprint("cannot read", file=sys.stderr)\nsys.exit(1)\n'
    return str(fake_tesseract(tmp_path, "failing-tesseract", code))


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
