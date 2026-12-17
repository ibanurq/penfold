"""Annotations: the notes, marks and shapes of the pages (ISO 32000-1, 12.5), as the side panel lists them.

The annotations of the PDF are read and shown as they are; Poppler draws them. The ones made in Penfold are managed:
Penfold draws them and writes them into the PDF when it is saved. An annotation of the PDF of a type Penfold makes
becomes managed when it is changed; one deleted or changed is taken out of its page when the PDF is saved. Links, form
fields and pop-up windows are not annotations to list. Stamps are listed as images when their drawing is one, and as
stamps otherwise (images.py); text boxes with a callout line (/IT /FreeTextCallout) as callouts. A cloudy border
(/BE << /S /C >>) is a line style, of closed shapes and text boxes: a polygon with one is a cloud (clouds.py).
Rectangles and freehand drawings made with a highlighter pen by other programs (/IT /Highlight, /InkHighlight) stay
highlighters. A file attachment (/FileAttachment) holds its file (attachments.py), and multimedia (a video, a sound, a
3D object or a Flash animation: rich media, screen, sound and 3D annotations) what it plays as such a file
(multimedia.py): without them, each is of another type.

An annotation may answer another of its page (/IRT, 12.5.6.2): its replies, and their replies, are a conversation that
starts with it. One that only groups with another (/RT /Group) does not answer it. The marks and review states of an
annotation (another annotation with /State, answering it) are not listed: they are not messages.
"""

import enum
import math
import re
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from itertools import pairwise

import pikepdf

from penfold.document import multimedia
from penfold.document.attachments import Attachment, files_locked, made_attachment, page_attachment
from penfold.document.clouds import CLOUD_INTENSITY, CLOUD_INTENT, cloud_reach
from penfold.document.images import image_drawing, stamp_drawing
from penfold.document.multimedia import media_of
from penfold.document.page_frame import PageFrame
from penfold.document.pdf_values import date, name, number, numbers, text

# The author of new annotations when none is set in the preferences.
DEFAULT_AUTHOR = "Penfold"
# How a new annotation looks: lines of 1 point (freehand drawings, 2: by hand, 1 point looks faint and shaky),
# highlights at 75 %, text boxes in 11 points.
LINE_WIDTH = 1.0
FREEHAND_LINE_WIDTH = 2.0
HIGHLIGHT_OPACITY = 0.75
TEXT_BOX_FONT_SIZE = 11.0
# The inner space of a text box and its border, in points, around its text (rendering/text_box.py).
TEXT_BOX_PADDING = 6.0
TEXT_BOX_BORDER = 1.0
# A typewriter's box of another program grows round its text by those and a little more (managed_copy): programs make
# it as wide as letters of 0.6 their size, and those of Courier New and Liberation Mono are a hair wider.
TYPEWRITER_MARGIN = TEXT_BOX_PADDING + TEXT_BOX_BORDER + 0.5
# How much of the colour the soft fill of rectangles and circles has, over white.
FILL_STRENGTH = 0.25
# How much of the colour the background of text boxes has, over white.
TEXT_BOX_BACKGROUND = 0.14
# Colours read from a PDF closer than this to Penfold's, in each component, are taken as Penfold's.
COLOR_TOLERANCE = 0.02
BLACK = (0.0, 0.0, 0.0)
WHITE = (1.0, 1.0, 1.0)
# In a text box's default appearance (/DA): its font and size ("/Helv 11 Tf"), and black letters ("0 g").
FONT_SETTING = re.compile(r"/([^\s/]+)\s+([\d.]+)\s+Tf")
BLACK_TEXT = re.compile(r"(?:^|\s)(?:0(?:\.0*)?\s+g|0(?:\.0*)?\s+0(?:\.0*)?\s+0(?:\.0*)?\s+rg)(?:\s|$)")
# Never listed: they are not notes (links, form fields, pop-up windows of notes…).
NOT_LISTED = frozenset({"/Link", "/Widget", "/Popup"})
# An annotation that answers another (/IRT) only groups with it when its relation (/RT) is this one; else it replies.
GROUP_RELATION = "Group"
# Annotation flags (/F, 12.5.3) that say what may be done with it, kept when Penfold writes it again: "ReadOnly", no
# interaction; "Locked", not deleted, moved or changed but in its text (Penfold does not change its text either, as
# other programs do not); "LockedContents", its text not changed.
READ_ONLY_FLAG = 64
LOCKED_FLAG = 128
LOCKED_CONTENTS_FLAG = 512
KEPT_FLAGS = READ_ONLY_FLAG | LOCKED_FLAG | LOCKED_CONTENTS_FLAG
# Penfold's lock: both flags, put and taken away together (Lock and Unlock).
LOCK_FLAGS = LOCKED_FLAG | LOCKED_CONTENTS_FLAG
# The name of a stamp that has none (/Name, ISO 32000-1, table 181).
DEFAULT_STAMP = "Draft"
# A polyline has at least two vertices: one straight stretch; a polygon at least three, to hold some of the page.
FEWEST_VERTICES = 2
FEWEST_POLYGON_VERTICES = 3
# What PDF 2.0 says a text box with a callout line is (/IT), and the arrowhead Penfold draws at its tip (/LE).
CALLOUT_INTENT = "FreeTextCallout"
TYPEWRITER_INTENT = "FreeTextTypewriter"
# What other programs say a rectangle or a freehand drawing made with a highlighter pen is (/IT).
HIGHLIGHTER_INTENTS = {"Square": "Highlight", "Ink": "InkHighlight"}
# What PDF 2.0 says a line that measures is (/IT): a dimension line, with its leader lines and the number.
LINE_DIMENSION_INTENT = "LineDimension"
# What of the look of an annotation of a PDF Penfold does not make at all: one with it is only moved (only_moved).
ONLY_MOVED_LOOKS = frozenset({"cloudy border", "measurement"})
CALLOUT_HEAD = "OpenArrow"
# In a default appearance (/DA), a colour: grey ("g", "G") or red, green and blue ("rg", "RG"); capitals, of lines.
DA_COLOR = re.compile(r"(?:^|\s)((?:[\d.]+\s+){2})?([\d.]+)\s+(rg|RG|g|G)(?=\s|$)")
# In a text box's default style (/DS, CSS), the colour of its letters ("color: #ff0000"), and its font, alone
# ("font-family: Arial") or with its size ("font: 11pt 'Liberation Sans'"), whose sizes are left out (DS_SIZE).
DS_COLOR = re.compile(r"(?:^|[;\s])color\s*:\s*#([0-9a-fA-F]{6})\b")
DS_FONT = re.compile(r"(?:^|[;\s])font(?:-family)?\s*:\s*([^;]+)")
DS_SIZE = re.compile(r"(?<![\w.])[\d.]+(?:pt|px)?(?![\w.])")

Point = tuple[float, float]


class Kind(enum.Enum):
    """The types the panel groups annotations by, in the order of its filter, and the rest."""

    HIGHLIGHT = "Highlight"
    UNDERLINE = "Underline"
    SQUIGGLY = "Squiggly"
    STRIKE_OUT = "StrikeOut"
    COMMENT = "Text"
    TEXT_BOX = "FreeText"
    CALLOUT = "FreeTextCallout"
    RECTANGLE = "Square"
    CIRCLE = "Circle"
    POLYGON = "Polygon"
    CLOUD = "PolygonCloud"
    """Of no annotation: what a polygon with a cloudy line is named and shown as (the Cloud tool makes those)."""
    ARROW = "Line"
    POLYLINE = "PolyLine"
    FREEHAND = "Ink"
    IMAGE = "StampImage"
    STAMP = "Stamp"
    FILE_ATTACHMENT = "FileAttachment"
    VIDEO = multimedia.VIDEO
    """Multimedia (multimedia.py) that plays a video: a rich media or a screen annotation."""
    SOUND = multimedia.SOUND
    """Multimedia that plays a sound: a rich media, a screen or a sound annotation."""
    OBJECT_3D = multimedia.OBJECT_3D
    """Multimedia that shows a 3D object: a rich media or a 3D annotation."""
    FLASH = multimedia.FLASH
    """Multimedia that plays a Flash animation: a rich media annotation."""
    OTHER = "Other"

    @property
    def subtype(self) -> str:
        """The annotation type (/Subtype) of this type: images are stamps, callouts text boxes, clouds polygons.

        Multimedia types are of several annotation types (multimedia.py): what this gives for them is no subtype.
        """
        return {Kind.IMAGE: "Stamp", Kind.CALLOUT: "FreeText", Kind.CLOUD: "Polygon"}.get(self, self.value)


class AnnotationGroup(enum.Enum):
    """The five groups of annotations, the same in the annotation bar, the panel's filter and lists, and printing."""

    TEXT_MARKUPS = "text-markups"
    """Highlights, underlines (also squiggly), strikethroughs."""
    SHAPES = "shapes"
    """Rectangles, circles, arrows and lines, polygons (also clouds), polylines and freehand drawings."""
    TEXT_ELEMENTS = "text-elements"
    """Comments, text boxes (also callouts) and insert-text marks."""
    IMAGES_AND_STAMPS = "images-and-stamps"
    """Images (stamps whose drawing is an image) and the other stamps."""
    OTHERS = "others"
    """Every other type that is listed: attachments, sounds, redactions, watermarks…"""


SUBTYPE_GROUPS = {
    **dict.fromkeys(("/Highlight", "/Underline", "/Squiggly", "/StrikeOut"), AnnotationGroup.TEXT_MARKUPS),
    **dict.fromkeys(("/Square", "/Circle", "/Line", "/Polygon", "/PolyLine", "/Ink"), AnnotationGroup.SHAPES),
    **dict.fromkeys(("/Text", "/FreeText", "/Caret"), AnnotationGroup.TEXT_ELEMENTS),
    "/Stamp": AnnotationGroup.IMAGES_AND_STAMPS,
}


def group_of(annotation: pikepdf.Dictionary) -> AnnotationGroup | None:
    """The group of an annotation of a PDF, or None for those that are not listed (links, form fields…)."""
    subtype = str(annotation.get("/Subtype"))
    if subtype in NOT_LISTED:
        return None
    return SUBTYPE_GROUPS.get(subtype, AnnotationGroup.OTHERS)


class Background(enum.Enum):
    """What is behind a text box's letters: a faint tint of its colour, white, or nothing (the page shows)."""

    FAINT = "faint"
    WHITE = "white"
    NONE = "none"


class Typeface(enum.Enum):
    """The font of a text box's letters: Liberation Sans, or Liberation Mono (a typewriter's, of other programs)."""

    SANS = "Liberation Sans"
    MONO = "Liberation Mono"


# The fonts of other programs that Penfold draws with its own: their twins, with the same measures (names without
# spaces, hyphens or quotes, in lower case).
TYPEFACES = {
    **dict.fromkeys(("helv", "helvetica", "arial", "arialmt", "liberationsans"), Typeface.SANS),
    **dict.fromkeys(("cour", "courier", "couriernew", "couriernewpsmt", "liberationmono"), Typeface.MONO),
}


class LineStyle(enum.Enum):
    """How a line is drawn: solid, dashed, or as a row of bumps round its outline (clouds.py), always solid.

    Only some types have a cloudy line (CLOUDY_KINDS): a polygon with one is a cloud; a text box's is its border.
    """

    SOLID = "solid"
    DASHED = "dashed"
    CLOUDY = "cloudy"


class LineEnds(enum.Enum):
    """Where an arrow or a polyline has arrowheads: at its end, at both ends, or none."""

    END = "end"
    BOTH = "both"
    NONE = "none"


@dataclass(frozen=True)
class Style:
    """How an annotation looks, as its Format panel changes it, and as the standard keeps it.

    Each type uses only some of it: the opacity (/CA) all but comments; the line width and the line style (/BS, and
    /BE for a cloudy one, only of CLOUDY_KINDS) rectangles, circles, polygons, arrows and polylines; the fill (/IC,
    a soft tint of the colour) the first three; the arrowheads (/LE) the last two; the font size (/DA), the font
    (/DS), the background and the border text boxes and callouts, whose border may be cloudy too (its line style).
    """

    opacity: float = 1.0
    line_width: float = LINE_WIDTH
    line_style: LineStyle = LineStyle.SOLID
    filled: bool = False
    line_ends: LineEnds = LineEnds.END
    font_size: float = TEXT_BOX_FONT_SIZE
    typeface: Typeface = Typeface.SANS
    background: Background = Background.FAINT
    border: bool = True

    @property
    def dashed(self) -> bool:
        """Whether its line is dashed."""
        return self.line_style is LineStyle.DASHED

    @property
    def cloudy(self) -> bool:
        """Whether its line is a row of bumps (a cloud's): a text box's only if it has a border."""
        return self.border and self.line_style is LineStyle.CLOUDY


def default_style(kind: Kind) -> Style:
    """How a new annotation of a type looks (a cloud: a polygon's, with a cloudy line)."""
    if kind is Kind.CLOUD:
        return Style(line_style=LineStyle.CLOUDY)
    if kind is Kind.HIGHLIGHT:
        return Style(opacity=HIGHLIGHT_OPACITY)
    if kind is Kind.FREEHAND:
        return Style(line_width=FREEHAND_LINE_WIDTH)
    if kind is Kind.POLYLINE:
        return Style(line_ends=LineEnds.NONE)
    return Style()


# The multimedia types (multimedia.py), told by what an annotation plays rather than by its type.
MULTIMEDIA = frozenset({Kind.VIDEO, Kind.SOUND, Kind.OBJECT_3D, Kind.FLASH})
SUBTYPE_KINDS = {
    f"/{kind.subtype}": kind
    for kind in Kind
    if kind not in {Kind.OTHER, Kind.IMAGE, Kind.CALLOUT, Kind.CLOUD, *MULTIMEDIA}
}
# Marks on text, whose list row shows the marked text when they have no text of their own.
TEXT_MARKUPS = frozenset({Kind.HIGHLIGHT, Kind.UNDERLINE, Kind.SQUIGGLY, Kind.STRIKE_OUT})
# The types that keep their drawing (images.py), painted stretched to their rectangle; a stamp only if it has one.
KEPT_DRAWINGS = frozenset({Kind.IMAGE, Kind.STAMP})
# The types that hold a file (attachments.py): a file attachment's, what multimedia plays.
FILE_KINDS = frozenset({Kind.FILE_ATTACHMENT, *MULTIMEDIA})
# The types of other programs that Penfold neither makes nor draws: it lists them, and locks and deletes them.
FOREIGN_KINDS = frozenset({*MULTIMEDIA, Kind.OTHER})
# The types shown as an icon of a fixed size, upright however the page is turned, that are only moved.
ICONS = frozenset({Kind.COMMENT, Kind.FILE_ATTACHMENT})
# The side of Penfold's icons, in points: a square.
ICON_SIZE = 20.0
# Text boxes, with or without a callout line: their box is drawn, written and edited alike (rendering/text_box.py).
TEXT_BOXES = frozenset({Kind.TEXT_BOX, Kind.CALLOUT})
# The types whose line may be cloudy, a row of bumps round their outline (clouds.py): a polygon's makes it a cloud; a
# text box's is its border, round its box.
CLOUDY_KINDS = frozenset({Kind.RECTANGLE, Kind.CIRCLE, Kind.POLYGON, *TEXT_BOXES})


@dataclass(frozen=True)
class Annotation:
    """One annotation of a page.

    The rectangle is in PDF points from the top left corner of the page as shown (page_frame.py): left, top, right,
    bottom. The quads are the areas of the text it marks, in the same units, for highlights, underlines (also squiggly)
    and strikethroughs; the line goes from its start to its end (x, y, x, y) for arrows; the vertices of a polyline are
    its points, from its start to its end, joined by straight lines, and those of a polygon too, the last joined to the
    first (a cloud's line: bumps round them); the strokes are the paths of a freehand drawing, each the points
    it goes through in order (one alone is a dot), or the lines a dimension line of another program draws away from the
    points it measures (its leader lines and the line between them, where it is clicked). An image has no colour. A
    stamp has its name (/Name: "Approved", "Draft"…). A callout is a text box, whose rectangle is its box, and its
    callout line: its tip (with an arrowhead), its knee and the point where it joins the box (document/callouts.py). A
    file attachment has its file, and multimedia what it plays (a file Penfold makes, for a sound or a 3D annotation).

    A managed annotation is drawn and written by Penfold, with a unique name (/NM), its creation date and, once changed,
    the date it was changed (/M; else the creation date). Its foreign look is what of its look as read from a PDF
    Penfold cannot draw again (bigger bumps, a closed arrowhead, another font…): changed, it takes Penfold's look
    instead, but for what Penfold does not make at all (a cloudy border of a type whose line is never cloudy; a measure:
    ONLY_MOVED_LOOKS), which is only moved. Its rectangle is that of its drawing: its /Rect less its inner margins
    (/RD); a cloudy rectangle's, circle's or text box's is the outline its bumps go round (the ellipse it holds, the
    box), and they are in those margins; that of a cloudy border Penfold only moves is its /Rect, bumps and all. One
    read from a PDF knows its origin, its place in the /Annots of its page there, so that saving can take it out of the
    page when it is deleted or changed (written again), and its drawn place, its place among the annotations of its type
    on the page, and its PDF rectangle (its /Rect as read: left, bottom, right, top), so that Poppler can find it (by
    its name, if it has one, else by its rectangle, else by its drawn place) and leave it out when Penfold draws it
    instead (Poppler skips those it cannot read, so the place among all of them would not do, and it does not know every
    type); those made in Penfold have none of them. A text box reads turned clockwise by text_turn degrees from the page
    as shown (the turn Penfold gave the page when it was written, so that it was upright), and keeps its saved drawing:
    a one-page PDF with the fonts it uses inside. An image keeps its drawing too, as images.py makes it, and so does a
    stamp of a PDF that has one (one that has none is only moved, as it is).

    One read from a PDF that was only moved is not drawn again: it keeps the drawing its program made, moved by moved_by
    on its page (as its rectangle is), and saving moves it in its page instead of writing it again. So does one only
    locked or unlocked: its flags are not those it was read with (read_flags), and saving changes them in its page; and
    a file attachment whose file was only renamed.

    A text box of another program written as with a typewriter (/IT /FreeTextTypewriter) has its text at the edges of
    its box: Penfold makes its box bigger round it when it changes it (managed_copy), so that its text keeps its place
    and its lines.

    A highlighter is a rectangle or a freehand drawing of another program made with a highlighter pen: its colour
    multiplies what is under it, as a highlight's does, so that the text stays as dark as it was. A rectangle's has no
    line: its colour fills it. Penfold does not make them, but draws them so when they are changed.

    Its flags are those of its /F (12.5.3), such as whether it is locked. One that answers another (/IRT) knows the key
    of the one it answers (in_reply_to): what the annotations of a page call each other, the page and origin of one
    read from a PDF, the name of one made in Penfold.
    """

    page: int
    kind: Kind
    subtype: str
    rectangle: tuple[float, float, float, float]
    text: str = ""
    author: str = ""
    color: tuple[float, float, float] | None = None
    quads: tuple[tuple[float, float, float, float], ...] = ()
    line: tuple[float, float, float, float] | None = None
    vertices: tuple[Point, ...] = ()
    strokes: tuple[tuple[Point, ...], ...] = ()
    name: str = ""
    created: datetime | None = None
    modified: datetime | None = None
    managed: bool = False
    origin: int | None = None
    drawn_place: int | None = None
    pdf_rect: tuple[float, float, float, float] | None = None
    style: Style = field(default_factory=Style)
    foreign_look: tuple[str, ...] = ()
    text_turn: int = 0
    drawing: bytes = field(default=b"", repr=False)
    moved_by: tuple[float, float] = (0.0, 0.0)
    stamp: str = ""
    callout: tuple[Point, ...] = ()
    typewriter: bool = False
    highlighter: bool = False
    flags: int = 0
    read_flags: int = 0
    in_reply_to: str = ""
    subject: str = ""
    file: Attachment | None = None

    @property
    def key(self) -> str:
        """What another annotation of its page calls it when it answers it."""
        return f"{self.page}:{self.origin}" if self.origin is not None else self.name

    @property
    def multiplied(self) -> bool:
        """Whether its colour multiplies what is under it: a highlight's, or a highlighter's (painted apart, a tint)."""
        return self.kind is Kind.HIGHLIGHT or self.highlighter

    @property
    def only_moved(self) -> bool:
        """Whether it is one of a PDF that Penfold only moves: a cloudy border Penfold does not draw, or a measure."""
        return not self.managed and not ONLY_MOVED_LOOKS.isdisjoint(self.foreign_look)

    @property
    def moved_as_is(self) -> bool:
        """Whether it is one of a PDF that was moved keeping the drawing its program made."""
        return not self.managed and self.moved_by != (0.0, 0.0)

    @property
    def changed_as_is(self) -> bool:
        """Whether it is one of a PDF changed keeping the drawing its program made: moved, (un)locked or renamed."""
        renamed = self.file is not None and self.file.renamed
        return not self.managed and (self.moved_by != (0.0, 0.0) or self.flags != self.read_flags or renamed)

    @property
    def locked(self) -> bool:
        """Whether it is locked (Locked): not deleted, moved, coloured, formatted or turned, nor its text changed."""
        return bool(self.flags & LOCKED_FLAG)

    @property
    def has_lock(self) -> bool:
        """Whether it has a lock: it is locked, or only its text is (LockedContents). The red lock shows it."""
        return bool(self.flags & (LOCKED_FLAG | LOCKED_CONTENTS_FLAG))

    @property
    def text_locked(self) -> bool:
        """Whether its text may not be changed: any lock keeps it."""
        return self.has_lock

    @property
    def group(self) -> AnnotationGroup:
        """The group it is listed and printed in."""
        return SUBTYPE_GROUPS.get(f"/{self.subtype}", AnnotationGroup.OTHERS)

    @property
    def drawable(self) -> bool:
        """Whether Penfold can draw it, to change it: of a type it makes, and a stamp only with its drawing."""
        return self.kind not in FOREIGN_KINDS and (self.kind is not Kind.STAMP or bool(self.drawing))


def new_annotation(  # noqa: PLR0913 (what an annotation is made of)
    kind: Kind,
    page: int,
    rectangle: tuple[float, float, float, float],
    color: tuple[float, float, float] | None,
    author: str,
    *,
    text: str = "",
    quads: tuple[tuple[float, float, float, float], ...] = (),
    line: tuple[float, float, float, float] | None = None,
    vertices: tuple[Point, ...] = (),
    strokes: tuple[tuple[Point, ...], ...] = (),
    text_turn: int = 0,
    drawing: bytes = b"",
    style: Style | None = None,
    stamp: str = "",
    callout: tuple[Point, ...] = (),
    subject: str = "",
    file: Attachment | None = None,
) -> Annotation:
    """Make an annotation in Penfold, now, by an author ("Penfold" if none is set), with a unique name.

    A subject is the title other programs show over it (/Subj): a comment's is the name of its type.

    It looks as new annotations of its type do, unless a style is given. An image has no colour (its drawing is that
    of image_files.py); a stamp has its name (document/stamps.py) and its drawing (rendering/stamp_look.py); a callout
    its callout line (document/callouts.py); a file attachment its file, taken with OpenDocument.take_file.

    Raises:
        ValueError: the kind is not one Penfold makes (a cloud is made as a polygon with a cloudy line).
    """
    if kind in {*FOREIGN_KINDS, Kind.CLOUD}:
        message = f"Penfold does not make annotations of type {kind.value}"
        raise ValueError(message)
    return Annotation(
        page=page,
        kind=kind,
        subtype=kind.subtype,
        rectangle=rectangle,
        text=text,
        author=author.strip() or DEFAULT_AUTHOR,
        subject=subject,
        color=None if kind is Kind.IMAGE else color,
        quads=quads,
        line=line,
        vertices=vertices,
        strokes=strokes,
        text_turn=text_turn,
        drawing=drawing,
        stamp=stamp if kind is Kind.STAMP else "",
        callout=callout if kind is Kind.CALLOUT else (),
        file=file if kind is Kind.FILE_ATTACHMENT else None,
        style=style or default_style(kind),
        name=_new_name(),
        created=datetime.now(UTC),
        managed=True,
    )


def with_lock(annotation: Annotation, *, locked: bool) -> Annotation:
    """A copy with Penfold's lock put (both flags: Lock) or taken away (both: Unlock); its other flags as they were.

    One of a PDF keeps the drawing its program made (changed_as_is).
    """
    flags = annotation.flags | LOCK_FLAGS if locked else annotation.flags & ~LOCK_FLAGS
    return replace(annotation, flags=flags)


def managed_copy(annotation: Annotation) -> Annotation:
    """The annotation as Penfold draws and writes it, to change it: one read from a PDF becomes managed.

    It keeps its name, author and creation date (with a name and a date if it had none), and is changed now. One
    moved as it was is drawn again where it is now. A typewriter's box grows by a text box's inner space and border on
    every side (TYPEWRITER_MARGIN), so that its text stays where it was, in the same lines (its box has neither border
    nor background). An icon of another size (a comment, a file attachment) becomes Penfold's square (ICON_SIZE),
    around the same centre: so it is drawn, picked and written in one place.

    Raises:
        ValueError: Penfold cannot draw it (drawable): of a type it does not make, or a stamp without its drawing.
    """
    if annotation.managed:
        return annotation
    if not annotation.drawable:
        message = f"Penfold cannot draw this annotation of type {annotation.subtype}"
        raise ValueError(message)
    now = datetime.now(UTC)
    left, top, right, bottom = annotation.rectangle
    grown = TYPEWRITER_MARGIN if annotation.typewriter else 0.0
    rectangle = (left - grown, top - grown, right + grown, bottom + grown)
    if annotation.kind in ICONS:
        centre_x, centre_y, half = (left + right) / 2, (top + bottom) / 2, ICON_SIZE / 2
        rectangle = (centre_x - half, centre_y - half, centre_x + half, centre_y + half)
    return replace(
        annotation,
        rectangle=rectangle,
        typewriter=False,
        managed=True,
        name=annotation.name or _new_name(),
        created=annotation.created or now,
        modified=now,
        moved_by=(0.0, 0.0),
    )


def _new_name() -> str:
    return f"penfold-{uuid.uuid4()}"


class Hit(enum.IntEnum):
    """How much a point is on an annotation, to choose among several under the pointer."""

    NONE = 0
    INSIDE = 1
    """Inside a rectangle or circle with nothing inside: what is under it may be wanted instead."""
    ON = 2
    """On what it draws: its line, its fill, its marked text, its box."""


def hit(annotation: Annotation, x: float, y: float, reach: float) -> Hit:
    """How much a point of the page (as shown, like the annotation) is on an annotation, reach points around its lines.

    Comments stay upright on turned pages, so the interface places them itself; here their rectangle counts.
    """
    if annotation.kind in TEXT_MARKUPS and annotation.quads:
        return Hit.ON if any(_within(quad, x, y, 0.0) for quad in annotation.quads) else Hit.NONE
    lines = _open_lines(annotation)
    if lines:
        width = annotation.style.line_width / 2 + reach
        return Hit.ON if _distance_to_strokes(lines, x, y) <= width else Hit.NONE
    if annotation.kind is Kind.POLYGON and annotation.vertices:
        return _polygon_hit(annotation, annotation.vertices, x, y, reach)
    on_callout_line = annotation.kind is Kind.CALLOUT and bool(annotation.callout)
    if on_callout_line and _distance_to_strokes((annotation.callout,), x, y) <= LINE_WIDTH / 2 + reach:
        return Hit.ON  # Its line, as wide as a point; or else its box, below.
    if annotation.kind in {Kind.RECTANGLE, Kind.CIRCLE}:
        return _shape_hit(annotation, x, y, reach)
    # A cloudy text box's bumps, round its box.
    bumps = cloud_reach(TEXT_BOX_BORDER) if annotation.kind in TEXT_BOXES and annotation.style.cloudy else 0.0
    return Hit.ON if _within(annotation.rectangle, x, y, bumps) else Hit.NONE


def _open_lines(annotation: Annotation) -> tuple[tuple[Point, ...], ...]:
    """The lines an arrow, a polyline or a freehand drawing is made of, each through its points; none for the rest.

    A dimension line of another program draws its line away from the points it measures: its lines are what it draws.
    """
    if annotation.kind is Kind.ARROW and annotation.strokes:
        return annotation.strokes
    if annotation.kind is Kind.ARROW and annotation.line is not None:
        return ((annotation.line[:2], annotation.line[2:]),)
    if annotation.kind is Kind.POLYLINE and annotation.vertices:
        return (annotation.vertices,)
    return annotation.strokes if annotation.kind is Kind.FREEHAND else ()


def _shape_hit(annotation: Annotation, x: float, y: float, reach: float) -> Hit:
    """On a rectangle's or circle's line (or anywhere inside, filled or a highlighter's), or in its empty inside.

    A cloudy line is its bumps, round its rectangle or its ellipse.
    """
    left, top, right, bottom = annotation.rectangle
    cloudy = annotation.style.cloudy and not annotation.highlighter
    if annotation.kind is Kind.RECTANGLE and cloudy:
        return _polygon_hit(annotation, ((left, top), (right, top), (right, bottom), (left, bottom)), x, y, reach)
    width = (cloud_reach(annotation.style.line_width) if cloudy else annotation.style.line_width) + reach
    if annotation.kind is Kind.RECTANGLE:
        inside = _within(annotation.rectangle, x, y, 0.0)
        on_line = _within(annotation.rectangle, x, y, reach) and not _within(
            (left + width, top + width, right - width, bottom - width), x, y, 0.0
        )
    else:
        centre_x, centre_y = (left + right) / 2, (top + bottom) / 2
        half_x, half_y = max((right - left) / 2, 1e-6), max((bottom - top) / 2, 1e-6)
        distance = math.hypot((x - centre_x) / half_x, (y - centre_y) / half_y)
        inside = distance <= 1
        on_line = abs(distance - 1) * min(half_x, half_y) <= width
    if on_line or (inside and (annotation.style.filled or annotation.highlighter)):
        return Hit.ON
    return Hit.INSIDE if inside else Hit.NONE


def _polygon_hit(annotation: Annotation, vertices: tuple[Point, ...], x: float, y: float, reach: float) -> Hit:
    """On a closed line through vertices, all round (or anywhere inside, filled), or in its empty inside.

    A cloudy line's bumps, outside its outline, are on it too (a cloud's, a cloudy rectangle's).
    """
    line_width = annotation.style.line_width
    width = (cloud_reach(line_width) if annotation.style.cloudy else line_width / 2) + reach
    if _distance_to_strokes(((*vertices, vertices[0]),), x, y) <= width:
        return Hit.ON
    if not _inside_polygon(vertices, x, y):
        return Hit.NONE
    return Hit.ON if annotation.style.filled else Hit.INSIDE


def _inside_polygon(vertices: tuple[Point, ...], x: float, y: float) -> bool:
    """Whether a point is inside a polygon, as the PDF and Cairo fill it (nonzero: its sides wind round the point).

    A ray to the right of the point counts each side it crosses, up as one and down as minus one.
    """
    winding = 0
    for (first_x, first_y), (second_x, second_y) in pairwise((*vertices, vertices[0])):
        if (first_y > y) != (second_y > y):
            crossing = first_x + (y - first_y) * (second_x - first_x) / (second_y - first_y)
            if x < crossing:
                winding += 1 if second_y > first_y else -1
    return winding != 0


def _within(rectangle: tuple[float, float, float, float], x: float, y: float, margin: float) -> bool:
    left, top, right, bottom = rectangle
    return left - margin <= x <= right + margin and top - margin <= y <= bottom + margin


def _distance_to_line(line: tuple[float, float, float, float], x: float, y: float) -> float:
    """The distance from a point to a line segment."""
    start_x, start_y, end_x, end_y = line
    length = (end_x - start_x) ** 2 + (end_y - start_y) ** 2
    along = 0.0 if not length else ((x - start_x) * (end_x - start_x) + (y - start_y) * (end_y - start_y)) / length
    along = min(1.0, max(0.0, along))
    return math.hypot(x - (start_x + along * (end_x - start_x)), y - (start_y + along * (end_y - start_y)))


def _distance_to_strokes(strokes: tuple[tuple[Point, ...], ...], x: float, y: float) -> float:
    """The distance from a point to the nearest part of a freehand drawing's strokes (or of a polyline's line)."""
    return min(
        _distance_to_line((*first, *second), x, y)
        for stroke in strokes
        for first, second in (pairwise(stroke) if len(stroke) > 1 else [(stroke[0], stroke[0])])
    )


def topmost(annotations: list[Annotation], hits: dict[int, Hit]) -> Annotation | None:
    """The annotation a point is most on, among those it hits (by their place in the list), the one on top first.

    Those made or changed in Penfold are on top of those of the PDF, which are in the order of their pages' /Annots.
    """
    found = [(hits[index], annotation, index) for index, annotation in enumerate(annotations) if hits.get(index)]
    if not found:
        return None
    _hit, annotation, _index = max(found, key=lambda item: (item[0], item[1].managed, item[1].origin or 0, item[2]))
    return annotation


def read_annotations(pdf: pikepdf.Pdf, first_page: int = 0) -> list[Annotation]:
    """Return the annotations of every page, sorted by page and position (top to bottom, then left to right).

    The pages are numbered from first_page: their source indexes (sources.py). What a page lists that is not an
    annotation (null, a number, a reference to an object that does not exist, which pikepdf reads as None) is skipped,
    as other viewers do: some programs leave it on taking an annotation out. It keeps its place, though, so that each
    annotation is known by its place in the list as it is in the PDF.
    """
    annotations = []
    locked = files_locked(pdf)
    for index, page in enumerate(pdf.pages, start=first_page):
        frame = PageFrame.of(page)
        annots = page.obj.get("/Annots")
        if not isinstance(annots, pikepdf.Array):
            continue
        items = [annots[position] for position in range(len(annots))]
        positions = {
            item.objgen: position
            for position, item in enumerate(items)
            if isinstance(item, pikepdf.Dictionary) and item.is_indirect
        }
        of_type: dict[str, int] = {}
        on_page = []
        for position, annotation in enumerate(items):
            if not isinstance(annotation, pikepdf.Dictionary):
                continue
            subtype = str(annotation.get("/Subtype"))
            drawn = of_type.get(subtype, 0)
            of_type[subtype] = drawn + 1
            read = _read_annotation(annotation, index, position, frame, files_locked=locked)
            if read is not None:
                answered = _answered(annotation, positions)
                in_reply_to = f"{index}:{answered}" if answered is not None else ""
                on_page.append(
                    replace(read, drawn_place=drawn, pdf_rect=_pdf_rect(annotation), in_reply_to=in_reply_to)
                )
        annotations.extend(_answering_listed(on_page))
    return sorted(annotations, key=lambda item: (item.page, item.rectangle[1], item.rectangle[0]))


def _answered(annotation: pikepdf.Dictionary, positions: dict[tuple[int, int], int]) -> int | None:
    """The place in its page's /Annots of the annotation it replies to (/IRT), if it replies to one of its page."""
    target = annotation.get("/IRT")
    if not isinstance(target, pikepdf.Dictionary) or not target.is_indirect:
        return None
    if name(annotation.get("/RT")) == GROUP_RELATION:
        return None
    return positions.get(target.objgen)


def _answering_listed(annotations: list[Annotation]) -> list[Annotation]:
    """The annotations of a page, those that reply answering one listed, and never, through others, themselves.

    One that replies to an annotation not listed (a pop-up window, a link, a mark) or that is in a ring of replies
    starts a conversation instead.
    """
    answers = {annotation.key: annotation.in_reply_to for annotation in annotations}

    def answers_listed(annotation: Annotation) -> bool:
        if annotation.in_reply_to not in answers:
            return False
        seen = set()
        current = annotation.in_reply_to
        while current in answers and current not in seen:
            if current == annotation.key:
                return False
            seen.add(current)
            current = answers[current]
        return True

    return [
        annotation if not annotation.in_reply_to or answers_listed(annotation) else replace(annotation, in_reply_to="")
        for annotation in annotations
    ]


def _read_annotation(
    annotation: pikepdf.Dictionary, page: int, origin: int, frame: PageFrame, *, files_locked: bool
) -> Annotation | None:
    """An annotation of a page; files_locked, whether its PDF encrypts its attached files apart (attachments.py)."""
    subtype = annotation.get("/Subtype")
    if not isinstance(subtype, pikepdf.Name) or str(subtype) in NOT_LISTED or is_state(annotation):
        return None
    area = frame.place(annotation.get("/Rect"))
    if area is None:
        return None
    kind = SUBTYPE_KINDS.get(str(subtype), Kind.OTHER)
    kind, file = _with_file(annotation, kind, (page, origin), files_locked=files_locked)
    strokes = _strokes(annotation.get("/InkList"), frame) if kind is Kind.FREEHAND else ()
    if kind is Kind.FREEHAND and not strokes:
        kind = Kind.OTHER  # Without its strokes, Penfold cannot draw it.
    quads = _quads(annotation.get("/QuadPoints"), frame)
    if (kind in TEXT_MARKUPS and not quads) or (kind is Kind.ARROW and _ends(annotation) is None):
        kind = Kind.OTHER  # Nor a mark without the text it marks, or an arrow without its line.
    kind, vertices = _with_vertices(annotation, kind, frame)
    callout = _callout(annotation, frame) if kind is Kind.TEXT_BOX else ()
    if callout:
        kind = Kind.CALLOUT
    kind, drawing = _with_drawing(annotation, kind, frame.rotation) if kind is Kind.STAMP else (kind, None)
    highlighter = HIGHLIGHTER_INTENTS.get(kind.subtype) == name(annotation.get("/IT"))
    color = None if kind is Kind.IMAGE else _color(annotation.get("/C"))
    if highlighter and kind is Kind.RECTANGLE:
        color = _color(annotation.get("/IC")) or color  # Its colour fills it.
    line_color = _da_color(annotation) if kind in TEXT_BOXES else None
    look = _Look(
        annotation, kind, line_color or color, colored_appearance=line_color is not None, highlighter=highlighter
    )
    color = line_color or color
    if kind is Kind.ARROW and "measurement" in look.foreign:
        strokes = _dimension_lines(annotation, frame)
    if kind in {Kind.RECTANGLE, Kind.CIRCLE, *TEXT_BOXES}:
        # Its drawing, inside its inner margins (a callout's box; a cloudy one's outline, its bumps round it).
        area = _inner_box(annotation, frame) or area
    flags = _flags(annotation.get("/F"))
    return Annotation(
        page=page,
        kind=kind,
        subtype=str(subtype)[1:],
        rectangle=area,
        text=text(annotation.get("/Contents")),
        author=text(annotation.get("/T")),
        subject=text(annotation.get("/Subj")),
        color=color,
        quads=quads,
        line=look.line(frame) if kind is Kind.ARROW else None,
        vertices=look.in_order(vertices),
        strokes=strokes,
        name=text(annotation.get("/NM")),
        created=date(annotation.get("/CreationDate")),
        modified=date(annotation.get("/M")),
        origin=origin,
        style=look.style,
        foreign_look=tuple(look.foreign),
        drawing=drawing or b"",
        stamp=(name(annotation.get("/Name")) or DEFAULT_STAMP) if kind is Kind.STAMP else "",
        callout=callout,
        typewriter=kind is Kind.TEXT_BOX and name(annotation.get("/IT")) == TYPEWRITER_INTENT,
        highlighter=highlighter,
        flags=flags,
        read_flags=flags,
        file=file,
    )


def _with_file(
    annotation: pikepdf.Dictionary, kind: Kind, place: tuple[int, int], *, files_locked: bool
) -> tuple[Kind, Attachment | None]:
    """The type of an annotation and its file: a file attachment's, or what multimedia plays; else, no file.

    The place is the source index of its page and the annotation's origin there.
    """
    page, origin = place
    if kind is Kind.FILE_ATTACHMENT:
        file = page_attachment(annotation.get("/FS"), page, origin, locked=files_locked)
        return (kind if file is not None else Kind.OTHER), file  # Without its file, it is nothing Penfold knows.
    media = media_of(annotation) if kind is Kind.OTHER else None
    if media is None:
        return kind, None
    if media.specification is None:
        return Kind(media.kind), made_attachment(page, origin, media.extension, can_make=media.can_make)
    return Kind(media.kind), page_attachment(media.specification, page, origin, locked=files_locked)


def _pdf_rect(annotation: pikepdf.Dictionary) -> tuple[float, float, float, float] | None:
    """An annotation's rectangle as its PDF has it (/Rect), from its lowest corner to its highest; None if broken."""
    rect = numbers(annotation.get("/Rect"))
    if rect is None or len(rect) != 4:  # noqa: PLR2004 (two corners)
        return None
    left, bottom, right, top = rect
    return (min(left, right), min(bottom, top), max(left, right), max(bottom, top))


def _flags(value: object) -> int:
    """The flags of an annotation (/F), none if they are not a whole number of them."""
    flags = number(value)
    return int(flags) if flags is not None and math.isfinite(flags) and flags >= 0 else 0


def is_state(annotation: pikepdf.Dictionary) -> bool:
    """Whether it is a mark or a review state of the annotation it answers (12.5.6.10): not a message."""
    return "/IRT" in annotation and ("/State" in annotation or "/StateModel" in annotation)


def _with_vertices(annotation: pikepdf.Dictionary, kind: Kind, frame: PageFrame) -> tuple[Kind, tuple[Point, ...]]:
    """A polyline's or polygon's type and its vertices; none for the other types.

    Without a stretch of line, or an area, there is nothing to draw: it is of another type.
    """
    if kind not in {Kind.POLYLINE, Kind.POLYGON}:
        return kind, ()
    vertices = _vertices(annotation.get("/Vertices"), frame)
    if kind is Kind.POLYGON:
        vertices = _without_closing_vertex(vertices)
    if len(vertices) < (FEWEST_POLYGON_VERTICES if kind is Kind.POLYGON else FEWEST_VERTICES):
        return Kind.OTHER, ()
    return kind, vertices


def _cloudy(annotation: pikepdf.Dictionary) -> bool:
    """Whether an annotation has a cloudy border (/BE << /S /C >>)."""
    effect = annotation.get("/BE")
    return isinstance(effect, pikepdf.Dictionary) and name(effect.get("/S")) == "C"


def _with_drawing(annotation: pikepdf.Dictionary, kind: Kind, rotation: int) -> tuple[Kind, bytes | None]:
    """A stamp's type, an image if its drawing is one, and its drawing (images.py); None if it has none."""
    drawing = image_drawing(annotation, rotation)
    if drawing is not None:
        return Kind.IMAGE, drawing
    return kind, stamp_drawing(annotation, rotation)


class _Look:
    """How an annotation of a PDF looks: its style, and what of it Penfold cannot draw again.

    A text box or a callout whose colour is in its default appearance (/DA) has its background in its colour entry
    (/C). A highlighter's rectangle is filled with its colour, which is not a fill of its own.
    """

    def __init__(
        self,
        annotation: pikepdf.Dictionary,
        kind: Kind,
        color: tuple[float, float, float] | None,
        *,
        colored_appearance: bool = False,
        highlighter: bool = False,
    ) -> None:
        self._annotation = annotation
        self.foreign: list[str] = []
        opacity = number(annotation.get("/CA"))
        width, line_style = self._border(kind)
        filled = not highlighter and self._fill(kind, color)
        self._reversed = False
        line_ends = self._line_ends() if kind in {Kind.ARROW, Kind.POLYLINE} else LineEnds.END
        boxed = kind in TEXT_BOXES
        font_size, typeface = (
            self._letters(colored=colored_appearance) if boxed else (TEXT_BOX_FONT_SIZE, Typeface.SANS)
        )
        if kind is Kind.COMMENT and name(annotation.get("/Name")) not in {"", "Comment", "Note"}:
            self.foreign.append("icon")
        if kind is Kind.CALLOUT and name(annotation.get("/LE")) != CALLOUT_HEAD:
            self.foreign.append("arrowheads")
        intent = name(annotation.get("/IT"))
        if (
            "/Measure" in annotation
            or (kind in {Kind.POLYLINE, Kind.POLYGON} and intent not in {"", CLOUD_INTENT})
            or (kind is Kind.ARROW and intent == LINE_DIMENSION_INTENT)
        ):
            # A dimension line, perimeter or area (/IT /LineDimension, /PolyLineDimension, /PolygonDimension), with
            # its measure.
            self.foreign.append("measurement")
        self.style = Style(
            opacity=min(1.0, max(0.0, opacity)) if opacity is not None else 1.0,
            line_width=width,
            line_style=line_style,
            filled=filled,
            line_ends=line_ends,
            font_size=font_size,
            typeface=typeface,
            background=self._text_box_background(color, apart=colored_appearance) if boxed else Background.FAINT,
            border=not boxed or width > 0,
        )

    def line(self, frame: PageFrame) -> tuple[float, float, float, float] | None:
        """The arrow's line on the page as shown, from its start to its end (turned round if its head was first)."""
        ends = _ends(self._annotation)
        if ends is None:
            return None
        start, end = frame.point(*ends[:2]), frame.point(*ends[2:])
        if self._reversed:
            start, end = end, start
        return (*start, *end)

    def in_order(self, vertices: tuple[Point, ...]) -> tuple[Point, ...]:
        """A polyline's vertices from its start to its end (turned round if its only arrowhead was at its start)."""
        return vertices[::-1] if self._reversed else vertices

    def _border(self, kind: Kind) -> tuple[float, LineStyle]:
        """The width of the line and its style (/BS; else the older /Border; /BE); 1 point, solid, if none.

        A cloudy border of a rectangle, a circle, a polygon or a text box is its line (CLOUDY_KINDS), never dashed (its
        bumps would be lost), and its bumps are Penfold's if they are small (/I 1); that of another type is a foreign
        look.
        """
        cloud = kind in CLOUDY_KINDS and _cloudy(self._annotation)
        if cloud:
            if number(self._annotation.BE.get("/I")) != CLOUD_INTENSITY:
                self.foreign.append("bump size")
        elif _cloudy(self._annotation):
            self.foreign.append("cloudy border")
        width, style = LINE_WIDTH, "S"
        border = self._annotation.get("/BS")
        old = numbers(self._annotation.get("/Border"))
        if isinstance(border, pikepdf.Dictionary):
            read = number(border.get("/W"))
            width, style = (LINE_WIDTH if read is None else max(0.0, read)), name(border.get("/S")) or "S"
            if style not in {"S", "D"} or (cloud and style != "S"):
                self.foreign.append("border style")
        elif old is not None and len(old) >= 3:  # noqa: PLR2004 (corner radii, then width)
            width = max(0.0, old[2])
        if cloud:
            return width, LineStyle.CLOUDY
        return width, LineStyle.DASHED if style == "D" else LineStyle.SOLID

    def _fill(self, kind: Kind, color: tuple[float, float, float] | None) -> bool:
        """Whether a closed shape is filled (rectangle, circle, polygon); with another tint, it looks foreign."""
        inside = _color(self._annotation.get("/IC"))
        if inside is None or kind not in {Kind.RECTANGLE, Kind.CIRCLE, Kind.POLYGON}:
            return False
        if not _near(inside, tint(color or BLACK, FILL_STRENGTH)):
            self.foreign.append("fill colour")
        return True

    def _text_box_background(self, color: tuple[float, float, float] | None, *, apart: bool = False) -> Background:
        """What a text box has behind its letters: its /IC, or else its colour (/C), which viewers paint as one.

        Penfold paints a faint tint of the colour, or white: a background of the colour itself has a foreign look. A
        text box's colour may be apart from its background (in /DA, apart): its /IC or /C is then its background, and
        one other than white or Penfold's tint has a foreign look. An /IC without a colour (an empty array, which the
        standard reads as transparent) is no background: Penfold writes it so, as its colour alone would read as one.
        """
        if numbers(self._annotation.get("/IC")) == []:
            return Background.NONE
        inside = _color(self._annotation.get("/IC"))
        if apart:
            return self._painted_background(inside or _color(self._annotation.get("/C")), color)
        if "/IC" in self._annotation:
            return Background.WHITE if inside is not None and _near(inside, WHITE) else Background.FAINT
        if color is None:
            return Background.NONE
        self.foreign.append("fill colour")
        return Background.FAINT

    def _painted_background(
        self, painted: tuple[float, float, float] | None, color: tuple[float, float, float] | None
    ) -> Background:
        """A background apart from the colour: white, Penfold's faint tint, or another, which has a foreign look."""
        if painted is None:
            return Background.NONE
        if _near(painted, WHITE):
            return Background.WHITE
        if not _near(painted, tint(color or BLACK, TEXT_BOX_BACKGROUND)):
            self.foreign.append("fill colour")
        return Background.FAINT

    def _line_ends(self) -> LineEnds:
        """The arrowheads (/LE); any other than an open one is drawn open, and has a foreign look."""
        value = self._annotation.get("/LE")
        ends = [name(value[index]) for index in range(len(value))] if isinstance(value, pikepdf.Array) else []
        start, end = [*ends, "", ""][:2]
        heads = [head not in {"", "None"} for head in (start, end)]
        if any(head not in {"", "None", "OpenArrow"} for head in (start, end)):
            self.foreign.append("arrowheads")
        if all(heads):
            return LineEnds.BOTH
        if heads[0]:
            self._reversed = True  # Its only head at the start: the same arrow, from its end.
        return LineEnds.END if any(heads) else LineEnds.NONE

    def _letters(self, *, colored: bool = False) -> tuple[float, Typeface]:
        """The size of a text box's letters (/DA) and their font; another font or colour than black has a foreign look.

        The font is the one its default style (/DS) names, else the one of /DA: Penfold's, or a twin (TYPEFACES).
        The colour of a callout's /DA may be that of its line and border instead (colored): its letters' is not there.
        """
        appearance = text(self._annotation.get("/DA"))
        found = FONT_SETTING.search(appearance)
        font = _ds_font(text(self._annotation.get("/DS"))) or (found.group(1) if found else "Helv")
        typeface = TYPEFACES.get(re.sub(r"[\s'\"_-]", "", font.split("+")[-1]).lower())
        if typeface is None or not (colored or found is None or BLACK_TEXT.search(appearance)):
            self.foreign.append("font")
        if "/RC" in self._annotation:
            self.foreign.append("rich text")
        size = number(found.group(2)) if found else None  # None too for a number written wrong, such as "1.2.3".
        return (size if size is not None and size > 0 else TEXT_BOX_FONT_SIZE), typeface or Typeface.SANS


def _ds_font(style: str) -> str:
    """The first font a default style (/DS) names, without its size; "" if it names none."""
    found = DS_FONT.search(style)
    if found is None:
        return ""
    return DS_SIZE.sub("", found.group(1)).split(",")[0].strip(" '\"")


def _ends(annotation: pikepdf.Dictionary) -> list[float] | None:
    """The two points of a line (/L: x, y, x, y), as its PDF has them; None if it has not two."""
    ends = numbers(annotation.get("/L"))
    return ends if ends is not None and len(ends) == 4 else None  # noqa: PLR2004 (two points)


def _quads(value: object, frame: PageFrame) -> tuple[tuple[float, float, float, float], ...]:
    """Turn /QuadPoints (groups of four corners) into the rectangles around each group, on the page as shown."""
    corners = numbers(value)
    if not corners:
        return ()
    quads = []
    for start in range(0, len(corners) - 7, 8):
        points = [frame.point(corners[index], corners[index + 1]) for index in range(start, start + 8, 2)]
        xs, ys = [x for x, _y in points], [y for _x, y in points]
        quads.append((min(xs), min(ys), max(xs), max(ys)))
    return tuple(quads)


def _strokes(value: object, frame: PageFrame) -> tuple[tuple[Point, ...], ...]:
    """Turn /InkList (paths, each of points x, y, x, y…) into strokes on the page as shown, leaving out empty paths."""
    if not isinstance(value, pikepdf.Array):
        return ()
    strokes = []
    for index in range(len(value)):
        coordinates = numbers(value[index]) or []
        points = tuple(frame.point(x, y) for x, y in zip(coordinates[::2], coordinates[1::2], strict=False))
        if points:
            strokes.append(points)
    return tuple(strokes)


def _dimension_lines(annotation: pikepdf.Dictionary, frame: PageFrame) -> tuple[tuple[Point, ...], ...]:
    """The lines a dimension line draws away from the points it measures, on the page as shown; none if it draws none.

    Its leader lines (ISO 32000-1, 12.5.6.7) go from its points, /LLO away, square to its line (/L), /LL long and then
    /LLE beyond, and the line it draws joins them /LL away: to the left from its start to its end if /LL is positive.
    """
    ends = _ends(annotation)
    length = number(annotation.get("/LL")) or 0.0
    if ends is None or not length:
        return ()
    start_x, start_y, end_x, end_y = ends
    span = math.hypot(end_x - start_x, end_y - start_y)
    if not span:
        return ()
    left = (-(end_y - start_y) / span, (end_x - start_x) / span)
    side = math.copysign(1.0, length)
    gap = side * max(0.0, number(annotation.get("/LLO")) or 0.0)
    beyond = length + side * max(0.0, number(annotation.get("/LLE")) or 0.0)

    def away(x: float, y: float, distance: float) -> Point:
        return frame.point(x + left[0] * distance, y + left[1] * distance)

    leaders = tuple((away(x, y, gap), away(x, y, beyond)) for x, y in ((start_x, start_y), (end_x, end_y)))
    return (*leaders, (away(start_x, start_y, length), away(end_x, end_y, length)))


def _vertices(value: object, frame: PageFrame) -> tuple[Point, ...]:
    """Turn /Vertices (x, y, x, y…) into points on the page as shown."""
    coordinates = numbers(value) or []
    return tuple(frame.point(x, y) for x, y in zip(coordinates[::2], coordinates[1::2], strict=False))


def _without_closing_vertex(vertices: tuple[Point, ...]) -> tuple[Point, ...]:
    """A polygon's vertices without the first one again at the end, as some programs close it: it closes by itself."""
    if len(vertices) > FEWEST_POLYGON_VERTICES and vertices[-1] == vertices[0]:
        return vertices[:-1]
    return vertices


def _callout(annotation: pikepdf.Dictionary, frame: PageFrame) -> tuple[Point, ...]:
    """A callout's line (/CL) on the page as shown: its tip, its knee and where it joins its box; none if not one.

    One of two points (without a knee) has it in its middle: it looks the same.
    """
    if name(annotation.get("/IT")) != CALLOUT_INTENT:
        return ()
    coordinates = numbers(annotation.get("/CL")) or []
    if len(coordinates) not in {4, 6}:
        return ()
    points = [frame.point(x, y) for x, y in zip(coordinates[::2], coordinates[1::2], strict=True)]
    if len(points) == 2:  # noqa: PLR2004 (a tip and a joint)
        (tip_x, tip_y), (joint_x, joint_y) = points
        points.insert(1, ((tip_x + joint_x) / 2, (tip_y + joint_y) / 2))
    tip, knee, joint = points
    return tip, knee, joint


def _inner_box(annotation: pikepdf.Dictionary, frame: PageFrame) -> tuple[float, float, float, float] | None:
    """Where an annotation's drawing is on the page as shown: its /Rect less its inner margins (/RD); None without them.

    A callout's is its box: its /Rect holds its line too.
    """
    corners, margins = numbers(annotation.get("/Rect")), numbers(annotation.get("/RD"))
    if corners is None or len(corners) != 4 or margins is None or len(margins) != 4:  # noqa: PLR2004 (sides)
        return None
    left, bottom = min(corners[0], corners[2]) + margins[0], min(corners[1], corners[3]) + margins[1]
    right, top = max(corners[0], corners[2]) - margins[2], max(corners[1], corners[3]) - margins[3]
    if right <= left or top <= bottom:
        return None
    return frame.place(pikepdf.Array([left, bottom, right, top]))


def _da_color(annotation: pikepdf.Dictionary) -> tuple[float, float, float] | None:
    """The colour of a text box's border (and a callout's line) when its default appearance (/DA) has it; else None.

    That of lines (G, RG) first; else one of letters (g, rg) other than black, which some programs use so (their text,
    black, is then in /DS), unless /DS gives the letters a colour: then it is theirs. Its background is then in its
    colour entry (/C).
    """
    found = [
        (operator, read)
        for first, last, operator in DA_COLOR.findall(text(annotation.get("/DA")))
        if (read := _written_numbers(f"{first} {last}")) is not None  # Else one is written wrong, such as "1.2.3".
    ]
    lines = [values for operator, values in found if operator in {"G", "RG"}]
    letters = [values for operator, values in found if operator in {"g", "rg"} and any(values)]
    if not lines and _colored_letters(annotation):
        return None
    chosen = lines or letters
    return _components(chosen[-1]) if chosen else None


def _written_numbers(written: str) -> list[float] | None:
    """The numbers written in a text, between spaces, as floats; None if one of them is not a number."""
    read = [number(value) for value in written.split()]
    return None if None in read else [value or 0.0 for value in read]


def _colored_letters(annotation: pikepdf.Dictionary) -> bool:
    """Whether a text box's default style (/DS) gives its letters a colour other than black."""
    found = DS_COLOR.search(text(annotation.get("/DS")))
    return found is not None and int(found.group(1), 16) != 0


def tint(color: tuple[float, float, float], strength: float) -> tuple[float, float, float]:
    """A colour at some strength over white: the soft fill of shapes and the faint background of text boxes."""
    red, green, blue = (1 - strength + strength * component for component in color)
    return red, green, blue


def _near(color: tuple[float, float, float], other: tuple[float, float, float]) -> bool:
    """Whether a colour read from a PDF is taken as another: as close as COLOR_TOLERANCE in each component."""
    return all(abs(a - b) <= COLOR_TOLERANCE for a, b in zip(color, other, strict=True))


def _color(value: object) -> tuple[float, float, float] | None:
    """Return an RGB colour (/C with three numbers), a grey (one number), or None for none or other colour spaces."""
    components = numbers(value)
    return None if components is None else _components(components)


def _components(components: list[float]) -> tuple[float, float, float] | None:
    """An RGB colour of three components, or a grey of one; None for other colour spaces."""
    if len(components) == 1:
        return components[0], components[0], components[0]
    if len(components) == 3:  # noqa: PLR2004 (red, green, blue)
        red, green, blue = (min(1.0, max(0.0, component)) for component in components)
        return red, green, blue
    return None
