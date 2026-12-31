"""What those who signed a PDF let others change in it: nothing here checks the signatures, only reads their limits.

The standard has two ways to say it, with the same three levels (ISO 32000-2, 12.8.2.2):

- A certification: a signature whose dictionary has a reference with the DocMDP transform, and its level in /P (2 if it
  does not say). The catalog names it in /Perms, but one that is only in the signature counts too.
- The lock of a signature field (/Lock, 12.7.5.5), whose level (/P) stands once the field is signed; without it, the
  lock is only about form fields, which Penfold does not fill in in a signed PDF.

Whoever signs may also lock form fields: some, all or all but some (/Lock, and the FieldMDP transform of the signature,
12.8.2.4). A new signature is a new field: if all are locked, or all but some, it would break the one that locks them.

With several, the strictest stands: what may be done without breaking any is what all of them allow (AllowedChanges).
No level includes the bookmarks, nor the pages. A level that is not one of the three is taken as the one that stands
when none is given, as a certification whose reference cannot be read is: whoever wrote them wanted a limit.
"""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass

import pikepdf

from penfold.document.forms import signature_dictionary, signed_fields
from penfold.document.pdf_values import name

# The three levels: nothing may change; forms may be filled in and signed; that, and annotating.
NOTHING = 1
FILLING_IN = 2
ANNOTATING = 3
LEVELS = (NOTHING, FILLING_IN, ANNOTATING)


@dataclass(frozen=True)
class AllowedChanges:
    """What those who signed a PDF let others do in it; without a limit, all that the standard has a level for.

    Attributes:
        annotate: add, change and delete annotations.
        fill_forms: fill in the form fields, or some of them.
        sign: sign it again, in a new field.
    """

    annotate: bool = True
    fill_forms: bool = True
    sign: bool = True


def signing_limit(pdf: pikepdf.Pdf) -> int | None:
    """The strictest level of changes that those who signed a PDF allow in it; None if none of them says."""
    return min(_limits(pdf), default=None)


def allowed_changes(pdf: pikepdf.Pdf) -> AllowedChanges:
    """What nobody who signed a PDF is against."""
    return _allowed(_limits(pdf), {action for field in signed_fields(pdf) for action in _locked_fields(field)})


def allowed_by(pdf: pikepdf.Pdf, field: pikepdf.Dictionary) -> AllowedChanges:
    """What the signature of a field allows, whatever others say."""
    certification, signature = _certification(pdf), signature_dictionary(field)
    certifies = (
        isinstance(certification, pikepdf.Dictionary)
        and signature is not None
        and signature.is_indirect
        and certification.objgen == signature.objgen
    )
    levels = [*(_of_certification(signature) if certifies else []), *_of_field(field)]
    return _allowed(levels, _locked_fields(field))


def _allowed(levels: Iterable[int], locked: set[str]) -> AllowedChanges:
    """What these levels allow, and these locks of form fields: "All", all of them "Include", or but them "Exclude"."""
    level = min(levels, default=ANNOTATING)
    return AllowedChanges(
        annotate=level == ANNOTATING,
        fill_forms=level != NOTHING and "All" not in locked,
        sign=level != NOTHING and locked.isdisjoint({"All", "Exclude"}),
    )


def _locked_fields(field: pikepdf.Dictionary) -> set[str]:
    """Which fields a signature says that it locks."""
    locks = [field.get("/Lock"), *_parameters(signature_dictionary(field), "FieldMDP")]
    return {name(lock.get("/Action")) for lock in locks if isinstance(lock, pikepdf.Dictionary)}


def _limits(pdf: pikepdf.Pdf) -> Iterator[int]:
    """The levels that the signatures of a PDF say, each as it stands."""
    certification = _certification(pdf)
    if certification is not None:
        yield from _of_certification(certification)
    for field in signed_fields(pdf):
        yield from _of_field(field)


def _certification(pdf: pikepdf.Pdf) -> pikepdf.Object | None:
    """The signature that the catalog says that certifies the PDF."""
    permissions = pdf.Root.get("/Perms")
    return permissions.get("/DocMDP") if isinstance(permissions, pikepdf.Dictionary) else None


def _of_certification(signature: object) -> list[int]:
    """The levels of the signature that certifies a PDF, which always has one."""
    return _of_references(signature) or [FILLING_IN]


def _of_field(field: pikepdf.Dictionary) -> Iterator[int]:
    """The levels that the signature of a field says, in it or in the lock of the field."""
    yield from _of_references(signature_dictionary(field))
    lock = field.get("/Lock")
    if isinstance(lock, pikepdf.Dictionary) and "/P" in lock:
        yield _level(lock.get("/P"))


def _of_references(signature: object) -> list[int]:
    """The levels of the references of a signature dictionary with the DocMDP transform."""
    return [
        _level(parameters.get("/P") if isinstance(parameters, pikepdf.Dictionary) else None)
        for parameters in _parameters(signature, "DocMDP")
    ]


def _parameters(signature: object, transform: str) -> list[object]:
    """What the references of a signature dictionary with a transform say of it (/TransformParams, 12.8.1)."""
    references = signature.get("/Reference") if isinstance(signature, pikepdf.Dictionary) else None
    if not isinstance(references, pikepdf.Array):
        return []
    return [
        reference.get("/TransformParams")
        for reference in [references[index] for index in range(len(references))]
        if isinstance(reference, pikepdf.Dictionary) and name(reference.get("/TransformMethod")) == transform
    ]


def _level(value: object) -> int:
    """One of the three levels, as it is written; the one of a certification that says none for anything else."""
    return next((level for level in LEVELS if value == level), FILLING_IN)
