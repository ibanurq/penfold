"""The fonts of a document: which its pages use, of what kind, and whether the PDF has them inside.

Read only, for Properties. A font the PDF does not have inside (not embedded) is replaced by a similar one of the
computer that shows or prints it, so the document may look different there. Reading every page of a long PDF takes a
while: read_fonts opens the files on its own, so that it can run in a worker thread.
"""

import enum
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pikepdf

# The prefix of a subset's name: six capital letters and a plus sign, such as "ABCDEF+Calibri" (9.6.4).
SUBSET_PREFIX = re.compile(r"^[A-Z]{6}\+")
# Where a font descriptor keeps the font program inside the PDF (9.9).
FONT_FILES = ("/FontFile", "/FontFile2", "/FontFile3")
# The kinds of font, by the subtype of the font (or of its descendant, for a composite font: 9.7).
KINDS = {
    "/Type1": "Type 1",
    "/MMType1": "Type 1",
    "/TrueType": "TrueType",
    "/Type3": "Type 3",
    "/CIDFontType0": "Type 1 (CFF)",
    "/CIDFontType2": "TrueType",
}
# How deep forms inside forms are looked into: deeper ones are left out (and so is a form that holds itself).
FORM_DEPTH = 8


class Embedding(enum.Enum):
    """Whether the PDF has a font inside: all of it, only the characters used (a subset), or not at all."""

    FULL = enum.auto()
    SUBSET = enum.auto()
    NONE = enum.auto()


@dataclass(frozen=True)
class Font:
    """A font of a document: its name without a subset prefix ("" if it has none), its kind and its embedding."""

    name: str
    kind: str
    embedding: Embedding


@dataclass(frozen=True)
class FontSource:
    """A PDF to read fonts from, with its open password, and the indices of its pages to read."""

    path: Path
    pages: tuple[int, ...]
    password: str = ""


def read_fonts(sources: list[FontSource]) -> list[Font]:
    """The fonts the pages of these PDFs use, each once, by name.

    Raises:
        pikepdf.PdfError, OSError: a PDF could not be read.
    """
    found: set[Font] = set()
    for source in sources:
        with pikepdf.open(source.path, password=source.password) as pdf:
            seen: set[tuple[int, int]] = set()
            for index in source.pages:
                found.update(_fonts_of(pdf.pages[index].obj.get("/Resources"), seen, 0))
    return sorted(found, key=lambda font: (font.name.casefold(), font.kind, font.embedding.value))


def _fonts_of(resources: object, seen: set[tuple[int, int]], depth: int) -> Iterator[Font]:
    """The fonts of some resources and of the forms they use, each object read once."""
    if not isinstance(resources, pikepdf.Dictionary):
        return
    fonts = resources.get("/Font")
    if isinstance(fonts, pikepdf.Dictionary):
        for _key, font in fonts.items():
            if isinstance(font, pikepdf.Dictionary) and _first_time(font, seen):
                yield describe(font)
    objects = resources.get("/XObject")
    if isinstance(objects, pikepdf.Dictionary) and depth < FORM_DEPTH:
        for _key, item in objects.items():
            if isinstance(item, pikepdf.Stream) and item.get("/Subtype") == "/Form" and _first_time(item, seen):
                yield from _fonts_of(item.get("/Resources"), seen, depth + 1)


def _first_time(item: pikepdf.Object, seen: set[tuple[int, int]]) -> bool:
    """Whether an object is read for the first time; a direct object always is."""
    if not item.is_indirect:
        return True
    if item.objgen in seen:
        return False
    seen.add(item.objgen)
    return True


def describe(font: pikepdf.Dictionary) -> Font:
    """What a font dictionary says of its font: its name, its kind and whether the PDF has it inside."""
    subtype = font.get("/Subtype")
    descriptor = font.get("/FontDescriptor")
    descendants = font.get("/DescendantFonts")
    if subtype == "/Type0" and isinstance(descendants, pikepdf.Array) and len(descendants):
        descendant = descendants[0]
        if isinstance(descendant, pikepdf.Dictionary):
            subtype = descendant.get("/Subtype")
            descriptor = descendant.get("/FontDescriptor")
    base_font = font.get("/BaseFont")
    raw_name = str(base_font)[1:] if isinstance(base_font, pikepdf.Name) else ""
    name = SUBSET_PREFIX.sub("", raw_name)
    program = _program(descriptor)
    kind = KINDS.get(str(subtype), str(subtype).lstrip("/"))
    if program is not None and program.get("/Subtype") == "/OpenType":
        kind = "OpenType"
    if subtype == "/Type3":
        # Its characters are drawn by the PDF itself.
        return Font(name, kind, Embedding.FULL)
    if program is None:
        return Font(name, kind, Embedding.NONE)
    return Font(name, kind, Embedding.SUBSET if name != raw_name else Embedding.FULL)


def _program(descriptor: object) -> pikepdf.Stream | None:
    """The font program a font descriptor has inside the PDF; None if it has none."""
    if not isinstance(descriptor, pikepdf.Dictionary):
        return None
    for key in FONT_FILES:
        program = descriptor.get(key)
        if isinstance(program, pikepdf.Stream):
            return program
    return None
