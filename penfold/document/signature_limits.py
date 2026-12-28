"""What those who signed a PDF let others change in it: nothing here checks the signatures, only reads their limits.

The standard has two ways to say it, with the same three levels (ISO 32000-2, 12.8.2.2):

- A certification: a signature whose dictionary has a reference with the DocMDP transform, and its level in /P (2 if it
  does not say). The catalog names it in /Perms, but one that is only in the signature counts too.
- The lock of a signature field (/Lock, 12.7.5.5), whose level (/P) stands once the field is signed; without it, the
  lock is only about form fields, which Penfold does not fill in in a signed PDF.

Whoever signs may also lock form fields: some, all or all but some (/Lock, and the FieldMDP transform of the signature,
12.8.2.4). A new signature is a new field: if all are locked, or all but some, it would break the one that locks them.

With several, the strictest stands. A level that is not one of the three is taken as the one that stands when none is
given, as a certification whose reference cannot be read is: whoever wrote them wanted a limit.
"""

from collections.abc import Iterator

import pikepdf

from penfold.document.forms import signed_fields
from penfold.document.pdf_values import name
from penfold.document.signatures import signature_dictionary

# The three levels: nothing may change; forms may be filled in and signed; that, and annotating.
NOTHING = 1
FILLING_IN = 2
ANNOTATING = 3
LEVELS = (NOTHING, FILLING_IN, ANNOTATING)


def signing_limit(pdf: pikepdf.Pdf) -> int | None:
    """The strictest level of changes that those who signed a PDF allow in it; None if none of them says."""
    return min(_limits(pdf), default=None)


def allows_annotating(pdf: pikepdf.Pdf) -> bool:
    """Whether nobody who signed a PDF is against annotating it."""
    return signing_limit(pdf) in {None, ANNOTATING}


def allows_signing(pdf: pikepdf.Pdf) -> bool:
    """Whether nobody who signed a PDF is against signing it again, in a new field."""
    return signing_limit(pdf) != NOTHING and not any(_locks_new_fields(field) for field in signed_fields(pdf))


def _locks_new_fields(field: pikepdf.Dictionary) -> bool:
    """Whether a signature locks the fields that it does not name: all of them, or all but some."""
    locks = [field.get("/Lock"), *_parameters(signature_dictionary(field), "FieldMDP")]
    return any(
        isinstance(lock, pikepdf.Dictionary) and name(lock.get("/Action")) in {"All", "Exclude"} for lock in locks
    )


def _limits(pdf: pikepdf.Pdf) -> Iterator[int]:
    """The levels that the signatures of a PDF say, each as it stands."""
    permissions = pdf.Root.get("/Perms")
    certification = permissions.get("/DocMDP") if isinstance(permissions, pikepdf.Dictionary) else None
    if certification is not None:
        yield from _of_references(certification) or [FILLING_IN]
    for field in signed_fields(pdf):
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
