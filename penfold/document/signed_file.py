"""The file a signature was made in, found in the PDF that has it: "View Signed File".

What is done to a PDF after signing it goes behind what was signed (ISO 32000-1, 7.5.6 and 12.8.1), so the file as the
signature left it is still there, byte for byte, up to where the signature covers. It cannot be got back if the PDF was
written again, which breaks its signatures: the bytes the signature says it covers are then others.

Nothing here says that a signature is good. The hash it states is only compared so as not to show, as the file signed,
one that surely is not; if it cannot be compared, the file is shown.
"""

import hashlib
import re
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from penfold.document.signatures import Covered

# What a signature covers: from the start of the file to its own value, and from there to the end of the file it was
# made in (ISO 32000-1, 12.8.1). Any other way, there is no such file.
RANGES = 4
# How a PDF ends (ISO 32000-1, 7.5.5), and how many of its last bytes are looked at: some writers leave a few after it.
END = re.compile(rb"%%EOF\s*\Z")
END_SEARCH = 64
PIECE = 1 << 20


def signed_length(path: Path, covered: Covered) -> int | None:
    """How many of the first bytes of a PDF are the file a signature was made in; None if it cannot be got back."""
    if len(covered.ranges) != RANGES:
        return None
    start, first, second, rest = covered.ranges
    length = second + rest
    if start != 0 or not 0 < first < second < length:
        return None
    try:
        with path.open("rb") as file:
            found = (
                END.search(_read(file, max(length - END_SEARCH, 0), length)) is not None
                and _is_the_signature(_read(file, first, second), covered.contents)
                and _has_the_hash(file, ((0, first), (second, length)), covered)
            )
    except (OSError, EOFError):  # EOFError: the file ends before what the signature says it covers.
        return None
    return length if found else None


def _read(file: BinaryIO, start: int, end: int) -> bytes:
    file.seek(start)
    read = file.read(end - start)
    if len(read) < end - start:
        raise EOFError
    return read


def _is_the_signature(gap: bytes, contents: bytes) -> bool:
    """Whether what the bytes covered leave out is the signature itself, written in hexadecimal between "<" and ">"."""
    try:
        return gap[:1] == b"<" and gap[-1:] == b">" and bytes.fromhex(gap[1:-1].decode("ascii")) == contents
    except ValueError:
        return False


def _has_the_hash(file: BinaryIO, covered_bytes: tuple[tuple[int, int], ...], covered: Covered) -> bool:
    """Whether the bytes covered (where each piece starts and ends) have the hash the signature states, if it does."""
    if not covered.algorithm:
        return True
    hashed = hashlib.new(covered.algorithm, usedforsecurity=False)
    for start, end in covered_bytes:
        for piece in _pieces(file, start, end):
            hashed.update(piece)
    return hashed.digest() == covered.digest


def _pieces(file: BinaryIO, start: int, end: int) -> Iterator[bytes]:
    """The bytes of a file between two places, in pieces: a scanned PDF may be very large."""
    for place in range(start, end, PIECE):
        yield _read(file, place, min(place + PIECE, end))


def write_signed_file(path: Path, length: int, target: Path) -> None:
    """Write the file a signature was made in (signed_length) on its own."""
    with path.open("rb") as file, target.open("wb") as written:
        for piece in _pieces(file, 0, length):
            written.write(piece)
