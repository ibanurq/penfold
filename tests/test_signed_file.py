"""The file a signature was made in, got back from a PDF changed since then; and when it cannot be."""

import hashlib
from collections.abc import Callable
from pathlib import Path

import pikepdf
import pytest

from penfold.document.annotations import Kind, new_annotation
from penfold.document.commands.annotations import AddAnnotations
from penfold.document.document import OpenDocument
from penfold.document.saving import save
from penfold.errors import DamagedPdfError
from tests.sample_pdfs import make_pdf
from tests.sample_signatures import (
    MESSAGE_DIGEST,
    SampleCertificate,
    attribute,
    name,
    octets,
    sign_pdf,
    signature_over,
    simple_signature,
    utf8,
)


def annotate(path: Path) -> Path:
    """Add a note to a signed PDF, behind what was signed."""
    document = OpenDocument.open(path)
    note = new_annotation(Kind.COMMENT, 0, (50, 60, 70, 80), (1.0, 0.9, 0.2), "Alex", text="A note")
    document.execute(AddAnnotations(document, [note]))
    save(document.save_plan())
    document.close()
    return path


def by_another(covered: bytes) -> bytes:
    """A signature by someone else, with the hash of what it covers."""
    stated = attribute(MESSAGE_DIGEST, octets(hashlib.sha256(covered).digest()))
    return simple_signature(SampleCertificate(subject=name(utf8("Iker Etxeberria"))), signed_attributes=[stated])


def signed_files(path: Path) -> list[bytes | None]:
    """The file each signature of a PDF was made in, as it is saved; None if it cannot be got back."""
    document = OpenDocument.open(path)
    found: list[bytes | None] = []
    for signature in document.signatures:
        if not document.has_signed_file(signature):
            with pytest.raises(DamagedPdfError):
                document.open_signed_file(signature)
            found.append(None)
            continue
        signed = document.open_signed_file(signature)
        copy = path.with_name("signed-version.pdf")
        save(signed.save_plan(copy))
        signed.close()
        found.append(copy.read_bytes())
    document.close()
    return found


def test_each_signature_gives_the_file_it_was_made_in(tmp_path: Path) -> None:
    path = sign_pdf(make_pdf(tmp_path / "contract.pdf", page_count=2))
    first = path.read_bytes()
    assert signed_files(path) == [first]  # Also with nothing behind it.
    annotate(path)
    assert signed_files(path) == [first]
    second = sign_pdf(path, "Signature2", signature=by_another).read_bytes()
    annotate(path)
    assert path.read_bytes() != second
    assert signed_files(path) == [first, second]


def test_the_signed_version_is_only_to_be_read(tmp_path: Path) -> None:
    path = annotate(sign_pdf(make_pdf(tmp_path / "contract.pdf")))
    document = OpenDocument.open(path)
    [signature] = document.signatures
    signed = document.open_signed_file(signature)
    assert (signed.signed_version, document.signed_version) == (signature, None)
    assert (len(document.annotations), len(signed.annotations)) == (1, 0)
    allowed = signed.permissions
    assert (allowed.annotate, allowed.modify, allowed.assemble, allowed.fill_forms) == (False,) * 4
    assert (allowed.print, allowed.copy, signed.can_extract) == (True, True, True)
    assert (signed.path, signed.has_file, signed.is_modified) == (path, False, False)
    properties = signed.properties()
    assert properties.file is None
    assert properties.file_size is not None
    assert properties.file_size < path.stat().st_size
    signed.close()
    document.close()


def without_hash(_covered: bytes) -> bytes:
    return simple_signature()


def another_hash(_covered: bytes) -> bytes:
    return signature_over(b"something else")


@pytest.mark.parametrize(("signature", "found"), [(without_hash, True), (another_hash, False)])
def test_one_that_is_not_what_was_signed_is_not_given(
    signature: Callable[[bytes], bytes], found: bool, tmp_path: Path
) -> None:
    """If the hash cannot be compared, it is: nothing says that it is not."""
    path = sign_pdf(make_pdf(tmp_path / "contract.pdf"), signature=signature)
    assert [file is not None for file in signed_files(path)] == [found]


def test_nor_one_changed_inside_or_written_again(tmp_path: Path) -> None:
    path = sign_pdf(make_pdf(tmp_path / "contract.pdf"))
    data = bytearray(path.read_bytes())
    data[len(b"%PDF-1.")] ^= 1  # Another version of the format: nothing moves.
    (tmp_path / "changed.pdf").write_bytes(data)
    assert signed_files(tmp_path / "changed.pdf") == [None]
    with pikepdf.open(path) as pdf:
        pdf.save(tmp_path / "again.pdf")
    assert signed_files(tmp_path / "again.pdf") == [None]


@pytest.mark.parametrize(
    "ranges",
    [
        [],
        [0, 10],
        [0, 10, 20, 0],
        [5, 10, 20, 30],
        [0, 10, 5, 30],
        [0, 10, 20, -30],
        [0, 10, 20, 10**9],
        [0, 10, 20, 30, 40, 50],
        ["a", 10, 20, 30],
    ],
)
def test_nor_one_that_does_not_say_well_what_it_covers(ranges: list[object], tmp_path: Path) -> None:
    path = sign_pdf(make_pdf(tmp_path / "contract.pdf"))
    data = path.read_bytes()
    start = data.rindex(b"/ByteRange")
    start, end = data.index(b"[", start), data.index(b"]", start) + 1
    written = pikepdf.Array([pikepdf.String(each) if isinstance(each, str) else each for each in ranges]).unparse()
    path.write_bytes(data[:start] + written.ljust(end - start) + data[end:])
    assert signed_files(path) == [None]
