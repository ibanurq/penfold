"""Callouts: text boxes with a callout line (/IT /FreeTextCallout), read, drawn, saved and changed as text boxes."""

from dataclasses import replace
from pathlib import Path

import gi
import pikepdf
import pytest

gi.require_foreign("cairo")

from penfold.document.annotations import (  # noqa: E402
    Annotation,
    AnnotationGroup,
    Background,
    Hit,
    Kind,
    LineStyle,
    Style,
    Typeface,
    hit,
    managed_copy,
    new_annotation,
    read_annotations,
)
from penfold.document.callouts import (  # noqa: E402
    callout_bounds,
    framing_alone,
    joint,
    outside,
    rejoined,
    with_knee,
    with_tip,
)
from penfold.document.commands.annotations import AddAnnotations  # noqa: E402
from penfold.document.commands.pages import RotatePages  # noqa: E402
from penfold.document.document import OpenDocument  # noqa: E402
from penfold.document.reshaping import can_move, can_resize, moved  # noqa: E402
from penfold.document.saving import save  # noqa: E402
from penfold.rendering.text_box import redrawn, text_box_pdf, text_height, with_text  # noqa: E402
from tests.sample_pdfs import make_pdf, syntax_problems  # noqa: E402
from tests.test_appearance import floats  # noqa: E402

RED = (0.965, 0.38, 0.318)
A4 = (595.0, 842.0)
BOX = (200.0, 300.0, 400.0, 330.0)
# Its tip down and to the left of the box, its knee 12 points to the left of the middle of its left side.
CALLOUT = ((100.0, 400.0), (188.0, 315.0), (200.0, 315.0))


def callout(text: str = "Look here", *, style: Style | None = None) -> Annotation:
    """A callout as Penfold makes it: a text box with its line, drawn."""
    style = style or Style()
    left, top, right, _bottom = BOX
    box = (left, top, right, top + text_height(text, right - left, style.font_size))
    made = new_annotation(Kind.CALLOUT, 0, box, RED, "Iban", text=text, style=style, callout=CALLOUT)
    return rejoined(replace(made, drawing=text_box_pdf(text, (right - left, box[3] - top), RED, style)))


def read_one(tmp_path: Path, rect: list[float], **entries: object) -> Annotation:
    """Read a FreeText annotation of another program, made with these entries, on an A4 page."""
    path = make_pdf(tmp_path / "other.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        dictionary = pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.FreeText, Rect=pikepdf.Array(rect)
        )
        for key, value in entries.items():
            dictionary[f"/{key}"] = value
        pdf.pages[0].Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(dictionary)]))
        pdf.save(path)
    with pikepdf.open(path) as pdf:
        (read,) = read_annotations(pdf)
    return read


def users_callout(tmp_path: Path, **changes: object) -> Annotation:
    """A callout as the user's other program makes them: red in /DA, a white background in /C, Arial letters.

    A change to None takes that entry out.
    """
    entries: dict[str, object] = {
        "IT": pikepdf.Name("/FreeTextCallout"),
        "CL": pikepdf.Array([79.76, 515.555, 115.611, 495.996, 127.611, 495.996]),
        "RD": pikepdf.Array([47.851, 0, 0, 10.798]),
        "LE": pikepdf.Name("/OpenArrow"),
        "C": pikepdf.Array([1, 1, 1]),
        "DA": pikepdf.String("1 0 0 rg /F2 12 Tf"),
        "DS": pikepdf.String("font-family:Arial;font-size:12pt;color:#000000;"),
        "Contents": pikepdf.String("Globo"),
    }
    entries.update(changes)
    return read_one(tmp_path, [79.76, 486.996, 247.611, 515.794], **{k: v for k, v in entries.items() if v is not None})


def test_one_of_another_program_is_read_with_its_line_its_box_and_its_colour(tmp_path: Path) -> None:
    read = users_callout(tmp_path)
    assert (read.kind, read.subtype, read.group) == (Kind.CALLOUT, "FreeText", AnnotationGroup.TEXT_ELEMENTS)
    assert read.rectangle == pytest.approx((127.611, 842 - 504.996, 247.611, 842 - 486.996))  # /Rect less /RD.
    assert [value for point in read.callout for value in point] == pytest.approx(
        [79.76, 842 - 515.555, 115.611, 842 - 495.996, 127.611, 842 - 495.996]  # Tip, knee and joint.
    )
    assert read.color == (1.0, 0.0, 0.0)  # The red of its line and border, in /DA: its /C is its background.
    assert (read.style.background, read.style.border, read.style.font_size) == (Background.WHITE, True, 12.0)
    assert (read.style.typeface, read.foreign_look) == (Typeface.SANS, ())  # Arial, drawn as its twin.
    assert managed_copy(read).managed


def test_one_without_a_knee_gets_it_in_the_middle_of_its_line(tmp_path: Path) -> None:
    read = users_callout(tmp_path, CL=pikepdf.Array([80, 515, 128, 496]))
    tip, knee, where = read.callout
    assert knee == pytest.approx(((tip[0] + where[0]) / 2, (tip[1] + where[1]) / 2))  # It looks the same.


def test_what_penfold_cannot_draw_of_one_is_noted(tmp_path: Path) -> None:
    other_head = users_callout(tmp_path, LE=pikepdf.Name("/Circle"))
    assert "arrowheads" in other_head.foreign_look
    no_head = users_callout(tmp_path, LE=pikepdf.Name("/None"))
    assert "arrowheads" in no_head.foreign_look
    soft = users_callout(
        tmp_path,
        C=pikepdf.Array([1, 0.86, 0.86]),  # Penfold's tint of red, as its background.
        DA=pikepdf.String("0 G 1 0 0 RG /Helv 12 Tf"),  # The last colour of lines is the one.
    )
    assert (soft.color, soft.foreign_look) == ((1.0, 0.0, 0.0), ())
    plain = users_callout(tmp_path, C=pikepdf.Array([0.2, 0.4, 0.6]), DA=pikepdf.String("0 g /Helv 12 Tf"))
    assert (plain.color, plain.foreign_look) == ((0.2, 0.4, 0.6), ("fill colour",))  # As a text box's.
    without_background = users_callout(tmp_path, C=None, DA=pikepdf.String("1 0 0 RG /Helv 12 Tf"))
    assert (without_background.color, without_background.style.background) == ((1.0, 0.0, 0.0), Background.NONE)
    assert without_background.foreign_look == ()


def test_without_its_line_or_its_intent_it_is_a_text_box(tmp_path: Path) -> None:
    no_line = users_callout(tmp_path, CL=pikepdf.Array([1, 2, 3]))
    assert (no_line.kind, no_line.callout) == (Kind.TEXT_BOX, ())
    no_intent = users_callout(tmp_path, IT=pikepdf.Name("/FreeText"))
    assert (no_intent.kind, no_intent.callout) == (Kind.TEXT_BOX, ())


def test_its_line_joins_the_middle_of_the_side_facing_its_knee() -> None:
    assert joint(BOX, (150, 315)) == (200, 315)  # To its left.
    assert joint(BOX, (450, 100)) == (400, 315)  # To its right, even far above.
    assert joint(BOX, (300, 250)) == (300, 300)  # Just above it.
    assert joint(BOX, (210, 400)) == (300, 330)  # Just below it.
    assert joint(BOX, (395, 310)) == (400, 315)  # Inside, near its right side.


def test_when_its_box_changes_only_its_joint_moves() -> None:
    made = callout()
    taller = with_text(made, "A text long enough to need a few lines in a box as narrow as this one is", A4)
    assert taller.rectangle[3] > made.rectangle[3]
    assert taller.callout[:2] == made.callout[:2]  # The tip and the knee stay.
    assert taller.callout[2] == pytest.approx((200, (taller.rectangle[1] + taller.rectangle[3]) / 2))


def test_it_is_hit_on_its_line_and_in_its_box() -> None:
    made = callout()
    assert hit(made, 144, 357.5, 2) is Hit.ON  # On its line, halfway to its tip.
    assert hit(made, 300, 310, 2) is Hit.ON  # In its box.
    assert hit(made, 150, 330, 2) is Hit.NONE  # Beside its line.


def test_it_moves_with_its_line_and_stays_inside_its_page() -> None:
    made = callout()
    assert can_move(made)
    assert can_resize(made)  # Its tip, its knee and the sides of its box.
    shifted = moved(made, (10, -20), A4)
    assert shifted.callout == tuple((x + 10, y - 20) for x, y in made.callout)
    assert shifted.rectangle == pytest.approx((210, 280, 410, made.rectangle[3] - 20))
    kept_in = moved(made, (-150, 0), A4)  # Its tip stops at the edge of the page.
    assert kept_in.callout[0][0] == pytest.approx(0)
    assert callout_bounds(kept_in)[0] == pytest.approx(0)


def test_it_is_saved_as_the_standard_keeps_it(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "one.pdf", page_count=1))
    made = callout()
    document.execute(AddAnnotations(document, [made]))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    with pikepdf.open(target) as pdf:
        entry = pdf.pages[0].Annots[0]
        assert (str(entry.Subtype), str(entry.IT), str(entry.LE)) == ("/FreeText", "/FreeTextCallout", "/OpenArrow")
        assert floats(entry.CL) == pytest.approx(
            [100, 442, 188, 527, 200, 842 - made.callout[2][1]]  # From its tip to its knee and where it joins.
        )
        rect, margins = floats(entry.Rect), floats(entry.RD)
        box = (rect[0] + margins[0], rect[1] + margins[1], rect[2] - margins[2], rect[3] - margins[3])
        assert box == pytest.approx((200, 842 - made.rectangle[3], 400, 542), abs=0.002)
        assert (rect[0] < 100, rect[1] < 442) == (True, True)  # It holds its tip and its arrowhead.
        assert str(entry.DA) == "0 g /Helv 11 Tf"
        assert "/IC" in entry
        assert entry.AP.N.read_bytes().decode().endswith("/Box Do Q")  # The box over its line.
    assert syntax_problems(pikepdf.open(target)) == []
    with pikepdf.open(target) as pdf:
        (read,) = read_annotations(pdf)
    assert (read.kind, read.foreign_look) == (Kind.CALLOUT, ())
    assert read.rectangle == pytest.approx(made.rectangle, abs=0.002)
    assert [value for point in read.callout for value in point] == pytest.approx(
        [value for point in made.callout for value in point], abs=0.002
    )


def test_poppler_reads_it_as_a_text_box(tmp_path: Path) -> None:
    from gi.repository import Poppler

    document = OpenDocument.open(make_pdf(tmp_path / "one.pdf", page_count=1))
    document.execute(AddAnnotations(document, [callout()]))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    page = Poppler.Document.new_from_file(target.as_uri(), None).get_page(0)
    (mapping,) = page.get_annot_mapping()
    assert mapping.annot.get_annot_type().value_nick == "free-text"
    assert mapping.annot.get_contents() == "Look here"


@pytest.mark.parametrize(
    ("turned_before", "turned_after", "style"),
    [
        (0, 0, None),
        (90, 0, None),
        (0, 90, None),
        (0, 270, Style(font_size=14, background=Background.NONE, border=False)),
        (0, 0, Style(line_style=LineStyle.CLOUDY)),
        (90, 0, Style(line_style=LineStyle.CLOUDY, background=Background.NONE)),
    ],
)
def test_the_screen_shows_what_is_saved(
    tmp_path: Path, turned_before: int, turned_after: int, style: Style | None
) -> None:
    from gi.repository import Poppler

    from penfold.rendering.annotation_painter import paint_annotations
    from penfold.rendering.layout import ShownPage
    from tests.test_annotation_painter import differing_pixels, white_surface

    document = OpenDocument.open(make_pdf(tmp_path / "one.pdf", page_count=1))
    if turned_before:
        document.execute(RotatePages(document, [0], turned_before))
    made = redrawn(replace(callout(style=style), text_turn=turned_before))
    if turned_before:  # Upright on the page as turned then: its box across the page.
        left, top, right, bottom = made.rectangle
        made = redrawn(rejoined(replace(made, rectangle=(left, top, left + bottom - top, top + right - left))))
    document.execute(AddAnnotations(document, [made]))
    if turned_after:
        document.execute(RotatePages(document, [0], turned_after))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    page = ShownPage(0, A4, (turned_before + turned_after) % 360)
    painted, context = white_surface(page.size)
    paint_annotations(context, page, [made])
    saved, context = white_surface(page.size)
    Poppler.Document.new_from_file(target.as_uri(), None).get_page(0).render_for_printing(context)
    different, total = differing_pixels(painted, saved)
    assert total > 300  # Its line at least.
    assert different / total < 0.05


def test_its_framing_alone_shows_while_its_box_is_written() -> None:
    alone = framing_alone(callout())
    assert (alone.managed, alone.text, alone.style.background, alone.style.border) == (
        True,
        "",
        Background.NONE,
        False,
    )
    assert alone.callout == callout().callout


def test_a_cloudy_one_shows_its_cloud_too_while_its_box_is_written() -> None:
    cloudy = Style(line_style=LineStyle.CLOUDY)
    alone = framing_alone(callout(style=cloudy))
    assert (alone.text, alone.style) == ("", cloudy)  # Its cloud, with the background inside it.


def test_a_cloudy_one_has_its_bumps_round_its_box_and_its_line_beside(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "one.pdf", page_count=1))
    made = callout(style=Style(line_style=LineStyle.CLOUDY))
    document.execute(AddAnnotations(document, [made]))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    left, top, right, bottom = made.rectangle
    margin = 6.9 / 1.6 + 1
    with pikepdf.open(target) as pdf:
        entry = pdf.pages[0].Annots[0]
        assert (str(entry.BE.S), str(entry.IT)) == ("/C", "/FreeTextCallout")
        rect, inner = floats(entry.Rect), floats(entry.RD)
        assert (rect[2] - inner[2], rect[3] - inner[3]) == pytest.approx((right, 842 - top), abs=1e-3)  # Its box.
        assert (inner[2], inner[3]) == pytest.approx((margin, margin), abs=1e-3)  # Its bumps, right and above.
        assert min(inner[0], inner[1]) > margin  # Its line, left and below.
        (read,) = read_annotations(pdf)
    assert (read.kind, read.style.cloudy, read.foreign_look) == (Kind.CALLOUT, True, ())
    assert read.rectangle == pytest.approx((left, top, right, bottom), abs=1e-3)
    assert syntax_problems(pikepdf.open(target)) == []


def test_its_tip_goes_anywhere_in_its_page() -> None:
    made = callout()
    pointed = with_tip(made, (50, 600), A4)
    assert list(pointed.callout) == [(50, 600), *made.callout[1:]]
    assert pointed.rectangle == made.rectangle
    assert with_tip(made, (-20, 900), A4).callout[0] == (0, 842)  # Kept in the page.


def test_its_knee_moves_its_joint_but_never_goes_into_its_box() -> None:
    made = callout()
    middle_y = (made.rectangle[1] + made.rectangle[3]) / 2
    above = with_knee(made, (300, 250), A4)
    assert list(above.callout) == [made.callout[0], (300, 250), (300, 300)]  # From the top of its box now.
    right = with_knee(made, (450, 320), A4)
    assert right.callout[2] == pytest.approx((400, middle_y))
    into = with_knee(made, (210, 310), A4)  # Inside, near its left side: it stops there.
    assert into.callout[1] == pytest.approx((200, 310))
    assert into.callout[2] == pytest.approx((200, middle_y))
    assert with_knee(made, (700, -5), A4).callout[1] == (595, 0)
    assert outside(BOX, (100, 100)) == (100, 100)


def test_a_box_grown_over_its_knee_takes_the_knee_to_its_edge() -> None:
    made = callout()
    tip, _knee, where = made.callout
    near = replace(made, callout=(tip, (300, 335), where))  # Just below the box.
    taller = with_text(near, "A text long enough to need a few lines in a box as narrow as this one is", A4)
    assert taller.callout[1] == pytest.approx((300, taller.rectangle[3]))  # On its bottom edge.
    assert taller.callout[2] == pytest.approx((300, taller.rectangle[3]))
