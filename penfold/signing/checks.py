"""What is checked of a signed copy before it is put in place, besides the signature itself (signed_copy.py).

Signing only adds a signature field to the first page of the PDF. Nothing else may be different from what was going to
be signed: neither its pages, nor its other fields and annotations, nor the signatures it had, nor what they allow.
"""

import copy
from collections.abc import Iterator
from pathlib import Path

import pikepdf

from penfold.document.appending import ObjectId, open_as_it_is
from penfold.document.signature_limits import signing_limit
from penfold.document.signatures import read_signatures
from penfold.document.signed_file import signed_length
from penfold.errors import SigningError

# What signing changes, by what may be different in it: the entries of the catalog, of what it has and of the page.
CATALOG_ENTRIES = frozenset({"/AcroForm", "/Extensions", "/Perms"})
FORM_ENTRIES = frozenset({"/Fields", "/SigFlags"})
EXTENSIONS_ENTRIES = frozenset({"/ESIC"})
PERMISSIONS_ENTRIES = frozenset({"/DocMDP"})
PAGE_ENTRIES = frozenset({"/Annots"})


def check_only_signed(
    unsigned: Path, written: Path, rewritten: frozenset[ObjectId], limit: int | None, password: str = ""
) -> None:
    """Make sure that a PDF only has a new signature, that covers the whole file, with the limit it was to have.

    Args:
        unsigned: the PDF before signing it.
        written: the signed one, with all of it and the signature behind (appending.append_changes).
        rewritten: the objects of the first written again in the second.
        limit: the level of changes the new signature was to allow (signature_limits.py); None if it was to say none.
        password: what opens both, if they need it.

    Raises:
        SigningError: it has something else, or lacks something.
        pikepdf.PdfError: a file cannot be read as a PDF.
    """
    with open_as_it_is(unsigned, password) as before, open_as_it_is(written, password) as after:
        may_change = {item.objgen for item in _changed_by_signing(before) if item.is_indirect}
        if not rewritten <= may_change:
            message = f"{written} has changes in {sorted(rewritten - may_change)}, which signing does not touch"
            raise SigningError(message)
        for what, is_right in _comparisons(before, after, certifies=limit is not None):
            if not is_right:
                message = f"{written} has other changes than its signature, in its {what}"
                raise SigningError(message)
        signatures, had = read_signatures(after), read_signatures(before)
        # By what they cover too: two of the same person in the same second say the same.
        known = [(signature, signature.covered) for signature in had]
        new = [signature for signature in signatures if (signature, signature.covered) not in known]
        if len(new) != 1 or len(signatures) != len(had) + 1:
            message = f"{written} has {len(signatures)} signatures, {len(new)} of them new, and had {len(had)}"
            raise SigningError(message)
        limits = [each for each in (signing_limit(before), limit) if each is not None]
        if signing_limit(after) != min(limits, default=None):
            message = f"{written} does not have the limits it was to have"
            raise SigningError(message)
    if signed_length(written, new[0].covered) != written.stat().st_size:
        message = f"the signature of {written} does not cover it whole"
        raise SigningError(message)


def _changed_by_signing(pdf: pikepdf.Pdf) -> Iterator[pikepdf.Object]:
    """What signing may write again of what a PDF had."""
    form, page = _dictionary(pdf.Root, "/AcroForm"), pdf.pages[0].obj
    yield from (pdf.Root, form, _dictionary(pdf.Root, "/Extensions"), _dictionary(pdf.Root, "/Perms"), page)
    yield from (_array(form, "/Fields"), _array(page, "/Annots"))


def _comparisons(before: pikepdf.Pdf, after: pikepdf.Pdf, *, certifies: bool) -> Iterator[tuple[str, bool]]:
    """What signing touches, and whether each is as it was but for what it adds."""
    yield "catalog", _is_same_but(before.Root, after.Root, CATALOG_ENTRIES)
    for entry, own in (
        ("/AcroForm", FORM_ENTRIES),
        ("/Extensions", EXTENSIONS_ENTRIES),
        ("/Perms", PERMISSIONS_ENTRIES if certifies else frozenset()),
    ):
        yield entry, _is_same_but(_dictionary(before.Root, entry), _dictionary(after.Root, entry), own)
    form, new_form = _dictionary(before.Root, "/AcroForm"), _dictionary(after.Root, "/AcroForm")
    yield "fields", _has_one_more(_array(form, "/Fields"), _array(new_form, "/Fields"))
    page, new_page = before.pages[0].obj, after.pages[0].obj
    yield "first page", _is_same_but(page, new_page, PAGE_ENTRIES)
    yield "annotations", _has_one_more(_array(page, "/Annots"), _array(new_page, "/Annots"))


def _dictionary(holder: pikepdf.Object, entry: str) -> pikepdf.Object:
    """A dictionary that another has, empty if it has none."""
    found = holder.get(entry)
    return found if isinstance(found, pikepdf.Dictionary) else pikepdf.Dictionary()


def _array(holder: pikepdf.Object, entry: str) -> pikepdf.Object:
    """An array that a dictionary has, empty if it has none."""
    found = holder.get(entry)
    return found if isinstance(found, pikepdf.Array) else pikepdf.Array()


def _is_same_but(old: pikepdf.Object, new: pikepdf.Object, entries: frozenset[str]) -> bool:
    """Whether two dictionaries are written the same but for some of their entries."""
    return _without(old, entries) == _without(new, entries)


def _without(dictionary: pikepdf.Object, entries: frozenset[str]) -> bytes:
    kept = copy.copy(dictionary)
    for entry in entries:
        if entry in kept:
            del kept[entry]
    return kept.unparse(resolved=True)


def _has_one_more(old: pikepdf.Object, new: pikepdf.Object) -> bool:
    """Whether an array is another with one item more at its end."""
    if len(new) != len(old) + 1:
        return False
    return all(_written(old[index]) == _written(new[index]) for index in range(len(old)))


def _written(item: object) -> bytes:
    """An item of an array as it is written: one that is an object apart, by its number."""
    return pikepdf.Array([item]).unparse()
