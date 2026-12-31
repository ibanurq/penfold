"""The source PDFs of a document read with Poppler: the page of each source index (document/sources.py)."""

import bisect
from collections.abc import Callable, Collection
from typing import NamedTuple

from gi.repository import GLib, Poppler

from penfold.document.sources import Spans, locate

# How far apart two rectangles of an annotation may be, in points, and still be the same: Poppler reads them as floats.
RECT_TOLERANCE = 0.01


class DrawnAnnotation(NamedTuple):
    """An annotation of a PDF that Poppler draws, as Penfold finds it among those of its page (document/annotations.py).

    Its subtype ("StrikeOut"), its drawn place (its place among those of its subtype on the page), its unique name
    (/NM), if any, and its rectangle as the PDF has it (/Rect: left, bottom, right, top), if it can be read.
    """

    subtype: str
    place: int
    name: str
    rect: tuple[float, float, float, float] | None


class PopplerSources:
    """Poppler's copies of the source PDFs, for one thread, each opened when one of its pages is first needed.

    A Poppler document must not be shared between threads, so every thread that reads pages has its own. A source read
    from a new version of its PDF (with text recognized on it) is opened again, and the copy before is let go.
    """

    def __init__(self, spans: Callable[[], Spans]) -> None:
        """Read the sources that a function gives; they may grow as PDFs are added to the document."""
        self._spans = spans
        # Each source's PDF, by the source index of its first page, with the address it was opened from.
        self._documents: dict[int, tuple[str, Poppler.Document]] = {}
        # The annotations hidden on each page, by source index, with their flags before.
        self._hidden: dict[int, dict[DrawnAnnotation, tuple[Poppler.Annot, Poppler.AnnotFlag]]] = {}

    def page(self, source_index: int) -> Poppler.Page:
        """The page with this source index.

        Raises:
            GLib.Error: Poppler cannot open its PDF.
        """
        document, start = self.document(source_index)
        return document.get_page(source_index - start)

    def document(self, source_index: int) -> tuple[Poppler.Document, int]:
        """The PDF a page comes from, and the source index of that PDF's first page.

        Raises:
            GLib.Error: Poppler cannot open the PDF.
        """
        spans = self._spans()
        span = spans[locate(spans, source_index)[0]]
        uri = GLib.filename_to_uri(str(span.path.resolve()), None)
        opened = self._documents.get(span.start)
        if opened is None or opened[0] != uri:
            document = Poppler.Document.new_from_file(uri, span.password or None)
            self._documents[span.start] = (uri, document)
            if opened is not None:
                # The annotations left out were those of the copy let go.
                for index in range(span.start, span.start + span.page_count):
                    self._hidden.pop(index, None)
            return document, span.start
        return opened[1], span.start

    def hide_annotations(self, source_index: int, hidden: Collection[DrawnAnnotation]) -> None:
        """Leave out these annotations of a page when it is drawn, and show again those left out before."""
        self.document(source_index)  # Opened again from a new version of its PDF, nothing is left out yet.
        before = self._hidden.get(source_index, {})
        if not hidden and not before:
            return
        for key in set(before) - set(hidden):
            annotation, flags = before.pop(key)
            annotation.set_flags(flags)
        new = [key for key in hidden if key not in before]
        if new:
            on_page = _PageAnnotations(self.page(source_index))
            for key in new:
                found = on_page.find(key)
                if found is not None:
                    flags = found.get_flags()
                    found.set_flags(flags | Poppler.AnnotFlag.HIDDEN)
                    before[key] = (found, flags)
        self._hidden[source_index] = before


class _PageAnnotations:
    """The annotations Poppler reads on a page, to find those Penfold knows among them.

    Poppler is asked the type of an annotation only to tell apart two that are alike otherwise: it does not know every
    type (rich media annotations, say), and warns when it is asked the type of one of those. The rest it is asked only
    once: a page of a form may have hundreds of fields, each looked for among all.
    """

    def __init__(self, page: Poppler.Page) -> None:
        """Read the annotations of a page."""
        self._annotations = [mapping.annot for mapping in page.get_annot_mapping()]
        crop = page.get_crop_box()
        self._named: dict[str, list[int]] = {}
        # The rectangle of each, as the PDF has it (Poppler gives it from the corner of the page's crop box), with its
        # place in the list, by their left sides.
        self._rects: list[tuple[tuple[float, float, float, float], int]] = []
        for index, annotation in enumerate(self._annotations):
            self._named.setdefault(annotation.get_name() or "", []).append(index)
            read = annotation.get_rectangle()
            rect = (read.x1 + crop.x1, read.y1 + crop.y1, read.x2 + crop.x1, read.y2 + crop.y1)
            self._rects.append((rect, index))
        self._rects.sort()
        self._types: dict[int, str] = {}

    def find(self, key: DrawnAnnotation) -> Poppler.Annot | None:
        """The annotation with this unique name; else, the one with this rectangle; else, the one at this drawn place.

        When the name is not unique, or several have the rectangle, the type and the drawn place tell them apart.
        """
        found = self._found(key)
        return None if found is None else self._annotations[found]

    def _found(self, key: DrawnAnnotation) -> int | None:
        """The place in the page's list of the annotation find looks for."""
        named = self._named.get(key.name, []) if key.name else []
        if len(named) == 1:
            return named[0]
        if key.rect is not None:
            alike = self._with_rect(key.rect)
            if len(alike) == 1:
                return alike[0]
            if alike:
                return self._among(key, alike)
        return self._at_place(key)

    def _among(self, key: DrawnAnnotation, alike: list[int]) -> int | None:
        """Of several annotations alike, the one at this drawn place, else the only one of this type; else none."""
        placed = self._at_place(key)
        if placed in alike:
            return placed
        of_type = [index for index in alike if self._type(index) == key.subtype.lower()]
        return of_type[0] if len(of_type) == 1 else None

    def _with_rect(self, rect: tuple[float, float, float, float]) -> list[int]:
        """The annotations that have this rectangle, by their place in the list, in order."""
        first = bisect.bisect_left(self._rects, rect[0] - RECT_TOLERANCE, key=lambda item: item[0][0])
        last = bisect.bisect_right(self._rects, rect[0] + RECT_TOLERANCE, key=lambda item: item[0][0])
        return sorted(
            index
            for found, index in self._rects[first:last]
            if all(abs(one - other) <= RECT_TOLERANCE for one, other in zip(found, rect, strict=True))
        )

    def _at_place(self, key: DrawnAnnotation) -> int | None:
        """The annotation at this drawn place among those of its type."""
        of_type = [index for index in range(len(self._annotations)) if self._type(index) == key.subtype.lower()]
        return of_type[key.place] if key.place < len(of_type) else None

    def _type(self, index: int) -> str:
        """The type of an annotation, as its subtype in lower case ("strikeout"), asked of Poppler only once."""
        if index not in self._types:
            self._types[index] = self._annotations[index].get_annot_type().value_nick.replace("-", "")
        return self._types[index]
