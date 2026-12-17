"""Reading the annotations of a PDF for the side panel (ISO 32000-1, 12.5)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pikepdf
import pytest

from penfold.document.annotations import (
    TEXT_BOX_FONT_SIZE,
    Annotation,
    AnnotationGroup,
    Background,
    Hit,
    Kind,
    LineEnds,
    LineStyle,
    Style,
    Typeface,
    default_style,
    group_of,
    hit,
    managed_copy,
    new_annotation,
    read_annotations,
    topmost,
)
from penfold.document.pdf_values import date
from penfold.document.reshaping import moved
from tests.sample_pdfs import make_pdf, make_pdf_with_odd_annotations


def annotation(subtype: str, rect: list[float], **entries: object) -> pikepdf.Dictionary:
    dictionary = pikepdf.Dictionary({"/Type": pikepdf.Name.Annot, "/Subtype": pikepdf.Name(subtype)})
    dictionary["/Rect"] = pikepdf.Array(rect)
    for key, value in entries.items():
        dictionary[f"/{key}"] = value
    return dictionary


@pytest.fixture
def annotations(tmp_path: Path) -> list[Annotation]:
    path = make_pdf(tmp_path / "annotated.pdf", page_count=2)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        first = [
            annotation(
                "/Text",
                [100, 700, 120, 720],
                Contents=pikepdf.String("Check this"),
                T=pikepdf.String("Penfold"),
                C=pikepdf.Array([1, 1, 0]),
            ),
            annotation(
                "/Highlight",
                [72, 790, 300, 810],
                QuadPoints=pikepdf.Array([72, 810, 300, 810, 72, 790, 300, 790]),
                T=pikepdf.String("Ana"),
            ),
            annotation("/Link", [0, 0, 10, 10]),
            annotation("/Square", [300, 300, 200, 100], C=pikepdf.Array([0.5])),
        ]
        second = [annotation("/Ink", [10, 10, 50, 50], Contents=pikepdf.String("  Scribble  "))]
        pdf.pages[0].Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(item) for item in first]))
        pdf.pages[1].Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(item) for item in second]))
        pdf.save(path)
    with pikepdf.open(path) as pdf:
        return read_annotations(pdf)


def test_lists_notes_but_not_links(annotations: list[Annotation]) -> None:
    assert [(item.page, item.kind) for item in annotations] == [
        (0, Kind.HIGHLIGHT),
        (0, Kind.COMMENT),
        (0, Kind.RECTANGLE),
        (1, Kind.OTHER),
    ]


def test_positions_are_from_the_top_left_corner(annotations: list[Annotation]) -> None:
    highlight, comment, rectangle, _ink = annotations
    assert comment.rectangle == (100.0, 842.0 - 720, 120.0, 842.0 - 700)
    assert rectangle.rectangle == (200.0, 842.0 - 300, 300.0, 842.0 - 100)  # an inverted rectangle, put right
    assert highlight.quads == ((72.0, 842.0 - 810, 300.0, 842.0 - 790),)


def test_text_author_and_colour(annotations: list[Annotation]) -> None:
    highlight, comment, rectangle, ink = annotations
    assert (comment.text, comment.author, comment.color) == ("Check this", "Penfold", (1.0, 1.0, 0.0))
    assert highlight.author == "Ana"
    assert rectangle.color == (0.5, 0.5, 0.5)
    assert (ink.text, ink.subtype, ink.author) == ("Scribble", "Ink", "")
    # Read from the PDF, they are drawn by Poppler, even those Penfold wrote.
    assert not any(item.managed for item in annotations)


def test_each_knows_its_place_in_its_page(annotations: list[Annotation]) -> None:
    highlight, comment, rectangle, ink = annotations
    # The link is not listed, but it has its place among the page's annotations.
    assert [item.origin for item in (comment, highlight, rectangle, ink)] == [0, 1, 3, 0]


def test_a_new_annotation_is_managed_and_named() -> None:
    first = new_annotation(Kind.RECTANGLE, 3, (10, 20, 110, 70), (1.0, 0.0, 0.0), "  Iban ")
    second = new_annotation(Kind.ARROW, 3, (10, 20, 110, 70), (1.0, 0.0, 0.0), "", line=(10, 70, 110, 20))
    assert (first.subtype, first.page, first.author, first.managed) == ("Square", 3, "Iban", True)
    assert first.group is AnnotationGroup.SHAPES
    assert (second.author, second.line) == ("Penfold", (10, 70, 110, 20))  # no author in the preferences
    assert first.name.startswith("penfold-")
    assert first.name != second.name
    assert first.origin is None  # in no PDF yet
    assert first.created is not None
    assert first.created.tzinfo is not None


def test_new_annotations_look_as_in_0_6() -> None:
    assert default_style(Kind.HIGHLIGHT) == Style(opacity=0.75)
    assert default_style(Kind.RECTANGLE) == Style(opacity=1.0, line_width=1.0, filled=False, line_style=LineStyle.SOLID)
    assert default_style(Kind.FREEHAND) == Style(line_width=2.0)  # By hand, 1 point looks faint and shaky.
    assert default_style(Kind.POLYLINE) == Style(line_ends=LineEnds.NONE)  # No arrowheads until they are chosen.
    assert default_style(Kind.CLOUD) == Style(line_style=LineStyle.CLOUDY)  # A polygon with a cloudy line.
    assert new_annotation(Kind.HIGHLIGHT, 0, (0, 0, 9, 9), (1.0, 1.0, 0.0), "").style.opacity == 0.75
    bold = Style(line_width=4.0)
    assert new_annotation(Kind.CIRCLE, 0, (0, 0, 9, 9), (1.0, 1.0, 0.0), "", style=bold).style is bold


def test_penfold_makes_no_annotations_of_other_types() -> None:
    with pytest.raises(ValueError, match="type Other"):
        new_annotation(Kind.OTHER, 0, (0, 0, 10, 10), (0.0, 0.0, 0.0), "")
    with pytest.raises(ValueError, match="type PolygonCloud"):  # A cloud is a polygon with a cloudy line.
        new_annotation(Kind.CLOUD, 0, (0, 0, 10, 10), (0.0, 0.0, 0.0), "", vertices=((0, 0), (10, 0), (0, 10)))


def test_every_listed_type_has_a_group(annotations: list[Annotation]) -> None:
    assert [item.group for item in annotations] == [
        AnnotationGroup.TEXT_MARKUPS,
        AnnotationGroup.TEXT_ELEMENTS,
        AnnotationGroup.SHAPES,
        AnnotationGroup.SHAPES,  # a freehand drawing is a shape, though Penfold does not make them
    ]
    assert group_of(annotation("/Squiggly", [0, 0, 1, 1])) is AnnotationGroup.TEXT_MARKUPS
    # Stamps, images or not, go with the images (test_images.py, test_stamps.py).
    assert group_of(annotation("/Stamp", [0, 0, 1, 1])) is AnnotationGroup.IMAGES_AND_STAMPS
    assert group_of(annotation("/FileAttachment", [0, 0, 1, 1])) is AnnotationGroup.OTHERS
    assert group_of(annotation("/Link", [0, 0, 1, 1])) is None
    assert group_of(annotation("/Widget", [0, 0, 1, 1])) is None


def test_pdf_without_annotations(tmp_path: Path) -> None:
    with pikepdf.open(make_pdf(tmp_path / "plain.pdf")) as pdf:
        assert read_annotations(pdf) == []


def read_one(tmp_path: Path, subtype: str, **entries: object) -> Annotation:
    """Read an annotation of another program, made with these entries, on an A4 page."""
    path = make_pdf(tmp_path / "other.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.pages[0].Annots = pdf.make_indirect(
            pikepdf.Array([pdf.make_indirect(annotation(subtype, [100, 100, 200, 200], **entries))])
        )
        pdf.save(path)
    with pikepdf.open(path) as pdf:
        (read,) = read_annotations(pdf)
    return read


def test_the_look_of_other_programs_is_read(tmp_path: Path) -> None:
    square = read_one(
        tmp_path,
        "/Square",
        C=pikepdf.Array([1, 0, 0]),
        CA=0.4,
        BS=pikepdf.Dictionary(W=3, S=pikepdf.Name.D),
        IC=pikepdf.Array([1, 0.75, 0.75]),  # Penfold's soft red
        NM=pikepdf.String("abc"),
        CreationDate=pikepdf.String("D:20250102030405+01'00'"),
    )
    assert square.style == Style(opacity=0.4, line_width=3, line_style=LineStyle.DASHED, filled=True)
    assert (square.name, square.foreign_look) == ("abc", ())
    assert square.created == datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=1)))
    old = read_one(tmp_path, "/Circle", Border=pikepdf.Array([0, 0, 2]))
    assert (old.style.line_width, old.style.dashed, old.style.filled) == (2, False, False)


def test_a_text_box_with_its_colour_in_its_default_appearance_has_its_background_in_its_colour(tmp_path: Path) -> None:
    """As the user's other program makes them: red in /DA, a white background in /C, its letters black in /DS."""
    users = read_one(
        tmp_path,
        "/FreeText",
        DA=pikepdf.String("1 0 0 rg /F2 12 Tf"),
        C=pikepdf.Array([1, 1, 1]),
        DS=pikepdf.String("font-family:Arial;font-size:12pt;color:#000000;"),
    )
    assert (users.color, users.style.background, users.style.border) == ((1.0, 0.0, 0.0), Background.WHITE, True)
    assert users.foreign_look == ()  # Arial, drawn as its twin, Liberation Sans; and its white.
    soft = read_one(tmp_path, "/FreeText", DA=pikepdf.String("1 0 0 rg /Helv 12 Tf"), C=pikepdf.Array([1, 0.86, 0.86]))
    assert (soft.color, soft.style.background, soft.foreign_look) == ((1.0, 0.0, 0.0), Background.FAINT, ())
    typewriter = read_one(tmp_path, "/FreeText", DA=pikepdf.String("0 0 0 rg /Helv 12 Tf"), BS=pikepdf.Dictionary(W=0))
    assert (typewriter.color, typewriter.style.background, typewriter.style.border) == (None, Background.NONE, False)


def test_a_text_box_with_coloured_letters_keeps_them_its_letters_colour(tmp_path: Path) -> None:
    red_letters = read_one(
        tmp_path,
        "/FreeText",
        DA=pikepdf.String("1 0 0 rg /Helv 12 Tf"),
        DS=pikepdf.String("font: Helvetica 12pt; color: #FF0000"),
        C=pikepdf.Array([0, 0, 1]),
    )
    assert red_letters.color == (0.0, 0.0, 1.0)  # Its /C, as before: red is the colour of its letters.
    assert "font" in red_letters.foreign_look  # Red letters, which Penfold does not draw.


def test_numbers_written_wrong_in_a_text_box_s_default_appearance_are_left_out(tmp_path: Path) -> None:
    """As some programs write them ("1.2.3", "."): the letters take the default size, and such a colour is not read."""
    sized = read_one(tmp_path, "/FreeText", DA=pikepdf.String("/Helv 1.2.3 Tf 0 g"))
    assert sized.style.font_size == TEXT_BOX_FONT_SIZE
    colored = read_one(tmp_path, "/FreeText", DA=pikepdf.String("1 0 0 RG 0 0 . RG /Helv 10 Tf"))
    assert (colored.color, colored.style.font_size) == ((1.0, 0.0, 0.0), 10)  # The red before, not black.


@pytest.mark.parametrize(
    ("appearance", "style", "typeface"),
    [
        ("0 g /Helv 12 Tf", None, Typeface.SANS),
        ("0 g /Cour 12 Tf", None, Typeface.MONO),
        ("0 0 0 rg /F1 12 Tf", "font-family:Courier New;font-size:12pt;color:#000000;", Typeface.MONO),
        ("0 0 0 rg /F2 12 Tf", "font-family:Arial;font-size:12pt;color:#000000;", Typeface.SANS),
        ("0 g /F0 12 Tf", "font: Helvetica,sans-serif 12.0pt; text-align:left; color:#000000", Typeface.SANS),
        ("0 g /Helv 11 Tf", "font: 11pt 'Liberation Sans'; color: #000000", Typeface.SANS),
        ("0 g /Cour 11 Tf", "font: 11pt 'Liberation Mono'; color: #000000", Typeface.MONO),
        ("0 g /ABCDEF+ArialMT 12 Tf", None, Typeface.SANS),
    ],
)
def test_a_text_box_in_a_twin_of_penfold_s_fonts_is_drawn_in_it(
    tmp_path: Path, appearance: str, style: str | None, typeface: Typeface
) -> None:
    """Arial and Helvetica as Liberation Sans, Courier New and Courier as Liberation Mono: the same measures."""
    entries = {"DA": pikepdf.String(appearance)} | ({"DS": pikepdf.String(style)} if style else {})
    read = read_one(tmp_path, "/FreeText", **entries)
    assert (read.style.typeface, read.foreign_look) == (typeface, ())


def test_a_typewriter_s_box_grows_round_its_text_when_penfold_takes_it(tmp_path: Path) -> None:
    """As the user's other program makes them: Courier New, no border, its box just round its text."""
    typewriter = read_one(
        tmp_path,
        "/FreeText",
        IT=pikepdf.Name("/FreeTextTypewriter"),
        DA=pikepdf.String("0 0 0 rg /F1 12 Tf"),
        DS=pikepdf.String("font-family:Courier New;font-size:12pt;color:#000000;"),
        BS=pikepdf.Dictionary(W=0),
    )
    assert (typewriter.typewriter, typewriter.style.typeface, typewriter.foreign_look) == (True, Typeface.MONO, ())
    left, top, right, bottom = typewriter.rectangle
    copy = managed_copy(typewriter)
    grown = 7.5  # Its inner space and border, and a hair more.
    assert copy.rectangle == pytest.approx((left - grown, top - grown, right + grown, bottom + grown))
    assert not copy.typewriter
    assert managed_copy(copy) is copy  # Only once.
    plain = read_one(tmp_path, "/FreeText", DA=pikepdf.String("0 g /Helv 12 Tf"), BS=pikepdf.Dictionary(W=0))
    assert managed_copy(plain).rectangle == plain.rectangle  # Penfold's own too: its text has its inner space.


def test_the_highlighters_of_other_programs_stay_highlighters(tmp_path: Path) -> None:
    """As the user's other program makes them: a rectangle filled with its colour, and a wide freehand drawing."""
    multiply = pikepdf.Dictionary(W=0)
    area = read_one(
        tmp_path, "/Square", IT=pikepdf.Name("/Highlight"), IC=pikepdf.Array([0.4, 0.733, 0.416]), BS=multiply
    )
    assert (area.kind, area.highlighter, area.multiplied) == (Kind.RECTANGLE, True, True)
    assert (area.color, area.style.filled, area.foreign_look) == (
        (0.4, 0.733, 0.416),
        False,
        (),
    )  # Its fill: its colour.
    assert [hit(area, x, 700, 2) for x in (101, 150, 250)] == [Hit.ON, Hit.ON, Hit.NONE]  # Anywhere inside.
    marker = read_one(
        tmp_path,
        "/Ink",
        IT=pikepdf.Name("/InkHighlight"),
        C=pikepdf.Array([1, 0.933, 0.345]),
        BS=pikepdf.Dictionary(W=12),
        InkList=pikepdf.Array([pikepdf.Array([110, 150, 190, 150])]),
    )
    assert (marker.kind, marker.highlighter, marker.style.line_width, marker.foreign_look) == (
        Kind.FREEHAND,
        True,
        12.0,
        (),
    )
    assert managed_copy(marker).highlighter  # Changed, it stays one.
    square = read_one(tmp_path, "/Square", IC=pikepdf.Array([0.4, 0.733, 0.416]))
    assert (square.highlighter, square.multiplied) == (False, False)
    crossed = read_one(tmp_path, "/Square", IT=pikepdf.Name("/InkHighlight"))  # Another type's.
    assert not crossed.highlighter


def test_a_text_box_in_another_font_is_drawn_in_liberation_sans(tmp_path: Path) -> None:
    times = read_one(tmp_path, "/FreeText", DA=pikepdf.String("0 g /F1 12 Tf"), DS=pikepdf.String("font-family:Times"))
    assert (times.style.typeface, times.foreign_look) == (Typeface.SANS, ("font",))
    bold = read_one(
        tmp_path, "/FreeText", DA=pikepdf.String("0 g /Helv 12 Tf"), DS=pikepdf.String("font: bold 12pt Arial")
    )
    assert bold.foreign_look == ("font",)  # Bold, which Penfold does not draw.


def test_what_penfold_cannot_draw_again_is_noted(tmp_path: Path) -> None:
    cloudy = read_one(
        tmp_path,
        "/Circle",
        C=pikepdf.Array([1, 0, 0]),
        BE=pikepdf.Dictionary(S=pikepdf.Name.C, I=2),
        IC=pikepdf.Array([0, 0, 1]),
    )
    assert cloudy.foreign_look == ("bump size", "fill colour")
    vertices = pikepdf.Array([110, 190, 150, 150, 190, 170])
    open_cloud = read_one(tmp_path, "/PolyLine", Vertices=vertices, BE=pikepdf.Dictionary(S=pikepdf.Name.C))
    assert (open_cloud.foreign_look, open_cloud.only_moved) == (("cloudy border",), True)  # The standard has none.
    text_box = read_one(tmp_path, "/FreeText", DA=pikepdf.String("/TiRo 9 Tf 0 g"))  # Times
    assert (text_box.style.font_size, text_box.style.background, text_box.foreign_look) == (
        9,
        Background.NONE,
        ("font",),
    )
    helvetica = read_one(tmp_path, "/FreeText", DA=pikepdf.String("0 g /Helv 14 Tf"), IC=pikepdf.Array([1, 1, 0.9]))
    assert (helvetica.style.font_size, helvetica.style.background, helvetica.foreign_look) == (14, Background.FAINT, ())
    filled = read_one(tmp_path, "/FreeText", C=pikepdf.Array([0.5, 0.7, 1]))  # The colour, painted as background.
    assert (filled.style.background, filled.foreign_look) == (Background.FAINT, ("fill colour",))
    bubble = read_one(tmp_path, "/Text", Name=pikepdf.Name.Help)
    assert bubble.foreign_look == ("icon",)


def test_inner_margins_are_left_out_of_the_rectangle(tmp_path: Path) -> None:
    """As InDesign writes a rectangle: its line half a point inside its /Rect, the rest its inner margins (/RD)."""
    margins = pikepdf.Array([0.5, 0.5, 0.5, 0.5])
    white = {"IC": pikepdf.Array([1, 1, 1]), "DA": pikepdf.String("0 g /Helv 11 Tf")}  # A text box's background.
    for subtype, entries in (("/Square", {}), ("/Circle", {}), ("/FreeText", white)):
        read = read_one(tmp_path, subtype, C=pikepdf.Array([1, 0, 0]), RD=margins, **entries)
        assert (read.rectangle, read.foreign_look, read.only_moved) == ((100.5, 642.5, 199.5, 741.5), (), False)
    for subtype in ("/Square", "/Circle"):
        cloudy = read_one(tmp_path, subtype, BE=pikepdf.Dictionary(S=pikepdf.Name.C, I=1), RD=pikepdf.Array([5] * 4))
        assert cloudy.rectangle == (105.0, 647.0, 195.0, 737.0)  # The outline its bumps go round, in its margins.
        assert (cloudy.style.cloudy, cloudy.foreign_look, cloudy.only_moved) == (True, (), False)


def test_a_dimension_line_is_only_moved(tmp_path: Path) -> None:
    line = pikepdf.Array([110, 110, 190, 190])
    dimension = read_one(tmp_path, "/Line", L=line, IT=pikepdf.Name("/LineDimension"))
    assert (dimension.foreign_look, dimension.only_moved) == (("measurement",), True)
    measured = read_one(tmp_path, "/Line", L=line, Measure=pikepdf.Dictionary(Type=pikepdf.Name.Measure))
    assert measured.only_moved
    arrow = read_one(tmp_path, "/Line", L=line, IT=pikepdf.Name("/LineArrow"))  # A plain arrow, as PDF 2.0 says.
    assert (arrow.foreign_look, arrow.only_moved) == ((), False)


def test_a_dimension_line_is_clicked_where_it_draws_its_line(tmp_path: Path) -> None:
    """It draws its line /LL away from the points it measures (to the left from its start), joined by leader lines."""
    measured = {"L": pikepdf.Array([110, 110, 190, 110]), "IT": pikepdf.Name("/LineDimension"), "LLE": 5, "LLO": 2}
    above = read_one(tmp_path, "/Line", LL=20, **measured)  # Its points 732 down the page as shown, its line at 712.
    assert above.strokes == (
        ((110.0, 730.0), (110.0, 707.0)),
        ((190.0, 730.0), (190.0, 707.0)),
        ((110.0, 712.0), (190.0, 712.0)),
    )
    on = [hit(above, x, y, 2) for x, y in ((150, 713), (110, 720), (189, 708), (150, 732), (150, 700))]
    assert on == [Hit.ON, Hit.ON, Hit.ON, Hit.NONE, Hit.NONE]  # Its lines; not between its points, nor past its ends.
    below = read_one(tmp_path, "/Line", LL=-20, **measured)  # To the right from its start.
    assert (hit(below, 150, 752, 2), hit(below, 150, 712, 2)) == (Hit.ON, Hit.NONE)
    assert hit(moved(below, (10, 0), (595, 842)), 195, 752, 2) is Hit.ON  # Its lines move with it.
    plain = read_one(tmp_path, "/Line", L=measured["L"], IT=pikepdf.Name("/LineDimension"))  # Drawn on its points.
    assert (plain.strokes, hit(plain, 150, 732, 2)) == ((), Hit.ON)


def test_arrowheads_are_read_and_a_head_at_the_start_turns_the_line_round(tmp_path: Path) -> None:
    line = pikepdf.Array([110, 110, 190, 190])
    heads = {
        ("/None", "/OpenArrow"): (LineEnds.END, (110, 732, 190, 652), ()),
        ("/OpenArrow", "/None"): (LineEnds.END, (190, 652, 110, 732), ()),
        ("/OpenArrow", "/OpenArrow"): (LineEnds.BOTH, (110, 732, 190, 652), ()),
        ("/None", "/None"): (LineEnds.NONE, (110, 732, 190, 652), ()),
        ("/None", "/ClosedArrow"): (LineEnds.END, (110, 732, 190, 652), ("arrowheads",)),
    }
    for (start, end), (ends, shown, foreign) in heads.items():
        arrow = read_one(tmp_path, "/Line", L=line, LE=pikepdf.Array([pikepdf.Name(start), pikepdf.Name(end)]))
        assert (arrow.style.line_ends, arrow.line, arrow.foreign_look) == (ends, shown, foreign)


def test_a_managed_copy_keeps_its_name_and_creation(tmp_path: Path) -> None:
    read = read_one(tmp_path, "/Square", NM=pikepdf.String("abc"), CreationDate=pikepdf.String("D:2025"))
    copy = managed_copy(read)
    assert (copy.managed, copy.name, copy.created, copy.origin) == (True, "abc", read.created, read.origin)
    assert copy.modified is not None
    assert copy.modified.year >= 2026
    nameless = managed_copy(read_one(tmp_path, "/Circle"))
    assert nameless.name.startswith("penfold-")
    assert nameless.created == nameless.modified
    assert managed_copy(copy) is copy
    with pytest.raises(ValueError, match="cannot draw"):
        managed_copy(read_one(tmp_path, "/Ink"))


def test_squiggly_underlines_of_other_programs_can_be_changed(tmp_path: Path) -> None:
    squiggly = read_one(tmp_path, "/Squiggly", QuadPoints=pikepdf.Array([100, 200, 200, 200, 100, 180, 200, 180]))
    assert (squiggly.kind, squiggly.group) == (Kind.SQUIGGLY, AnnotationGroup.TEXT_MARKUPS)
    assert squiggly.quads[0] == pytest.approx((100, 642, 200, 662))
    assert managed_copy(squiggly).managed


@pytest.mark.parametrize(
    ("subtype", "entries"),
    [
        ("/Line", {}),
        ("/Line", {"L": pikepdf.Array([110, 110, 190])}),
        ("/Highlight", {}),
        ("/Underline", {"QuadPoints": pikepdf.Array([100, 200, 200, 200])}),
    ],
)
def test_marks_without_their_text_and_arrows_without_their_line_are_other_annotations(
    tmp_path: Path, subtype: str, entries: dict[str, object]
) -> None:
    """As some programs write them: without its marked text (/QuadPoints) or its line (/L), there is nothing to draw."""
    broken = read_one(tmp_path, subtype, C=pikepdf.Array([1, 0, 0]), **entries)
    assert (broken.kind, broken.subtype, broken.group, broken.drawable) == (
        Kind.OTHER,
        subtype[1:],
        group_of(annotation(subtype, [0, 0, 1, 1])),
        False,
    )
    with pytest.raises(ValueError, match="cannot draw"):
        managed_copy(broken)  # Nor is it given another colour, which would have Penfold draw it.


def test_freehand_drawings_of_other_programs_can_be_changed(tmp_path: Path) -> None:
    strokes = pikepdf.Array([pikepdf.Array([110, 190, 150, 150, 190, 170]), pikepdf.Array([120, 120]), pikepdf.Array()])
    freehand = read_one(tmp_path, "/Ink", InkList=strokes, BS=pikepdf.Dictionary(W=3), CA=0.5)
    assert (freehand.kind, freehand.group) == (Kind.FREEHAND, AnnotationGroup.SHAPES)
    assert freehand.strokes == (((110.0, 652.0), (150.0, 692.0), (190.0, 672.0)), ((120.0, 722.0),))  # None empty.
    assert freehand.style == Style(opacity=0.5, line_width=3)
    assert managed_copy(freehand).managed
    broken = read_one(tmp_path, "/Ink")  # Without strokes, there is nothing to draw.
    assert (broken.kind, broken.subtype) == (Kind.OTHER, "Ink")


def test_polylines_of_other_programs_can_be_changed(tmp_path: Path) -> None:
    vertices = pikepdf.Array([110, 190, 150, 150, 190, 170])
    polyline = read_one(tmp_path, "/PolyLine", Vertices=vertices, BS=pikepdf.Dictionary(W=2, S=pikepdf.Name.D), CA=0.5)
    assert (polyline.kind, polyline.group, polyline.foreign_look) == (Kind.POLYLINE, AnnotationGroup.SHAPES, ())
    assert polyline.vertices == ((110.0, 652.0), (150.0, 692.0), (190.0, 672.0))
    assert polyline.style == Style(opacity=0.5, line_width=2, line_style=LineStyle.DASHED, line_ends=LineEnds.NONE)
    assert managed_copy(polyline).managed
    head_first = read_one(tmp_path, "/PolyLine", Vertices=vertices, LE=pikepdf.Array([pikepdf.Name.OpenArrow]))
    assert head_first.style.line_ends is LineEnds.END  # The same polyline, from its end.
    assert head_first.vertices == ((190.0, 672.0), (150.0, 692.0), (110.0, 652.0))
    for broken in (read_one(tmp_path, "/PolyLine"), read_one(tmp_path, "/PolyLine", Vertices=pikepdf.Array([1, 2]))):
        assert (broken.kind, broken.subtype, broken.vertices) == (Kind.OTHER, "PolyLine", ())  # No line to draw.


def test_a_polyline_that_measures_is_noted(tmp_path: Path) -> None:
    vertices = pikepdf.Array([110, 190, 150, 150, 190, 170])
    dimension = read_one(tmp_path, "/PolyLine", Vertices=vertices, IT=pikepdf.Name("/PolyLineDimension"))
    assert dimension.foreign_look == ("measurement",)
    measured = read_one(tmp_path, "/PolyLine", Vertices=vertices, Measure=pikepdf.Dictionary(Type=pikepdf.Name.Measure))
    assert measured.foreign_look == ("measurement",)


def test_polygons_of_other_programs_can_be_changed(tmp_path: Path) -> None:
    coordinates = [110, 190, 150, 150, 190, 170]
    vertices = pikepdf.Array(coordinates)
    soft_red = pikepdf.Array([1, 0.75, 0.75])
    polygon = read_one(tmp_path, "/Polygon", Vertices=vertices, C=pikepdf.Array([1, 0, 0]), IC=soft_red, CA=0.5)
    assert (polygon.kind, polygon.group, polygon.foreign_look) == (Kind.POLYGON, AnnotationGroup.SHAPES, ())
    assert polygon.vertices == ((110.0, 652.0), (150.0, 692.0), (190.0, 672.0))
    assert polygon.style == Style(opacity=0.5, filled=True)
    assert managed_copy(polygon).managed
    closed = read_one(tmp_path, "/Polygon", Vertices=pikepdf.Array([*coordinates, 110, 190]))
    assert closed.vertices == polygon.vertices  # Its first vertex again at the end: it closes by itself.
    for broken in (
        read_one(tmp_path, "/Polygon"),
        read_one(tmp_path, "/Polygon", Vertices=pikepdf.Array([1, 2, 3, 4])),
    ):
        assert (broken.kind, broken.subtype, broken.vertices) == (Kind.OTHER, "Polygon", ())  # No area to draw.


def test_what_penfold_cannot_draw_of_a_polygon_is_noted(tmp_path: Path) -> None:
    vertices = pikepdf.Array([110, 190, 150, 150, 190, 170])
    area = read_one(tmp_path, "/Polygon", Vertices=vertices, IT=pikepdf.Name("/PolygonDimension"))
    assert area.foreign_look == ("measurement",)
    painted = read_one(tmp_path, "/Polygon", Vertices=vertices, C=pikepdf.Array([1, 0, 0]), IC=pikepdf.Array([0, 0, 1]))
    assert (painted.style.filled, painted.foreign_look) == (True, ("fill colour",))


def test_polygons_with_a_cloudy_border_are_clouds_that_can_be_changed(tmp_path: Path) -> None:
    coordinates = [110, 190, 150, 150, 190, 170]
    small_bumps = pikepdf.Dictionary(S=pikepdf.Name.C, I=1)
    cloud = read_one(
        tmp_path,
        "/Polygon",
        Vertices=pikepdf.Array(coordinates),
        BE=small_bumps,
        IT=pikepdf.Name("/PolygonCloud"),
        C=pikepdf.Array([1, 0, 0]),
        BS=pikepdf.Dictionary(W=2),
    )
    assert (cloud.kind, cloud.subtype, cloud.group) == (Kind.POLYGON, "Polygon", AnnotationGroup.SHAPES)
    assert cloud.vertices == ((110.0, 652.0), (150.0, 692.0), (190.0, 672.0))
    assert cloud.rectangle == (100.0, 642.0, 200.0, 742.0)  # Its /Rect: its bumps are there.
    cloudy = Style(line_width=2.0, line_style=LineStyle.CLOUDY)  # A cloud: its line is cloudy.
    assert (cloud.style, cloud.foreign_look, cloud.only_moved) == (cloudy, (), False)
    assert managed_copy(cloud).managed
    # Without its intent, it is a cloud all the same: its cloudy border draws it.
    assert read_one(tmp_path, "/Polygon", Vertices=pikepdf.Array(coordinates), BE=small_bumps).style.cloudy
    plain = read_one(tmp_path, "/Polygon", Vertices=pikepdf.Array(coordinates), IT=pikepdf.Name("/PolygonCloud"))
    assert (plain.style.line_style, plain.foreign_look) == (LineStyle.SOLID, ())  # The intent alone draws no bumps.


def test_what_penfold_cannot_draw_of_a_cloud_is_noted(tmp_path: Path) -> None:
    vertices = pikepdf.Array([110, 190, 150, 150, 190, 170])
    big = read_one(tmp_path, "/Polygon", Vertices=vertices, BE=pikepdf.Dictionary(S=pikepdf.Name.C, I=2))
    assert (big.style.cloudy, big.foreign_look, big.only_moved) == (True, ("bump size",), False)  # It takes Penfold's.
    dashed = read_one(
        tmp_path,
        "/Polygon",
        Vertices=vertices,
        BE=pikepdf.Dictionary(S=pikepdf.Name.C, I=1),
        BS=pikepdf.Dictionary(W=1, S=pikepdf.Name.D),
    )
    assert (dashed.style.line_style, dashed.foreign_look) == (LineStyle.CLOUDY, ("border style",))  # Not dashed.
    area = read_one(
        tmp_path,
        "/Polygon",
        Vertices=vertices,
        BE=pikepdf.Dictionary(S=pikepdf.Name.C, I=1),
        Measure=pikepdf.Dictionary(Type=pikepdf.Name.Measure),
    )
    assert (area.style.cloudy, area.only_moved) == (True, True)  # It would lose its measure.


def test_rectangles_with_a_cloudy_border_have_a_cloudy_line_and_can_be_changed(tmp_path: Path) -> None:
    small_bumps = pikepdf.Dictionary(S=pikepdf.Name.C, I=1)
    margins = pikepdf.Array([5, 5, 5, 5])
    cloudy = read_one(
        tmp_path, "/Square", BE=small_bumps, RD=margins, C=pikepdf.Array([1, 0, 0]), IC=pikepdf.Array([1, 0.75, 0.75])
    )
    assert (cloudy.kind, cloudy.foreign_look, cloudy.only_moved) == (Kind.RECTANGLE, (), False)
    assert cloudy.style == Style(line_style=LineStyle.CLOUDY, filled=True)
    big = read_one(tmp_path, "/Square", BE=pikepdf.Dictionary(S=pikepdf.Name.C, I=2), RD=margins)
    assert (big.style.cloudy, big.foreign_look, big.only_moved) == (True, ("bump size",), False)  # It takes Penfold's.
    dashed = read_one(tmp_path, "/Square", BE=small_bumps, BS=pikepdf.Dictionary(W=2, S=pikepdf.Name.D))
    assert (dashed.style.line_style, dashed.style.line_width, dashed.foreign_look) == (
        LineStyle.CLOUDY,
        2,
        ("border style",),
    )
    assert read_one(tmp_path, "/Square", BE=small_bumps).rectangle == (100.0, 642.0, 200.0, 742.0)  # No margins.


def test_text_boxes_with_a_cloudy_border_can_be_changed(tmp_path: Path) -> None:
    """As the user's other program writes them: the box 5 points inside the /Rect, the bumps in those margins."""
    cloudy = read_one(
        tmp_path,
        "/FreeText",
        BE=pikepdf.Dictionary(S=pikepdf.Name.C, I=1),
        RD=pikepdf.Array([5, 5, 5, 5]),
        C=pikepdf.Array([1, 1, 1]),
        DA=pikepdf.String("1 0 0 rg /F1 12 Tf"),
        DS=pikepdf.String("font-family:Arial;font-size:12pt;color:#000000;"),
    )
    assert (cloudy.kind, cloudy.foreign_look, cloudy.only_moved) == (Kind.TEXT_BOX, (), False)
    assert (cloudy.style.cloudy, cloudy.style.border, cloudy.style.background) == (True, True, Background.WHITE)
    assert cloudy.rectangle == (105.0, 647.0, 195.0, 737.0)  # Its box, inside its bumps.
    bare = read_one(tmp_path, "/FreeText", BE=pikepdf.Dictionary(S=pikepdf.Name.C), BS=pikepdf.Dictionary(W=0))
    assert (bare.style.border, bare.style.cloudy) == (False, False)  # Bumps of no line: no border.


def test_a_cloudy_text_box_is_on_its_bumps_too() -> None:
    box = new_annotation(Kind.TEXT_BOX, 0, (100, 100, 200, 150), (1.0, 0.0, 0.0), "", text="Text")
    cloudy = replace(box, style=Style(line_style=LineStyle.CLOUDY))
    assert (hit(box, 103, 125, 0), hit(cloudy, 103, 125, 0)) == (Hit.ON, Hit.ON)  # In its box.
    assert (hit(box, 96, 125, 0), hit(cloudy, 96, 125, 0)) == (Hit.NONE, Hit.ON)  # On its bumps, left of its box.
    assert hit(cloudy, 90, 125, 0) is Hit.NONE  # Beyond them.
    no_border = replace(box, style=Style(line_style=LineStyle.CLOUDY, border=False))
    assert hit(no_border, 96, 125, 0) is Hit.NONE


def test_pdf_dates() -> None:
    assert date(pikepdf.String("D:20261122103015Z")) == datetime(2026, 11, 22, 10, 30, 15, tzinfo=UTC)
    assert date(pikepdf.String("D:19990101120000-05'30'")) == datetime(
        1999, 1, 1, 12, tzinfo=timezone(-timedelta(hours=5, minutes=30))
    )
    assert date(pikepdf.String("D:2026")) == datetime(2026, 1, 1, tzinfo=UTC)
    assert date(pikepdf.String("D:20261399")) is None
    assert date(pikepdf.String("D:20261122103015+24'00'")) is None  # No time zone is a day or more off UTC.
    assert date(pikepdf.String("nonsense")) is None
    assert date(None) is None


def test_what_a_point_is_on() -> None:
    red = (1.0, 0.0, 0.0)
    square = new_annotation(Kind.RECTANGLE, 0, (100, 100, 200, 200), red, "")
    filled = new_annotation(Kind.CIRCLE, 0, (100, 100, 200, 200), red, "", style=Style(filled=True))
    arrow = new_annotation(Kind.ARROW, 0, (0, 0, 100, 100), red, "", line=(0, 0, 100, 100))
    marked = new_annotation(Kind.HIGHLIGHT, 0, (0, 0, 50, 20), red, "", quads=((0, 0, 50, 10), (0, 12, 30, 20)))
    drawn = new_annotation(
        Kind.FREEHAND, 0, (0, 0, 100, 100), red, "", strokes=(((0, 0), (100, 0), (100, 100)), ((50, 50),))
    )
    polyline = new_annotation(Kind.POLYLINE, 0, (0, 0, 100, 100), red, "", vertices=((0, 0), (100, 0), (100, 100)))
    polygon = new_annotation(Kind.POLYGON, 0, (0, 0, 100, 100), red, "", vertices=((0, 0), (100, 0), (100, 100)))
    assert [hit(square, x, 150, 2) for x in (99, 101, 150, 250)] == [Hit.ON, Hit.ON, Hit.INSIDE, Hit.NONE]
    assert (hit(filled, 150, 150, 2), hit(filled, 100, 150, 2), hit(filled, 105, 105, 2)) == (Hit.ON, Hit.ON, Hit.NONE)
    assert (hit(arrow, 52, 50, 2), hit(arrow, 60, 50, 2), hit(arrow, 104, 104, 2)) == (Hit.ON, Hit.NONE, Hit.NONE)
    assert (hit(marked, 40, 5, 2), hit(marked, 40, 15, 2)) == (Hit.ON, Hit.NONE)  # Between its lines, nothing.
    on_strokes = [hit(drawn, x, y, 2) for x, y in ((50, 2), (102, 50), (51, 52), (30, 70), (70, 30))]
    assert on_strokes == [Hit.ON, Hit.ON, Hit.ON, Hit.NONE, Hit.NONE]  # Its lines and its dot, not its inside.
    on_line = [hit(polyline, x, y, 2) for x, y in ((50, 2), (102, 50), (70, 30), (50, 50))]
    assert on_line == [Hit.ON, Hit.ON, Hit.NONE, Hit.NONE]  # Open: nothing from its end back to its start.
    on_polygon = [hit(polygon, x, y, 2) for x, y in ((50, 2), (51, 50), (70, 30), (30, 70))]
    assert on_polygon == [Hit.ON, Hit.ON, Hit.INSIDE, Hit.NONE]  # Closed: its line goes back to its start.
    filled_polygon = replace(polygon, style=Style(filled=True))
    assert (hit(filled_polygon, 70, 30, 2), hit(filled_polygon, 30, 70, 2)) == (Hit.ON, Hit.NONE)
    cloud = replace(polygon, style=default_style(Kind.CLOUD))
    on_cloud = [hit(cloud, x, y, 2) for x, y in ((50, -6), (50, -8), (70, 30), (30, 70))]
    assert on_cloud == [Hit.ON, Hit.NONE, Hit.INSIDE, Hit.NONE]  # Its bumps, outside its vertices, too.
    cloudy = replace(square, style=default_style(Kind.CLOUD))
    on_cloudy = [hit(cloudy, x, 150, 2) for x in (94, 92, 103, 150)]
    assert on_cloudy == [Hit.ON, Hit.NONE, Hit.ON, Hit.INSIDE]  # Its bumps, outside its rectangle, are its line.
    cloudy_circle = new_annotation(Kind.CIRCLE, 0, (100, 100, 200, 200), red, "", style=default_style(Kind.CLOUD))
    on_cloudy_circle = [hit(cloudy_circle, x, 150, 2) for x in (94, 92, 103, 150)]
    assert on_cloudy_circle == [Hit.ON, Hit.NONE, Hit.ON, Hit.INSIDE]  # Round its ellipse, likewise.


def test_a_polygon_that_crosses_itself_is_inside_where_it_is_filled() -> None:
    star = ((50, 0), (80, 100), (0, 35), (100, 35), (20, 100))  # Its middle is wound round twice: filled too.
    polygon = new_annotation(Kind.POLYGON, 0, (0, 0, 100, 100), (1.0, 0.0, 0.0), "", vertices=star)
    assert (hit(polygon, 50, 55, 0), hit(polygon, 50, 20, 0), hit(polygon, 5, 90, 0)) == (
        Hit.INSIDE,
        Hit.INSIDE,
        Hit.NONE,
    )


def test_the_one_most_hit_and_on_top_is_chosen(tmp_path: Path) -> None:
    red = (1.0, 0.0, 0.0)
    read = read_one(tmp_path, "/Square")
    first = new_annotation(Kind.RECTANGLE, 0, (0, 0, 9, 9), red, "")
    second = new_annotation(Kind.RECTANGLE, 0, (0, 0, 9, 9), red, "")
    annotations = [first, read, second]
    assert topmost(annotations, {0: Hit.ON, 1: Hit.ON, 2: Hit.ON}) is second
    assert topmost(annotations, {0: Hit.ON, 1: Hit.ON, 2: Hit.INSIDE}) is first  # On it beats inside it.
    assert topmost(annotations, {1: Hit.ON}) is read
    assert topmost(annotations, {0: Hit.NONE}) is None


def note(text: str, **entries: object) -> pikepdf.Dictionary:
    return annotation("/Text", [100, 700, 120, 720], Contents=pikepdf.String(text), **entries)


def test_replies_know_the_message_they_answer(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "conversation.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        first = pdf.make_indirect(note("Shall we check this paragraph?"))
        reply = pdf.make_indirect(note("Yes, this afternoon.", IRT=first))
        answer = pdf.make_indirect(note("Thanks.", IRT=reply, RT=pikepdf.Name.R))
        another = pdf.make_indirect(note("I changed the second sentence.", IRT=first))
        pdf.pages[0].Annots = pdf.make_indirect(pikepdf.Array([first, reply, answer, another]))
        pdf.save(path)
    with pikepdf.open(path) as pdf:
        read = sorted(read_annotations(pdf), key=lambda item: item.origin or 0)
    answered = [(item.key, item.in_reply_to) for item in read]
    assert answered == [("0:0", ""), ("0:1", "0:0"), ("0:2", "0:1"), ("0:3", "0:0")]


def test_grouped_annotations_do_not_answer_each_other(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "grouped.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        first = pdf.make_indirect(annotation("/Square", [100, 100, 200, 200]))
        grouped = pdf.make_indirect(annotation("/Circle", [100, 100, 200, 200], IRT=first, RT=pikepdf.Name.Group))
        pdf.pages[0].Annots = pdf.make_indirect(pikepdf.Array([first, grouped]))
        pdf.save(path)
    with pikepdf.open(path) as pdf:
        assert [item.in_reply_to for item in read_annotations(pdf)] == ["", ""]


def test_marks_and_review_states_are_not_listed(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "marked.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        first = pdf.make_indirect(note("Check this"))
        marked = note("", IRT=first, State=pikepdf.String("Marked"), StateModel=pikepdf.String("Marked"), F=30)
        accepted = note("", IRT=first, State=pikepdf.String("Accepted"), StateModel=pikepdf.String("Review"))
        pdf.pages[0].Annots = pdf.make_indirect(
            pikepdf.Array([first, pdf.make_indirect(marked), pdf.make_indirect(accepted)])
        )
        pdf.save(path)
    with pikepdf.open(path) as pdf:
        assert [item.text for item in read_annotations(pdf)] == ["Check this"]


def test_a_reply_to_what_is_not_listed_or_in_a_ring_starts_a_conversation(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "broken.pdf", page_count=2)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        link = pdf.make_indirect(annotation("/Link", [0, 0, 10, 10]))
        elsewhere = pdf.make_indirect(note("On the second page"))
        to_link = pdf.make_indirect(note("To a link", IRT=link))
        to_other_page = pdf.make_indirect(note("To another page", IRT=elsewhere))
        to_itself = pdf.make_indirect(note("To itself"))
        to_itself.IRT = to_itself
        ring_one = pdf.make_indirect(note("Ring one"))
        ring_two = pdf.make_indirect(note("Ring two", IRT=ring_one))
        ring_one.IRT = ring_two
        after_ring = pdf.make_indirect(note("After the ring", IRT=ring_one))
        pdf.pages[0].Annots = pdf.make_indirect(
            pikepdf.Array([link, to_link, to_other_page, to_itself, ring_one, ring_two, after_ring])
        )
        pdf.pages[1].Annots = pdf.make_indirect(pikepdf.Array([elsewhere]))
        pdf.save(path)
    with pikepdf.open(path) as pdf:
        read = [item for item in read_annotations(pdf) if item.page == 0]
    replies = {item.text: item.in_reply_to for item in read}
    assert replies == {
        "To a link": "",
        "To another page": "",
        "To itself": "",
        "Ring one": "",
        "Ring two": "",
        "After the ring": "0:4",  # The ring is broken, but it still answers the first of it.
    }


def test_what_a_page_lists_besides_its_annotations_is_skipped(tmp_path: Path) -> None:
    """Null, a number, a reference to nothing: what other programs may leave in /Annots on taking one out."""
    with pikepdf.open(make_pdf_with_odd_annotations(tmp_path / "odd.pdf")) as pdf:
        read = read_annotations(pdf)
    assert [(item.text, item.origin, item.in_reply_to) for item in read] == [("Hello", 1, ""), ("Hi", 3, "0:1")]


def test_flags_are_read(tmp_path: Path) -> None:
    assert read_one(tmp_path, "/Square", F=156).flags == 156  # Locked, and printed, not zoomed, not turned.
    assert read_one(tmp_path, "/Square").flags == 0
    assert read_one(tmp_path, "/Square", F=pikepdf.String("4")).flags == 0
    assert read_one(tmp_path, "/Square", F=-4).flags == 0


def test_an_annotation_made_in_penfold_is_called_by_its_name() -> None:
    made = new_annotation(Kind.COMMENT, 2, (0, 0, 20, 20), (1.0, 1.0, 0.0), "Ana")
    assert made.key == made.name
    assert made.in_reply_to == ""
    assert made.flags == 0
