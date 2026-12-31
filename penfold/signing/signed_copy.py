"""Signing a document: a copy of it, with its changes, and a signature behind.

First the document is written to a temporary file, as it is going to be signed. The signature then only adds to it
(document/appending.py), so all that was there stays byte for byte, as the signatures a PDF had need. What is written is
checked before it is put in place: if anything is not as it should, there is no signed copy, and nothing else changes.

It runs in a worker thread: the main thread takes a SigningPlan and keeps working.
"""

import logging
import shutil
import tempfile
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Self

import pikepdf

from penfold.document.appending import ObjectId, append_changes, can_append, check_appended, check_undamaged
from penfold.document.document import OpenDocument
from penfold.document.protection import Protection
from penfold.document.saving import SavePlan, put_in_place, save
from penfold.errors import InvalidTimestampError, SigningError
from penfold.signing.checks import check_only_signed
from penfold.signing.signature_field import Blank, add_signature
from penfold.signing.signer import Room, Signer
from penfold.signing.timestamp import AskServer

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SigningPlan:
    """What signing a document needs, taken from it at the moment the user signs.

    Attributes:
        saving: how the document is written, to the file of the signed copy.
        is_as_opened: nothing was changed in the document since it was opened: its file is signed as it is.
        limit: the level of changes that the signature allows afterwards (signature_limits.py); None for no limit.
        protection: the passwords and the permissions of the document, which its signed copy keeps.
    """

    saving: SavePlan
    is_as_opened: bool
    limit: int | None = None
    protection: Protection = field(default_factory=Protection)

    @classmethod
    def take(cls, document: OpenDocument, target: Path, limit: int | None = None) -> Self:
        """Copy what signing needs from a document, so that it can be done in another thread.

        Raises:
            ValueError: the document cannot be signed, or cannot be limited, as others signed it before.
        """
        if not document.can_be_signed:
            message = "this document cannot be signed"
            raise ValueError(message)
        if limit is not None and document.signed:
            message = "only the first signature of a document limits its changes"
            raise ValueError(message)
        return cls(document.save_plan(target), document.is_as_opened, limit, document.protection)


def sign_document(plan: SigningPlan, signer: Signer, ask: AskServer | None = None) -> None:
    """Write a signed copy of a document (in any thread), with a timestamp if there is a server to ask for it.

    Raises:
        NoTimestampAnswerError: the server does not answer; there is no copy.
        InvalidTimestampError: what it gives is not a good timestamp, or does not fit; there is no copy.
        SigningCancelledError: the user did not give the system what the key needs; there is no copy.
        SigningError: it could not be signed (its cause says why); what the file of the copy had is left as it was.
    """
    target = plan.saving.target
    try:
        with tempfile.TemporaryDirectory(prefix="penfold-") as folder:
            unsigned = Path(folder) / "unsigned.pdf"
            _write_unsigned(plan, unsigned, signer)
            put_in_place(target, lambda temporary: _write_signed(plan, unsigned, temporary, signer, ask))
    except SigningError:
        raise
    except Exception as error:
        # As when saving, whatever goes wrong has to be told: a PDF odd in a way not foreseen, a full disk…
        raise SigningError(str(target)) from error


def _write_unsigned(plan: SigningPlan, unsigned: Path, signer: Signer) -> None:
    """Write the document as it is going to be signed.

    One already signed keeps every byte, with its new annotations behind. Any other is only written again if it has
    changes or cannot be added to; not if it is damaged, as what others read in it may not be what is seen in Penfold.
    A PDF/A without changes goes on declaring itself as such, also written again: its standard takes signatures.

    Raises:
        SigningError: something in it could not be written, or it is damaged.
        SaveError: it could not be written.
        AppendError: it is damaged.
    """
    saving = replace(plan.saving, target=unsigned, verbatim=None, leaves=None)
    if saving.untouched is None:
        opened = saving.sources[0]
        with pikepdf.open(opened.path, password=opened.password) as pdf:
            check_undamaged(opened.path, pdf)
        if plan.is_as_opened and can_append(opened.path, opened.password):
            shutil.copyfile(opened.path, unsigned)
            return
    failed = save(saving, signer.encrypt)
    if failed:
        message = f"{failed} form fields could not be written"
        raise SigningError(message)


def _write_signed(plan: SigningPlan, unsigned: Path, written: Path, signer: Signer, ask: AskServer | None) -> None:
    """Write signed the PDF that has the document as it is going to be signed, and check it.

    Raises:
        InvalidTimestampError: the timestamp does not fit.
        SigningError: it could not be signed, or it is not as it should.
        AppendError: the PDF cannot be added to.
        OSError: a file cannot be read or written.
        pikepdf.PdfError: a file cannot be read as a PDF.
    """
    blank, moment, password = Blank(), datetime.now().astimezone(), plan.protection.password
    rewritten: frozenset[ObjectId] = append_changes(
        unsigned,
        written,
        lambda pdf: add_signature(pdf, blank, moment, plan.limit),
        password,
        signer.encrypt,
    )
    room = _write_places(written, unsigned.stat().st_size, blank)
    signature = signer.sign(room, ask).hex().encode()
    size = room.end - room.start - len("<>")
    if len(signature) > size:
        message = f"the signature takes {len(signature)} digits, and there is room for {size}"
        # Without the timestamp, which takes most of it, it may fit.
        raise SigningError(message) if ask is None else InvalidTimestampError(message)
    with written.open("r+b") as file:
        file.seek(room.start + 1)
        # The room left over is of zeros, as the standard says (12.8.3.3).
        file.write(signature.ljust(size, b"0"))
    check_appended(unsigned, written, password)
    check_only_signed(unsigned, written, rewritten, plan.limit, password)
    if not signer.is_signed(room):
        message = f"the signature of {written} is not good"
        raise SigningError(message)


def _write_places(written: Path, start: int, blank: Blank) -> Room:
    """Write what the signature covers in its place, once it is known; where the signature goes.

    What was added to the PDF starts at a place of the file: only there are the blanks looked for.

    Raises:
        SigningError: the blanks are not there, once each.
    """
    with written.open("r+b") as file:
        file.seek(start)
        added = file.read()
        places, contents = blank.written_places, blank.written_contents
        if added.count(places) != 1 or added.count(contents) != 1:
            message = f"{written} does not have room for one signature"
            raise SigningError(message)
        first = start + added.index(contents)
        behind = first + len(contents)
        covered = pikepdf.Array([0, first, behind, start + len(added) - behind]).unparse()
        file.seek(start + added.index(places))
        file.write(covered.ljust(len(places)))
    return Room(written, first, behind)
