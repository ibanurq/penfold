"""Bookmarks: the outline of a PDF (ISO 32000-1, 12.3.3), read as a tree.

Each bookmark keeps its title, its style (bold, italic, colour), whether it starts open, and where it leads: a page and,
if the destination gives one, the height to show, in points from the top of the page. Bookmarks of a PDF whose pages are
added come with them.
"""

import bisect
import itertools
import re
from collections.abc import Callable, Iterable, Iterator, Set
from dataclasses import dataclass, field, replace

import pikepdf

from penfold.document.destinations import destination_top, explicit_destination
from penfold.document.pdf_values import decoded

# /F flags of an outline item (ISO 32000-1, table 154).
ITALIC_FLAG = 1
BOLD_FLAG = 2
# A malformed outline could loop forever; no real outline is deeper or longer.
MAX_DEPTH = 64
MAX_ITEMS = 100_000
# How a destination shows its page (ISO 32000-1, 12.3.2.2): its type (/XYZ, /FitH…) and its numbers (None for null).
View = tuple[str, tuple[float | None, ...]]
# Where an item is in its outline: its position among its siblings at each level, from the top level down.
OutlinePlace = tuple[int, ...]
# An outline colour: red, green and blue, from 0 to 1.
Color = tuple[float, float, float]
# Gives each bookmark read or made its key.
_keys = itertools.count()
# A title taken from text selected in the document is cut at this length.
MAX_TITLE_FROM_TEXT = 150


@dataclass
class Bookmark:
    """One bookmark and the ones under it.

    Its page is the source index of the page it leads to (sources.py), and its origin the place of the outline item it
    was read from in the opened PDF (outline_items), whose destination or action is kept on saving. Its place, not its
    object number: a new version of the PDF numbers its objects anew (text_layers.py). An item that is not an object of
    its own, against the standard, gives none. A bookmark of a PDF added has no origin: its view keeps how its
    destination shows the page, to write it again on saving.

    Its key stays the same in its copies, which edits make (commands/bookmarks.py), so the view can select it again
    after an edit, an undo or a redo; it is not part of the bookmark, and leaves equality alone.
    """

    title: str
    page: int | None = None
    top: float | None = None
    bold: bool = False
    italic: bool = False
    color: Color | None = None
    is_open: bool = False
    children: list["Bookmark"] = field(default_factory=list)
    origin: OutlinePlace | None = None
    view: View | None = None
    key: int = field(default_factory=lambda: next(_keys), compare=False, repr=False)


def title_from_text(text: str) -> str:
    """Return a bookmark title from text selected in the document: on one line, and cut if it is long."""
    title = re.sub(r"\s+", " ", text).strip()
    return title if len(title) <= MAX_TITLE_FROM_TEXT else title[:MAX_TITLE_FROM_TEXT] + "…"


def is_same_outline(one: list[Bookmark], other: list[Bookmark]) -> bool:
    """Whether two outlines have the same bookmarks, leaving aside which are unfolded: seeing them changes it too."""
    return len(one) == len(other) and all(
        replace(mine, is_open=False, children=[]) == replace(theirs, is_open=False, children=[])
        and is_same_outline(mine.children, theirs.children)
        for mine, theirs in zip(one, other, strict=True)
    )


def topmost(bookmarks: list[Bookmark], chosen: Iterable[Bookmark]) -> list[Bookmark]:
    """Return those of the chosen bookmarks of an outline that are not under another chosen one, in outline order.

    They are the ones to move, since each takes the bookmarks under it along.
    """
    wanted = {id(bookmark) for bookmark in chosen}
    found: list[Bookmark] = []
    if not wanted:
        return found

    def walk(level: list[Bookmark]) -> None:
        for bookmark in level:
            if id(bookmark) in wanted:
                found.append(bookmark)
            else:
                walk(bookmark.children)

    walk(bookmarks)
    return found


def without_pages(bookmarks: list[Bookmark], source_indexes: Set[int]) -> list[Bookmark]:
    """Return the outline without the bookmarks that lead to these pages of the PDF, when they are deleted.

    The bookmarks under a removed one move up to its place. The outline given is left as it was: the bookmarks kept
    are new copies, so it can be put back on undo.
    """
    kept = []
    for bookmark in bookmarks:
        children = without_pages(bookmark.children, source_indexes)
        if bookmark.page is not None and bookmark.page in source_indexes:
            kept.extend(children)
        else:
            kept.append(replace(bookmark, children=children))
    return kept


def leading_to(bookmarks: list[Bookmark], source_indexes: Set[int]) -> list[Bookmark]:
    """Return only the bookmarks that lead to these pages, when they are extracted.

    The bookmarks under a bookmark left out move up to its place. The outline given is left as it was.
    """
    kept = []
    for bookmark in bookmarks:
        children = leading_to(bookmark.children, source_indexes)
        if bookmark.page is not None and bookmark.page in source_indexes:
            kept.append(replace(bookmark, children=children))
        else:
            kept.extend(children)
    return kept


def for_added_pages(bookmarks: list[Bookmark], first_page: int) -> list[Bookmark]:
    """Return the bookmarks of a PDF read to be added to another, whose pages are numbered from first_page.

    Only those that lead to a page are kept; the bookmarks under a removed one move up to its place. They lose their
    origin, which belongs to their own PDF.
    """
    kept = []
    for bookmark in bookmarks:
        children = for_added_pages(bookmark.children, first_page)
        if bookmark.page is None:
            kept.extend(children)
        else:
            kept.append(replace(bookmark, page=first_page + bookmark.page, origin=None, children=children))
    return kept


def with_inserted(
    bookmarks: list[Bookmark], inserted: list[Bookmark], first: int, position: Callable[[int], int | None]
) -> list[Bookmark]:
    """Return the outline with some bookmarks put where pages were inserted.

    They go after the last bookmark of the level that leads before the first page inserted, or inside it (unfolding
    it) if some bookmark under it leads to that page or after; first is the position of that page and position says
    where a page is now. Bookmarks without a page count as leading before. The outline given is left as it was.
    """

    def before(bookmark: Bookmark) -> bool:
        place = position(bookmark.page) if bookmark.page is not None else None
        return place is None or place < first

    def leads_from_first(level: list[Bookmark]) -> bool:
        return any(not before(bookmark) or leads_from_first(bookmark.children) for bookmark in level)

    earlier = [index for index, bookmark in enumerate(bookmarks) if before(bookmark)]
    if not earlier:
        return [*inserted, *bookmarks]
    last = earlier[-1]
    previous = bookmarks[last]
    if leads_from_first(previous.children):
        children = with_inserted(previous.children, inserted, first, position)
        return [*bookmarks[:last], replace(previous, is_open=True, children=children), *bookmarks[last + 1 :]]
    return [*bookmarks[: last + 1], *inserted, *bookmarks[last + 1 :]]


def read_bookmarks(pdf: pikepdf.Pdf) -> list[Bookmark]:
    """Return the top-level bookmarks of a PDF, each with its children; an empty list if it has none."""
    outlines = pdf.Root.get("/Outlines")
    if not isinstance(outlines, pikepdf.Dictionary):
        return []
    return _OutlineReader(pdf).read_siblings(outlines.get("/First"), ())


def outline_items(pdf: pikepdf.Pdf) -> dict[OutlinePlace, pikepdf.Dictionary]:
    """Return the items of a PDF's outline by their place, as read_bookmarks finds them: the origins of its bookmarks.

    Writing the PDF again, as a new version of it does (text_layers.py), numbers its objects anew but leaves its outline
    as it is: each item is found at the same place.
    """
    outlines = pdf.Root.get("/Outlines")
    items: dict[OutlinePlace, pikepdf.Dictionary] = {}
    if not isinstance(outlines, pikepdf.Dictionary):
        return items
    walk = _OutlineWalk()

    def add(first: object, parent: OutlinePlace) -> None:
        for place, item in walk.siblings(first, parent):
            items[place] = item
            add(item.get("/First"), place)

    add(outlines.get("/First"), ())
    return items


class _OutlineWalk:
    """Walks the outline items in reading order, guarding against loops and broken links."""

    def __init__(self) -> None:
        self._seen: set[tuple[int, int]] = set()

    def siblings(self, first: object, parent: OutlinePlace) -> Iterator[tuple[OutlinePlace, pikepdf.Dictionary]]:
        """The items of one level, from the first, each with its place; the levels under each are walked in between."""
        item, position = first, 0
        while isinstance(item, pikepdf.Dictionary) and len(parent) < MAX_DEPTH and len(self._seen) < MAX_ITEMS:
            if item.objgen != (0, 0):
                if item.objgen in self._seen:
                    return
                self._seen.add(item.objgen)
            yield (*parent, position), item
            item, position = item.get("/Next"), position + 1


class _OutlineReader:
    """Reads the outline items as bookmarks."""

    def __init__(self, pdf: pikepdf.Pdf) -> None:
        self._pdf = pdf
        self._pages = {page.obj.objgen: index for index, page in enumerate(pdf.pages)}
        self._walk = _OutlineWalk()

    def read_siblings(self, first: object, parent: OutlinePlace) -> list[Bookmark]:
        return [self._read_item(item, place) for place, item in self._walk.siblings(first, parent)]

    def _read_item(self, item: pikepdf.Dictionary, place: OutlinePlace) -> Bookmark:
        title = item.get("/Title")
        flags = _integer(item.get("/F"))
        count = _integer(item.get("/Count"))
        page, top, view = self._destination(item)
        return Bookmark(
            title=decoded(title) if isinstance(title, pikepdf.String) else "",
            page=page,
            top=top,
            italic=bool(flags & ITALIC_FLAG),
            bold=bool(flags & BOLD_FLAG),
            color=_color(item.get("/C")),
            is_open=count > 0,
            children=self.read_siblings(item.get("/First"), place),
            origin=place if item.is_indirect else None,
            view=view,
        )

    def _destination(self, item: pikepdf.Dictionary) -> tuple[int | None, float | None, View | None]:
        """Where an item leads: the page, the height to show and how it shows the page; all None if nowhere."""
        destination: object = item.get("/Dest")
        action = item.get("/A")
        if destination is None and isinstance(action, pikepdf.Dictionary) and action.get("/S") == pikepdf.Name.GoTo:
            destination = action.get("/D")
        explicit = explicit_destination(self._pdf, destination)
        if explicit is None:
            return None, None, None
        target, kind = explicit[0], explicit[1]
        page = self._pages.get(target.objgen) if isinstance(target, pikepdf.Dictionary) else None
        if page is None:
            return None, None, None
        view = (str(kind), tuple(_number(explicit[index]) for index in range(2, len(explicit))))
        return page, destination_top(self._pdf, explicit, page), view if isinstance(kind, pikepdf.Name) else None


def _integer(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _number(value: object) -> float | None:
    """Return a PDF number as a float; None for null or anything else."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _color(value: object) -> Color | None:
    """Return an outline colour (/C, three numbers from 0 to 1), or None if it has none or it is black."""
    if not isinstance(value, pikepdf.Array) or len(value) != 3:  # noqa: PLR2004 (red, green, blue)
        return None
    components = [_number(value[index]) for index in range(3)]
    if None in components:
        return None
    red, green, blue = (min(1.0, max(0.0, component or 0.0)) for component in components)
    if red == green == blue == 0:
        return None
    return red, green, blue


# Where a destination (its page's source index and a height) is in the document now; None if its page is not in it.
Place = Callable[[int, float | None], tuple[int, float | None] | None]


def _unchanged(page: int, top: float | None) -> tuple[int, float | None]:
    return page, top


class ReadingIndex:
    """Finds the bookmark of the section being read: the last one whose destination is before the reading point.

    Bookmarks are ordered by where they lead (page, then height), and by their place in the outline when they lead
    to the same point, so the deepest of several bookmarks at one place wins.
    """

    def __init__(self, bookmarks: list[Bookmark], place: Place = _unchanged) -> None:
        """Index the bookmarks of an outline (only those with a destination in the document).

        place says where each destination is now, after the pages were moved or turned.
        """
        entries: list[tuple[tuple[int, float, int], Bookmark]] = []
        self.parents: dict[int, Bookmark | None] = {}
        order = 0

        def walk(items: list[Bookmark], parent: Bookmark | None) -> None:
            nonlocal order
            for bookmark in items:
                self.parents[id(bookmark)] = parent
                placed = place(bookmark.page, bookmark.top) if bookmark.page is not None else None
                if placed is not None:
                    entries.append(((placed[0], placed[1] or 0.0, order), bookmark))
                order += 1
                walk(bookmark.children, bookmark)

        walk(bookmarks, None)
        entries.sort(key=lambda entry: entry[0])
        self._keys = [key for key, _bookmark in entries]
        self._bookmarks = [bookmark for _key, bookmark in entries]

    def at(self, page: int, top: float) -> Bookmark | None:
        """The bookmark of the section that contains this point (a page and a height from its top), if any."""
        position = bisect.bisect_right(self._keys, (page, top, MAX_ITEMS))
        return self._bookmarks[position - 1] if position > 0 else None

    def ancestors(self, bookmark: Bookmark) -> list[Bookmark]:
        """The bookmarks that contain this one, from its parent up to the top of the outline."""
        chain = []
        parent = self.parents.get(id(bookmark))
        while parent is not None:
            chain.append(parent)
            parent = self.parents.get(id(parent))
        return chain
