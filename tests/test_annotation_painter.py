"""Painting the annotations Penfold manages on the screen as they look once saved."""

from pathlib import Path

import cairo
import gi
import pytest

gi.require_version("Poppler", "0.18")
gi.require_foreign("cairo")
from gi.repository import Poppler  # noqa: E402

from penfold.document.annotations import Kind, default_style, new_annotation  # noqa: E402
from penfold.document.commands.annotations import AddAnnotations  # noqa: E402
from penfold.document.commands.pages import RotatePages  # noqa: E402
from penfold.document.document import OpenDocument  # noqa: E402
from penfold.document.saving import save  # noqa: E402
from penfold.rendering.annotation_painter import paint_annotations  # noqa: E402
from penfold.rendering.layout import ShownPage  # noqa: E402
from tests.sample_pdfs import make_pdf  # noqa: E402
from tests.test_appearance import A4, cloudy_shapes, every_kind, highlighters, restyled  # noqa: E402

SCALE = 2
# Pixels that differ more than this in a colour channel are counted as different (edges are smoothed differently).
TOLERANCE = 48
RED = (0.965, 0.38, 0.318)
# A cloud: a triangle pointing down.
CLOUD = ((300.0, 300.0), (500.0, 300.0), (400.0, 380.0))


def white_surface(size: tuple[float, float]) -> tuple[cairo.ImageSurface, cairo.Context]:
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, int(size[0] * SCALE), int(size[1] * SCALE))
    context = cairo.Context(surface)
    context.set_source_rgb(1, 1, 1)
    context.paint()
    context.scale(SCALE, SCALE)
    return surface, context


def differing_pixels(first: cairo.ImageSurface, second: cairo.ImageSurface) -> tuple[int, int]:
    """How many pixels differ, and how many are painted (not white) in either."""
    one, other = bytes(first.get_data()), bytes(second.get_data())
    different = painted = 0
    for offset in range(0, len(one), 4):
        a, b = one[offset : offset + 3], other[offset : offset + 3]
        if min(a) < 250 or min(b) < 250:
            painted += 1
            different += any(abs(x - y) > TOLERANCE for x, y in zip(a, b, strict=True))
    return different, painted


@pytest.mark.parametrize(("rotation", "formatted"), [(0, False), (90, False), (180, False), (270, False), (90, True)])
def test_the_screen_shows_what_is_saved(tmp_path: Path, rotation: int, *, formatted: bool) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "one.pdf", page_count=1))
    made = [*every_kind(0), *cloudy_shapes(0)]
    annotations = restyled(made) if formatted else made
    for annotation in annotations:
        document.execute(AddAnnotations(document, [annotation]))
    if rotation:
        document.execute(RotatePages(document, [0], rotation))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    page = ShownPage(0, A4, rotation)
    painted, context = white_surface(page.size)
    paint_annotations(context, page, annotations)
    saved, context = white_surface(page.size)
    Poppler.Document.new_from_file(target.as_uri(), None).get_page(0).render_for_printing(context)
    different, total = differing_pixels(painted, saved)
    assert total > 10_000  # Something is painted.
    assert different / total < 0.02


def black_lines(context: cairo.Context) -> None:
    """Two black bars, as lines of text, under the highlighters of highlighters()."""
    context.set_source_rgb(0, 0, 0)
    context.rectangle(60, 615, 460, 8)
    context.rectangle(60, 640, 460, 6)
    context.fill()


def pixel(surface: cairo.ImageSurface, x: float, y: float) -> tuple[int, ...]:
    """The red, green and blue of a point of the page."""
    surface.flush()
    offset = round(y * SCALE) * surface.get_stride() + round(x * SCALE) * 4
    blue, green, red = bytes(surface.get_data())[offset : offset + 3]
    return red, green, blue


def test_highlighters_are_painted_as_saved_multiplied_over_the_text(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "one.pdf", page_count=1))
    annotations = highlighters(0)
    document.execute(AddAnnotations(document, annotations))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    page = ShownPage(0, A4, 0)
    painted, context = white_surface(page.size)
    black_lines(context)
    paint_annotations(context, page, annotations)
    saved, context = white_surface(page.size)
    black_lines(context)
    Poppler.Document.new_from_file(target.as_uri(), None).get_page(0).render_for_printing(context)
    different, total = differing_pixels(painted, saved)
    assert different / total < 0.02
    for surface in (painted, saved):
        assert max(pixel(surface, 136, 619)) < 30  # The text under the rectangle stays black.
        assert max(pixel(surface, 425, 619)) < 30  # And under the crossing of the strokes.
        assert pixel(surface, 136, 630) == pytest.approx((249, 240, 107), abs=3)  # Yellow, over white.
        assert pixel(surface, 425, 625) == pixel(surface, 440, 630)  # Where they cross, no darker than one alone.


def test_nothing_is_left_on_the_way_from_one_annotation_to_the_next() -> None:
    """A text box leaves the point where its text starts: a circle or a cloud after it draws no line from there."""
    text_box = new_annotation(Kind.TEXT_BOX, 0, (100, 30, 300, 80), RED, "Iban", text="Text box")
    circle = new_annotation(Kind.CIRCLE, 0, (60, 300, 160, 360), RED, "Iban")
    cloud = new_annotation(
        Kind.POLYGON, 0, (300, 300, 500, 380), RED, "Iban", vertices=CLOUD, style=default_style(Kind.CLOUD)
    )
    page = ShownPage(0, A4, 0)
    after, context = white_surface(page.size)
    paint_annotations(context, page, [text_box, circle, cloud])
    before, context = white_surface(page.size)
    paint_annotations(context, page, [circle, cloud, text_box])  # Nothing after the text box.
    different, _painted = differing_pixels(after, before)
    assert different == 0


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_a_file_attachment_is_painted_as_saved_upright(tmp_path: Path, rotation: int) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "one.pdf", page_count=1))
    attached = tmp_path / "notes.txt"
    attached.write_bytes(b"notes")
    file = document.take_file(attached)
    annotations = [
        new_annotation(Kind.FILE_ATTACHMENT, 0, (x, 100, x + 20, 120), color, "Iban", file=file)
        for x, color in ((100, (0.976, 0.941, 0.42)), (200, RED), (300, (0.6, 0.757, 0.945)))
    ]
    document.execute(AddAnnotations(document, annotations))
    if rotation:
        document.execute(RotatePages(document, [0], rotation))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    page = ShownPage(0, A4, rotation)
    painted, context = white_surface(page.size)
    paint_annotations(context, page, annotations)
    saved, context = white_surface(page.size)
    Poppler.Document.new_from_file(target.as_uri(), None).get_page(0).render_for_printing(context)
    different, total = differing_pixels(painted, saved)
    assert total > 3 * 20 * 20 * SCALE * SCALE * 0.8  # Three squares are painted.
    assert different / total < 0.02
    document.close()
