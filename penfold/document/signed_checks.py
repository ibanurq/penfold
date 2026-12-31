"""What is checked of a signed PDF once its annotations are written behind it, before it is put in place.

Only its annotations may have changed: not the content of its pages, nor their form fields, nor its signatures as they
are drawn (both are annotations too, of the type /Widget), nor anything else of the document. And nothing at all if
those who signed it are against annotating it, whatever the tools let do.
"""

import copy
from collections.abc import Iterator
from pathlib import Path

import pikepdf

from penfold.document.appending import ObjectId, open_as_it_is
from penfold.document.pdf_values import name
from penfold.document.signature_limits import allows_annotating
from penfold.errors import AppendError

# The annotations that Penfold never changes: the form fields and the signatures, and the links.
NOT_CHANGED = frozenset({"Widget", "Link"})


def check_only_annotations(opened: Path, written: Path, rewritten: frozenset[ObjectId], password: str = "") -> None:
    """Make sure that nothing but the annotations of a signed PDF changed in what was written from it.

    Args:
        opened: the PDF as it was opened.
        written: the file written, with all of it and the changes behind (appending.append_changes).
        rewritten: the objects of the PDF written again.
        password: what opens both, if they need it.

    Raises:
        AppendError: something else changed, or those who signed it do not allow changing its annotations.
        pikepdf.PdfError: a file cannot be read as a PDF.
    """
    with open_as_it_is(opened, password) as before, open_as_it_is(written, password) as after:
        if not allows_annotating(before):
            message = f"those who signed {opened} do not allow annotating it"
            raise AppendError(message)
        may_change = {key for page in before.pages for key in _that_may_change(page.obj)}
        if not rewritten <= may_change:
            message = f"{written} has changes in {sorted(rewritten - may_change)}, which are not annotations"
            raise AppendError(message)
        for index, (old, new) in enumerate(zip(before.pages, after.pages, strict=True)):
            if _but_annotations(old.obj) != _but_annotations(new.obj):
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


def _but_annotations(page: pikepdf.Object) -> bytes:
    """A page as it is written, but for the list of its annotations."""
    entries = copy.copy(page)
    if "/Annots" in entries:
        del entries["/Annots"]
    return entries.unparse()


def _not_changed(page: pikepdf.Object) -> list[tuple[ObjectId, bytes]]:
    """The annotations of a page that Penfold never changes, as they are written, in their order."""
    return [
        (annotation.objgen, annotation.unparse(resolved=True))
        for annotation in _annotations(page)
        if name(annotation.get("/Subtype")) in NOT_CHANGED
    ]
