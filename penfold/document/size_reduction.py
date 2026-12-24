"""Reducing the size of a document: its images made smaller (smaller_images.py), and the file written compactly.

Nothing is taken out of the PDF. The images reduced are those the pages of the document use, and those of its
annotations that Penfold draws; the text and the drawings stay as they are, in their colors. As with recognized text
(text_layers.py), each source PDF is written again, apart, with its images made smaller, and the document reads from
that new version: undoing goes back to the version before.

Besides, the objects of the PDF are written compressed together when that takes less (SavePlan.compact), which loses
nothing; not in a PDF/A-1, whose standard forbids it.

The size a document would have is told before reducing it (SizeEstimator): some of its images, the largest ones and a
few of every size, are made smaller to see how much they lose, and the rest are taken to lose as much as those of their
size.

All of it takes a while: it runs in a thread, from a ReducePlan, a copy of what it needs taken in the main thread. The
images are made smaller several at a time; the PDFs are only read and written in that one thread.
"""

import contextlib
import io
import itertools
import tempfile
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

import pikepdf

from penfold.document.annotations import Annotation, read_annotations
from penfold.document.geometry import Size
from penfold.document.page_images import UsedImages
from penfold.document.pdf_values import numbers
from penfold.document.saving import SavePlan, save
from penfold.document.smaller_images import (
    ImageColor,
    Reduction,
    SmallerImage,
    StoredImage,
    is_changeable,
    smaller_image,
    stored_image,
    stored_length,
    stored_pixels,
    stored_transparency,
    write_image,
)
from penfold.document.sources import SourceFile, locate, new_version
from penfold.errors import PenfoldError, SaveError

# How many images are made smaller at a time, and how many pixels may wait in memory (an A4 at 300 pixels per inch has
# 8.7 million).
WORKERS = 4
PIXELS_AT_ONCE = 100_000_000
# To tell the size before reducing: how many of the largest images are made smaller, and how many of the rest, at least;
# more of them while they have no more pixels than these in all, about a second of work.
LARGEST_TRIED = 4
OTHERS_TRIED = 8
PIXELS_TRIED = 100_000_000
# The images inside the content of a page are taken out of it to be reduced; in color, only those of this many bytes:
# the smallest would take more as objects of their own.
INLINE_SIZE = 4096
# Writing the objects together is worth it if it takes less than this share of what the document takes.
COMPACT_SHARE = 0.999
# What reading the PDFs or writing them again may raise.
READING_ERRORS = (pikepdf.PdfError, pikepdf.DataDecodingError, OSError, ValueError, IndexError, PenfoldError)


class SizeReductionError(PenfoldError):
    """The size of the document could not be reduced, nor told: one of its PDFs cannot be read or written."""


@dataclass(frozen=True)
class ReducePlan:
    """What reducing needs, copied from the document at the moment (OpenDocument.reduce_plan).

    Attributes:
        save: how the document would be saved now; its target is never written.
        annotations: its annotations that keep a drawing (images and stamps), those of the PDFs too.
        file_size: the bytes its file has, if it is as the document is now; None if it has changes or no file yet.
        may_compact: whether its objects may be written together (not in a PDF/A-1).
    """

    save: SavePlan
    annotations: tuple[Annotation, ...] = ()
    file_size: int | None = None
    may_compact: bool = True


@dataclass(frozen=True)
class SizeChange:
    """The size of the document before and after reducing it, in bytes."""

    before: int
    after: int

    @property
    def percentage(self) -> int:
        """How much it changes, as a percentage, rounded: -81 if it takes 81 % less; never -100."""
        return max(round((self.after - self.before) / max(self.before, 1) * 100), -99)


@dataclass(frozen=True)
class ReducedDocument:
    """What reducing a document made, for the edit that puts it in place (commands/size.py).

    Attributes:
        versions: the new versions of the source PDFs that changed, by their position.
        annotations: the annotations whose drawing changed, each with its copy with the new drawing.
        compact: whether the document is to be saved with its objects written together.
        size: the size of the document, before and now.
        is_changed: whether anything changed: if not, there is no edit to make.
    """

    versions: dict[int, SourceFile]
    annotations: tuple[tuple[Annotation, Annotation], ...]
    compact: bool
    size: SizeChange
    is_changed: bool

    def close(self) -> None:
        """Remove the new versions, if they are not to be used."""
        for version in self.versions.values():
            version.close()


class _Image(NamedTuple):
    """An image to reduce: its object, how large it is drawn at most, and whether it is another's transparency."""

    stream: pikepdf.Stream
    drawn: Size | None
    is_transparency: bool = False


@dataclass
class _Images:
    """A PDF open to reduce its images: a source of the document, or the drawing of an annotation.

    Times is how many times it goes into the document: the drawing of several annotations, one for each.
    """

    pdf: pikepdf.Pdf
    images: list[_Image]
    times: int = 1
    changed: bool = field(default=False, init=False)


class _OpenPdfs(contextlib.ExitStack):
    """The PDFs of a document open to reduce their images, each found with the pages that use it; closed at the end."""

    def __init__(self, plan: ReducePlan, inline_size: int) -> None:
        """Open the PDFs and find their images; those inside the content of a page from inline_size bytes.

        Raises:
            PdfError, OSError, ValueError: one cannot be read.
        """
        super().__init__()
        try:
            self.sources = dict(self._open_sources(plan.save, inline_size))
            self.drawings = dict(self._open_drawings(plan))
        except BaseException:
            self.close()
            raise

    @property
    def all(self) -> list[_Images]:
        """Every PDF open."""
        return [*self.sources.values(), *self.drawings.values()]

    def changeable(self, color: ImageColor) -> list[tuple[_Images, _Image]]:
        """The images that can be made smaller in a color, each with its PDF."""
        return [(found, image) for found in self.all for image in found.images if is_changeable(image.stream, color)]

    def _open_sources(self, plan: SavePlan, inline_size: int) -> Iterator[tuple[int, _Images]]:
        """The source PDFs with pages in the document, by their position."""
        pages: dict[int, list[tuple[int, int]]] = {}
        for shown in plan.pages:
            source, index = locate(plan.sources, shown.source_index)
            pages.setdefault(source, []).append((index, shown.source_index))
        removed: dict[int, set[int]] = {}
        for source_index, origin in plan.removed:
            removed.setdefault(source_index, set()).add(origin)
        for source, places in sorted(pages.items()):
            span = plan.sources[source]
            pdf = self.enter_context(pikepdf.open(span.path, password=span.password))
            used = UsedImages()
            for index, source_index in sorted(places):
                page = pdf.pages[index]
                page.externalize_inline_images(min_size=inline_size)
                used.add_page(page, left_out=removed.get(source_index, ()))
            yield source, _Images(pdf, _with_transparencies(used))

    def _open_drawings(self, plan: ReducePlan) -> Iterator[tuple[bytes, _Images]]:
        """The drawings of the annotations that Penfold writes, each once, as large as the largest that shows it."""
        shown: dict[bytes, list[Annotation]] = {}
        for annotation in plan.annotations:
            if annotation.managed:
                shown.setdefault(annotation.drawing, []).append(annotation)
        for drawing, annotations in shown.items():
            pdf = self.enter_context(pikepdf.open(io.BytesIO(drawing)))
            page = pdf.pages[0]
            used = UsedImages()
            used.add_page(page, scale=max(_stretch(page, annotation) for annotation in annotations))
            yield drawing, _Images(pdf, _with_transparencies(used), len(annotations))


def _stretch(page: pikepdf.Page, annotation: Annotation) -> float:
    """How much larger than its page the drawing of an annotation is shown, however the page is turned."""
    left, top, right, bottom = annotation.rectangle
    shown = sorted((right - left, bottom - top))
    x0, y0, x1, y1 = numbers(page.obj.get("/MediaBox")) or (0.0, 0.0, 0.0, 0.0)
    kept = sorted((abs(x1 - x0), abs(y1 - y0)))
    return max(side / max(own, 1.0) for side, own in zip(shown, kept, strict=True))


def _with_transparencies(used: UsedImages) -> list[_Image]:
    """The images some pages use, each followed by what says where it is transparent, if it has it (once each)."""
    found: list[_Image] = []
    seen: set[tuple[int, int]] = set()
    for image in used.images:
        found.append(_Image(image.image, image.size))
        transparency = image.image.get("/SMask")
        if isinstance(transparency, pikepdf.Stream) and transparency.objgen not in seen:
            seen.add(transparency.objgen)
            found.append(_Image(transparency, image.size, is_transparency=True))
    return found


class SizeEstimator:
    """Tells the size the document would have, reduced in each way.

    It holds PDFs open: it is made, used and closed in one thread.
    """

    def __init__(self, plan: ReducePlan) -> None:
        """Get ready; nothing is read until the first estimate."""
        self._plan = plan
        self._pdfs: _OpenPdfs | None = None
        # What the document takes now, and what it would take saved compactly, with its images as they are.
        self._before = 0
        self._compact = 0

    def estimate(self, reduction: Reduction, stopped: Callable[[], bool] = lambda: False) -> SizeChange | None:
        """The size of the document now and, more or less, after a reduction; None if it was stopped.

        Raises:
            SizeReductionError: the document cannot be read, or not written to know its size.
        """
        try:
            if self._pdfs is None:
                self._pdfs = _OpenPdfs(self._plan, INLINE_SIZE)
                self._compact = _written_size(self._plan.save, compact=self._plan.may_compact)
                self._before = _size_now(self._plan)
            saved = self._saved(self._pdfs.changeable(reduction.color), reduction, stopped)
        except READING_ERRORS as error:
            raise SizeReductionError(str(self._plan.save.target)) from error
        return None if saved is None else SizeChange(self._before, max(self._compact - saved, 0))

    def close(self) -> None:
        """Close the PDFs."""
        if self._pdfs is not None:
            self._pdfs.close()
            self._pdfs = None

    def _saved(
        self, images: list[tuple[_Images, _Image]], reduction: Reduction, stopped: Callable[[], bool]
    ) -> int | None:
        """How many bytes a reduction takes off the images, more or less; None if it was stopped."""
        lengths = [stored_length(image.stream) * found.times for found, image in images]
        groups = _groups(lengths, [stored_pixels(image.stream) for _found, image in images])
        tried = [images[group[len(group) // 2]] for group in groups]
        saved = 0.0
        made = 0
        for group, (_found, image, smaller) in zip(groups, _made_smaller(tried, reduction, stopped), strict=False):
            made += 1
            if smaller is not None:
                old = max(stored_length(image.stream), 1)
                saved += sum(lengths[index] for index in group) * (1 - len(smaller.data) / old)
        return round(saved) if made == len(groups) else None


def _groups(lengths: Sequence[int], pixels: Sequence[int]) -> list[list[int]]:
    """The images, by their place, in groups of about the same length, of which one is tried.

    The largest are alone, and the rest in a few groups: as many as may be tried in a while, by their pixels.
    """
    places = sorted(range(len(lengths)), key=lambda place: -lengths[place])
    largest, others = places[:LARGEST_TRIED], places[LARGEST_TRIED:]
    usual = max(sum(pixels[place] for place in others), 1) / max(len(others), 1)
    left = PIXELS_TRIED - sum(pixels[place] for place in largest)
    count = min(max(OTHERS_TRIED, int(left / usual)), len(others))
    bounds = [len(others) * step // count for step in range(count + 1)] if count else []
    return [[place] for place in largest] + [others[start:end] for start, end in itertools.pairwise(bounds)]


def reduce_size(
    plan: ReducePlan,
    reduction: Reduction,
    progress: Callable[[int, int], object] = lambda _done, _total: None,
    stopped: Callable[[], bool] = lambda: False,
) -> ReducedDocument | None:
    """Make the images of a document smaller (in any thread); None if it was stopped, and nothing is left then.

    Progress is told how many images are done, and of how many.

    Raises:
        SizeReductionError: the document cannot be read, or not written again.
    """
    versions: dict[int, SourceFile] = {}
    try:
        with _OpenPdfs(plan, INLINE_SIZE if reduction.color is ImageColor.COLOR else 0) as pdfs:
            images = pdfs.changeable(reduction.color)
            total = sum(not image.is_transparency for _found, image in images)
            done = 0
            progress(done, total)
            for found, image, smaller in _made_smaller(images, reduction, stopped):
                if smaller is not None:
                    write_image(image.stream, smaller)
                    found.changed = True
                if not image.is_transparency:
                    done += 1
                    progress(done, total)
            if stopped():
                return None
            for source, found in pdfs.sources.items():
                if found.changed:
                    versions[source] = _version(found.pdf, plan.save.sources[source].password)
            drawings = {drawing: _written(found.pdf) for drawing, found in pdfs.drawings.items() if found.changed}
        annotations = tuple(_redrawn(plan, versions, drawings))
        reduced = _measured(plan, versions, annotations)
        if not stopped():
            return reduced
    except READING_ERRORS as error:
        _close(versions)
        raise SizeReductionError(str(plan.save.target)) from error
    except BaseException:
        _close(versions)
        raise
    _close(versions)
    return None


def _close(versions: dict[int, SourceFile]) -> None:
    for version in versions.values():
        version.close()


def _made_smaller(
    images: Iterable[tuple[_Images, _Image]], reduction: Reduction, stopped: Callable[[], bool]
) -> Iterator[tuple[_Images, _Image, SmallerImage | None]]:
    """Make some images smaller, several at a time; each comes with its smaller one, in order, or None to leave it.

    The PDFs are read here, in the thread that asks for the next one, and only as many as may wait in memory. Stopped,
    no more come.
    """
    waiting: deque[tuple[_Images, _Image, int, Future[SmallerImage | None]]] = deque()
    pixels = 0
    with ThreadPoolExecutor(WORKERS) as workers:
        try:
            for found, image in images:
                stored = _read(image, reduction.color)
                size = 0 if stored is None else stored.size[0] * stored.size[1]
                while waiting and (len(waiting) > WORKERS or pixels + size > PIXELS_AT_ONCE):
                    if stopped():
                        return
                    first, its_image, its_size, making = waiting.popleft()
                    pixels -= its_size
                    yield first, its_image, making.result()
                pixels += size
                waiting.append((found, image, size, workers.submit(_make_smaller, stored, reduction)))
            while waiting and not stopped():
                first, its_image, _size, making = waiting.popleft()
                yield first, its_image, making.result()
        finally:
            workers.shutdown(wait=True, cancel_futures=True)


def _read(image: _Image, color: ImageColor) -> StoredImage | None:
    if image.is_transparency:
        return stored_transparency(image.stream, image.drawn)
    return stored_image(image.stream, image.drawn, color)


def _make_smaller(stored: StoredImage | None, reduction: Reduction) -> SmallerImage | None:
    return None if stored is None else smaller_image(stored, reduction)


def _version(pdf: pikepdf.Pdf, password: str) -> SourceFile:
    """The new version of a source PDF, with its encryption and its metadata as they are."""
    return new_version(lambda path: pdf.save(path, encryption=pdf.is_encrypted, fix_metadata_version=False), password)


def _written(pdf: pikepdf.Pdf) -> bytes:
    written = io.BytesIO()
    pdf.save(written)
    return written.getvalue()


def _redrawn(
    plan: ReducePlan, versions: dict[int, SourceFile], drawings: dict[bytes, bytes]
) -> Iterator[tuple[Annotation, Annotation]]:
    """The annotations whose drawing changed, each with its copy with the new one.

    One of a PDF is not drawn by Penfold, but it would be if it changed: it takes its drawing from the new version.
    """
    spans = plan.save.sources
    read: dict[int, dict[tuple[int, int | None], bytes]] = {}
    for annotation in plan.annotations:
        source, _index = locate(spans, annotation.page)
        if annotation.managed:
            drawing = drawings.get(annotation.drawing)
        elif source in versions:
            if source not in read:
                found = read_annotations(versions[source].pdf, spans[source].start)
                read[source] = {(item.page, item.origin): item.drawing for item in found}
            drawing = read[source].get((annotation.page, annotation.origin))
        else:
            drawing = None
        if drawing:
            yield annotation, replace(annotation, drawing=drawing)


def _measured(
    plan: ReducePlan, versions: dict[int, SourceFile], annotations: tuple[tuple[Annotation, Annotation], ...]
) -> ReducedDocument:
    """What was made, with the size the document takes with it: it is written to know it.

    Raises:
        SaveError: it cannot be written.
    """
    spans = tuple(
        replace(span, path=versions[source].path) if source in versions else span
        for source, span in enumerate(plan.save.sources)
    )
    redrawn = {id(before): after for before, after in annotations}
    written = tuple(redrawn.get(id(annotation), annotation) for annotation in plan.save.annotations)
    reduced = replace(plan.save, sources=spans, annotations=written, changed=True)
    size = _written_size(reduced, compact=plan.save.compact)
    compact = plan.save.compact
    if plan.may_compact and not compact:
        together = _written_size(reduced, compact=True)
        compact = together < size * COMPACT_SHARE
        size = together if compact else size
    changed = bool(versions or annotations) or compact != plan.save.compact
    return ReducedDocument(versions, annotations, compact, SizeChange(_size_now(plan), size), changed)


def _size_now(plan: ReducePlan) -> int:
    """The bytes the document takes as it is: those of its file or, if it has changes, those it would have if saved."""
    return _written_size(plan.save, compact=plan.save.compact) if plan.file_size is None else plan.file_size


def _written_size(plan: SavePlan, *, compact: bool) -> int:
    """The bytes a document takes once saved: it is written to a temporary file.

    Raises:
        SaveError: it cannot be written.
    """
    with tempfile.TemporaryDirectory(prefix="penfold-") as folder:
        target = Path(folder) / "size.pdf"
        save(replace(plan, target=target, compact=compact))
        try:
            return target.stat().st_size
        except OSError as error:
            raise SaveError(str(target)) from error
