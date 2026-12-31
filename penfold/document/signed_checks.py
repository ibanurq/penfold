"""What is checked of a signed PDF whose changes are written behind it, before that and before it is put in place.

Only its annotations may have changed, and its bookmarks if they were to: not the content of its pages, nor their form
fields, nor its signatures as they are drawn (both are annotations too, of the type /Widget), nor anything else of the
document. And nothing at all against those who signed it, whatever the tools let do, unless the user chose to go on
despite them ("Allow Changes That Invalidate the Digital Signature").
"""

from collections.abc import Iterator
from pathlib import Path

import pikepdf

from penfold.document.appending import ObjectId, open_as_it_is
from penfold.document.pdf_values import name, written_without
from penfold.document.signature_limits import allowed_changes
from penfold.errors import AppendError

# The annotations that Penfold never changes: the form fields and the signatures, and the links.
ANNOTATIONS = frozenset({"/Annots"})
OUTLINE = frozenset({"/Outlines"})
NOT_CHANGED = frozenset({"Widget", "Link"})


def check_allowed(pdf: pikepdf.Pdf, *, bookmarks: bool) -> None:
    """Make sure that those who signed a PDF are not against changing its annotations, nor its bookmarks if they are to.

    Raises:
        AppendError: they are. Of the bookmarks they always are: no level of changes includes them.
    """
    if bookmarks or not allowed_changes(pdf).annotate:
        message = f"those who signed {pdf.filename} do not allow it"
        raise AppendError(message)


def check_only_annotations(
    opened: Path, written: Path, rewritten: frozenset[ObjectId], password: str = "", *, bookmarks: bool = False
) -> None:
    """Make sure that nothing but the annotations of a signed PDF changed in what was written from it.

    Args:
        opened: the PDF as it was opened.
        written: the file written, with all of it and the changes behind (appending.append_changes).
        rewritten: the objects of the PDF written again.
        password: what opens both, if they need it.
        bookmarks: its bookmarks were to change too.

    Raises:
        AppendError: something else changed.
        pikepdf.PdfError: a file cannot be read as a PDF.
    """
    with open_as_it_is(opened, password) as before, open_as_it_is(written, password) as after:
        may_change = {key for page in before.pages for key in _that_may_change(page.obj)}
        if bookmarks:
            may_change.add(before.Root.objgen)
        if written_without(before.Root, OUTLINE) != written_without(after.Root, OUTLINE):
            message = f"{written} has changes in its catalog, not only in its bookmarks"
            raise AppendError(message)
        if not rewritten <= may_change:
            message = f"{written} has changes in {sorted(rewritten - may_change)}, which are not annotations"
            raise AppendError(message)
        for index, (old, new) in enumerate(zip(before.pages, after.pages, strict=True)):
            if written_without(old.obj, ANNOTATIONS) != written_without(new.obj, ANNOTATIONS):
                message = f"{written} has changes in its page {index + 1}, not only in its annotations"
                raise AppendError(message)
            if _not_changed(old.obj) != _not_changed(new.obj):
                message = f"{written} has changes in the form fields, signatures or links of its page {index + 1}"
                raise AppendError(message)


def _that_may_change(page: pikepdf.Object) -> Iterator[ObjectId]:
    """The objects of a page that changing its annotations may write again: itself, as it lists them, and theirs."""
    yield page.objgen
    annots = page.get("/Annots")
    if isinstance(annots, pikepdf.Array) and annots.is_indirect:
        yield annots.objgen
    for annotation in _annotations(page):
        if name(annotation.get("/Subtype")) in NOT_CHANGED:
            continue
        yield annotation.objgen
        popup = annotation.get("/Popup")
        if isinstance(popup, pikepdf.Dictionary) and name(popup.get("/Subtype")) == "Popup":
            yield popup.objgen


def _annotations(page: pikepdf.Object) -> list[pikepdf.Object]:
    """What a page lists as its annotations, but null and numbers."""
    annots = page.get("/Annots")
    if not isinstance(annots, pikepdf.Array):
        return []
    items = [annots[index] for index in range(len(annots))]
    return [item for item in items if isinstance(item, pikepdf.Dictionary)]


def _not_changed(page: pikepdf.Object) -> list[tuple[ObjectId, bytes]]:
    """The annotations of a page that Penfold never changes, as they are written, in their order."""
    return [
        (annotation.objgen, annotation.unparse(resolved=True))
        for annotation in _annotations(page)
        if name(annotation.get("/Subtype")) in NOT_CHANGED
    ]
