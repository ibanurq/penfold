"""Changing a PDF by only adding to its file: what it had stays byte for byte, and its changes go behind it.

The standard calls it an incremental update (ISO 32000-1, 7.5.6): the objects that changed and the new ones are written
after the end of the file, with a section of the cross-reference table that says where they are and names the section
before it. It is how a signed PDF is saved: a signature covers exact bytes of the file, and they are all still there.

Not every PDF can be changed safely in this way. One that pikepdf has to repair, or that does not end as it should, is
told apart (can_append) and left as it is. One that mixes the two kinds of cross-reference sections (a hybrid, 7.5.8.4)
gets a section that is only a table: what it says of an object stands before anything the sections before it say. What
is added to one that is encrypted is encrypted too (encryption.py), and whoever changes it gives what does it. An object
no longer used stays in the file, as anything the file had; it is not marked as free, which other readers take for a
damaged file.
"""

import copy
import hashlib
import logging
import mmap
import re
import shutil
import zlib
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pikepdf

from penfold.document.encryption import AesCbc, Encryption, encryption_methods
from penfold.errors import AppendError

# An object of a PDF, by its number and its generation.
ObjectId = tuple[int, int]

HEADER = b"%PDF-"
# How a PDF ends: where its last cross-reference section is, and the end mark, with nothing but white space after it.
END = re.compile(rb"startxref\s+(\d+)\s+%%EOF\s*\Z")
# Where the end is looked for, in bytes from the last.
END_SEARCH = 2048
TABLE = b"xref"
# How an object starts, as the stream that is a cross-reference section does.
OBJECT_START = re.compile(rb"\d+\s+\d+\s+obj\b")
PREVIOUS_SECTION = re.compile(rb"/Prev\s+(\d+)")
HYBRID_MARK = b"/XRefStm"
# A reference to an object. Not from the middle of a number: a signature is followed by thousands of zeros, and trying
# from each of them would take seconds.
REFERENCE = re.compile(rb"(?<!\d)(\d++)[\s\x00]++\d++[\s\x00]++R\b")
# The entries of the end of a PDF (its trailer) that speak of one section, not of the whole file.
SECTION_ENTRIES = (
    "/Prev",
    "/XRefStm",
    "/Size",
    "/Type",
    "/W",
    "/Index",
    "/Length",
    "/Filter",
    "/DecodeParms",
)
# The cross-reference streams written here say where an object is with four bytes.
LARGEST_FILE = 2**32 - 1
# How far from its objects the numbers a file names are left without one, so that no new object takes them.
MOST_NUMBERS_SKIPPED = 100_000
COPY_SIZE = 1024 * 1024

logger = logging.getLogger(__name__)


def can_append(path: Path, password: str = "") -> bool:
    """Whether a PDF, opened with a password, can be changed by only adding to its file; all of it is read to know.

    Whatever goes wrong, it cannot: it may still be read.
    """
    try:
        with open_as_it_is(path, password) as pdf:
            _check_source(path, pdf)
    except (AppendError, pikepdf.PdfError, pikepdf.PasswordError, OSError) as error:
        logger.info("Not to be changed: %s", error)
        return False
    except Exception:
        logger.warning("Could not tell whether %s can be changed, for a reason not foreseen", path, exc_info=True)
        return False
    return True


def open_as_it_is(path: Path, password: str = "") -> pikepdf.Pdf:
    """Open a PDF without copying to its pages what they inherit from the page tree, as pikepdf does.

    What it copies are new objects, that no file has, and the pages would refer to them once written.
    """
    return pikepdf.open(path, password=password, inherit_page_attributes=False)


def append_changes(
    source: Path, target: Path, change: Callable[[pikepdf.Pdf], object], password: str = "", aes: AesCbc | None = None
) -> frozenset[ObjectId]:
    """Write to target the file of source, byte for byte, and behind it what change changes in its PDF.

    A change that changes nothing leaves target as an exact copy. Return the objects source had that are written again.

    Args:
        source: the PDF to change.
        target: the file to write.
        change: what changes it, once opened.
        password: what opens it, if it needs it.
        aes: what encrypts with AES, for a PDF that is encrypted: without it, one cannot be changed.

    Raises:
        AppendError: the PDF cannot be changed safely in this way.
        OSError: a file cannot be read or written.
        pikepdf.PdfError: the PDF cannot be read; whatever change raises, too.
    """
    with open_as_it_is(source, password) as pdf:
        if pdf.is_encrypted and aes is None:
            message = f"{source} is encrypted"
            raise AppendError(message)
        last = _check_source(source, pdf)
        named = _named_numbers(source, pdf)
        # The number pikepdf gives to the next object made.
        free = pdf.make_indirect(pikepdf.Dictionary()).objgen[0]
    with open_as_it_is(source, password) as pdf:
        encryption = None if aes is None or not pdf.is_encrypted else Encryption(pdf, aes)
        for _number in range(free, _last_taken(int(pdf.trailer.Size), named) + 1):
            pdf.make_indirect(pikepdf.Dictionary())
        before = {item.objgen: _digest(item) for item in _objects(pdf)}
        change(pdf)
        changed = {}
        added = {}
        for item in _objects(pdf):
            if item.objgen not in before:
                added[item.objgen] = item
            elif _digest(item) != before[item.objgen]:
                changed[item.objgen] = item
        written = _with_what_they_use(changed, added, encryption)
        if any(number in named for number, _generation in written.keys() - changed.keys()):
            message = f"{source} names objects with the numbers of the new ones"
            raise AppendError(message)
        size = source.stat().st_size
        update = _update(pdf, last, size, written) if written else b""
        if size + len(update) > LARGEST_FILE:
            message = f"{source} would be too large"
            raise AppendError(message)
    shutil.copyfile(source, target)
    with target.open("ab") as file:
        file.write(update)
    return frozenset(changed)


def check_appended(source: Path, written: Path, password: str = "") -> None:
    """Make sure that a file written with append_changes has all of source as it was, and that the whole of it is read.

    pikepdf repairs what it can of a wrong file and only warns, once it reads the object: so all of them are read. The
    end of the file says the same of the whole of it as before (_check_end).

    Raises:
        AppendError: it does not.
        OSError: a file cannot be read.
        pikepdf.PdfError: what was written cannot be read as a PDF.
    """
    if not _starts_as(written, source):
        message = f"{written} does not start as {source}"
        raise AppendError(message)
    with open_as_it_is(written, password) as pdf, open_as_it_is(source, password) as original:
        _check_end(written, _check_source(written, pdf), pdf, source, original)
        if len(pdf.pages) != len(original.pages):
            message = f"{written} has {len(pdf.pages)} pages instead of {len(original.pages)}"
            raise AppendError(message)


def _check_end(written: Path, last: "_Section", pdf: pikepdf.Pdf, source: Path, original: pikepdf.Pdf) -> None:
    """Make sure that the last section of a file written from source is its own, and says what the one of source did.

    That is where the document starts (/Root), its information, how it is encrypted and which file it is (the first part
    of /ID): pikepdf reads a file whose last section leaves one out without a word. It is never a hybrid.

    Raises:
        AppendError: it does not.
    """
    size = source.stat().st_size
    if written.stat().st_size == size:
        return
    if last.offset < size:
        message = f"{written} has something behind {source} but no section of its own"
        raise AppendError(message)
    if HYBRID_MARK in last.entries:
        message = f"the last section of {written} names another one"
        raise AppendError(message)
    if _of_the_file(pdf) != _of_the_file(original):
        message = f"the end of {written} does not say what that of {source} did"
        raise AppendError(message)


def _of_the_file(pdf: pikepdf.Pdf) -> dict[str, bytes]:
    """What the end of a PDF says of the whole file, as it is written; of its identifier, only the first part."""
    entries = {key: value for key, value in pdf.trailer.items() if key not in SECTION_ENTRIES}
    identifier = entries.pop("/ID", None)
    if isinstance(identifier, pikepdf.Array) and len(identifier):
        entries["/ID"] = identifier[0]
    # Numbers and the like are read as Python values.
    return {
        key: value.unparse() if isinstance(value, pikepdf.Object) else repr(value).encode()
        for key, value in entries.items()
    }


@dataclass(frozen=True)
class _Section:
    """A cross-reference section of a file: where it starts, whether it is a table (or a stream) and its entries."""

    offset: int
    is_table: bool
    entries: bytes


def _check_source(path: Path, pdf: pikepdf.Pdf) -> _Section:
    """Make sure that a PDF can be changed by adding to its file; return its last cross-reference section.

    Raises:
        AppendError: it cannot: the message, for the log, says why.
    """
    if pdf.is_encrypted:
        encryption_methods(pdf)
    if path.stat().st_size > LARGEST_FILE:
        message = f"{path} is too large"
        raise AppendError(message)
    last = _last_section(path)
    check_undamaged(path, pdf)
    return last


def check_undamaged(path: Path, pdf: pikepdf.Pdf) -> None:
    """Make sure that a PDF is read whole without pikepdf having to repair anything.

    Raises:
        AppendError: it has to: the message, for the log, says what.
    """
    # pikepdf does not say that an object is damaged until it reads it, nor that the page tree is until it is followed.
    for _item in pdf.objects:
        pass
    _ = len(pdf.pages)
    warnings = pdf.get_warnings()
    if warnings:
        message = f"{path} is damaged: {warnings[0]}"
        raise AppendError(message)


def _last_section(path: Path) -> _Section:
    """The last cross-reference section of a file, once every one before it is seen to be where the file says.

    Raises:
        AppendError: the file does not start or end as it should, or a section is not where the file says.
    """
    with path.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        end = END.search(data[-END_SEARCH:])
        if data[: len(HEADER)] != HEADER or end is None:
            message = f"{path} does not start or end as a PDF"
            raise AppendError(message)
        last = section = _section_at(data, int(end[1]), path)
        seen = set()
        while section.offset not in seen:
            seen.add(section.offset)
            previous = PREVIOUS_SECTION.search(section.entries)
            if previous is not None:
                section = _section_at(data, int(previous[1]), path)
        return last


def _section_at(data: mmap.mmap, offset: int, path: Path) -> _Section:
    """The cross-reference section that starts at a place of a file."""
    is_table = data[offset : offset + len(TABLE)] == TABLE
    if is_table or OBJECT_START.match(data, offset) is not None:
        return _Section(offset, is_table, _section_entries(data, offset, is_table=is_table))
    message = f"{path} has no cross-reference section where it says ({offset})"
    raise AppendError(message)


def _section_entries(data: mmap.mmap, offset: int, *, is_table: bool) -> bytes:
    """The entries of a cross-reference section, as they are in the file: those of its trailer, or of its stream."""
    start = data.find(b"trailer", offset) if is_table else offset
    end = data.find(b"startxref" if is_table else b"stream", start)
    return data[start:end]


def _objects(pdf: pikepdf.Pdf) -> Iterator[pikepdf.Object]:
    """The objects of a PDF that can change: not the null ones, the numbers and the booleans, read as Python values."""
    return (item for item in pdf.objects if isinstance(item, pikepdf.Object))


def _named_numbers(path: Path, pdf: pikepdf.Pdf) -> set[int]:
    """The numbers of the objects a PDF refers to, whether they exist or not, and of some more it does not.

    A reference to an object that does not exist is right, and stands for null (7.3.10): a new object must not take its
    number. pikepdf reads it as null, without telling its number, so it is looked for in the file as it is, and in the
    streams that hold objects compressed.
    """
    with path.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        named = {int(found[1]) for found in REFERENCE.finditer(data)}
    for item in _objects(pdf):
        if isinstance(item, pikepdf.Stream) and item.get("/Type") == pikepdf.Name.ObjStm:
            named.update(int(found[1]) for found in REFERENCE.finditer(item.read_bytes()))
    return named


def _last_taken(size: int, named: set[int]) -> int:
    """The last number that no new object may have, in a PDF that says it has this many (/Size) and names these.

    One of those it says it has may be free, but it was used once, and may not be used again as if it were new (7.5.4).
    """
    return max([size - 1, *(number for number in named if number < size + MOST_NUMBERS_SKIPPED)])


def _digest(item: pikepdf.Object) -> bytes:
    """What tells whether an object has changed."""
    if isinstance(item, pikepdf.Stream):
        return hashlib.sha256(item.stream_dict.unparse() + b"\n" + item.read_raw_bytes()).digest()
    return hashlib.sha256(item.unparse(resolved=True)).digest()


def _used_by(item: pikepdf.Object) -> set[int]:
    """The numbers of the objects an object refers to."""
    entries = item.stream_dict.unparse() if isinstance(item, pikepdf.Stream) else item.unparse(resolved=True)
    return {int(found[1]) for found in REFERENCE.finditer(entries)}


def _body(key: ObjectId, item: pikepdf.Object, encryption: Encryption | None, *, is_new: bool) -> bytes:
    """An object as it is written in a file; a new stream is compressed if it is not, as on saving any other PDF.

    Raises:
        AppendError: it is a stream that an encrypted PDF had: each may be encrypted in its own way.
    """
    if not isinstance(item, pikepdf.Stream):
        return (item if encryption is None else encryption.object(item, key)).unparse(resolved=True)
    entries: pikepdf.Object = copy.copy(item.stream_dict)
    data = item.read_raw_bytes()
    if is_new and "/Filter" not in entries:
        data = zlib.compress(data)
        entries.Filter = pikepdf.Name.FlateDecode
    if encryption is not None:
        if not is_new:
            message = f"the stream {key} of an encrypted PDF would change"
            raise AppendError(message)
        is_file = entries.get("/Type") == pikepdf.Name.EmbeddedFile
        entries, data = encryption.object(entries, key), encryption.stream(data, key, is_file=is_file)
    entries.Length = len(data)
    return entries.unparse() + b"\nstream\n" + data + b"\nendstream"


def _with_what_they_use(
    changed: dict[ObjectId, pikepdf.Object], added: dict[ObjectId, pikepdf.Object], encryption: Encryption | None
) -> dict[ObjectId, bytes]:
    """What to write: the objects changed, and those added that they use, directly or through others added.

    An object made and then replaced is used by none, and is left out.
    """
    unseen = {number: (number, generation) for number, generation in added}
    used: dict[ObjectId, pikepdf.Object] = {}
    waiting = list(changed.values())
    while waiting:
        for number in _used_by(waiting.pop()) & unseen.keys():
            key = unseen.pop(number)
            used[key] = added[key]
            waiting.append(added[key])
    return {
        **{key: _body(key, item, encryption, is_new=False) for key, item in changed.items()},
        **{key: _body(key, item, encryption, is_new=True) for key, item in used.items()},
    }


def _update(pdf: pikepdf.Pdf, last: _Section, start: int, objects: dict[ObjectId, bytes]) -> bytes:
    """What goes behind a file that ends at start: the objects, and a cross-reference section that tells where they are.

    The section is of the same kind as the last of the file: mixing them makes some readers reject its signatures.
    """
    update = bytearray(b"\n")
    places: dict[int, tuple[int, int]] = {}
    for (number, generation), body in sorted(objects.items()):
        places[number] = (start + len(update), generation)
        update += b"%d %d obj\n" % (number, generation) + body + b"\nendobj\n"
    entries = copy.copy(pdf.trailer)
    for key in SECTION_ENTRIES:
        if key in entries:
            del entries[key]
    entries.Prev = last.offset
    identifier = entries.get("/ID")
    if isinstance(identifier, pikepdf.Array) and len(identifier):
        # The first stays; the second tells each version of the file from the others (14.4).
        version = hashlib.md5(bytes(update), usedforsecurity=False).digest()
        entries.ID = pikepdf.Array([identifier[0], pikepdf.String(version)])
    size = max(int(pdf.trailer.Size), max(places) + 1)
    section = start + len(update)
    if last.is_table:
        entries.Size = size
        update += _table(places) + b"trailer\n" + entries.unparse() + b"\n"
    else:
        # A cross-reference stream is an object too, and has a place in itself.
        places[size] = (section, 0)
        entries.Size = size + 1
        update += b"%d 0 obj\n" % size + _section_stream(entries, places) + b"\nendobj\n"
    update += b"startxref\n%d\n%%%%EOF\n" % section
    return bytes(update)


def _table(places: dict[int, tuple[int, int]]) -> bytes:
    """A cross-reference table (7.5.4) with the place and the generation of each object, by its number."""
    written = b"xref\n"
    for run in _runs(places):
        written += b"%d %d\n" % (run.start, len(run))
        written += b"".join(b"%010d %05d n\r\n" % places[number] for number in run)
    return written


def _section_stream(entries: pikepdf.Object, places: dict[int, tuple[int, int]]) -> bytes:
    """A cross-reference stream (7.5.8) with the place and the generation of each object, by its number.

    Each row is an object in use (1), its place in four bytes and its generation in two.
    """
    rows = b"".join(
        b"\x01" + places[number][0].to_bytes(4) + places[number][1].to_bytes(2) for number in sorted(places)
    )
    entries.Type = pikepdf.Name.XRef
    entries.W = pikepdf.Array([1, 4, 2])
    entries.Index = pikepdf.Array([part for run in _runs(places) for part in (run.start, len(run))])
    entries.Length = len(rows)
    return entries.unparse() + b"\nstream\n" + rows + b"\nendstream"


def _runs(numbers: Iterable[int]) -> list[range]:
    """Numbers as runs of consecutive ones, in order."""
    runs: list[range] = []
    for number in sorted(numbers):
        if runs and runs[-1].stop == number:
            runs[-1] = range(runs[-1].start, number + 1)
        else:
            runs.append(range(number, number + 1))
    return runs


def _starts_as(path: Path, start: Path) -> bool:
    """Whether a file starts with all the bytes of another."""
    with path.open("rb") as file, start.open("rb") as expected:
        while piece := expected.read(COPY_SIZE):
            if file.read(len(piece)) != piece:
                return False
    return True
