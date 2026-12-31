"""Source PDFs: the files whose pages make up the open document, read with pikepdf.

A document is read from a private copy of its file, taken when it is opened. Saving over the file then leaves the
pages Penfold reads as they were: the edits, and undoing them after saving, still refer to the PDF as it was opened.
PDFs whose pages are added to the document are copied in the same way.

A PDF prepared for fast web viewing (linearized) whose linearization data is broken is not copied as it is but written
again without it: Poppler, which draws the pages, trusts that data and may then miss a page and shift the others, while
pikepdf ignores it, so the two would not read the same pages. The copy of the file as it was opened is kept too: a
signed PDF is saved as it is (writing it again breaks its signatures), and so is one that declares itself as PDF/A,
while it has no changes; and saving over any file, it has to be as it was when it was read (known_file.py).

Every page of every source has a number of its own, its source index: the pages of the opened PDF are numbered first,
from 0, then those of each PDF added, in turn. Bookmarks, annotations and the pages of the document name a page by its
source index, which never changes, whatever is added, moved or deleted.
"""

import bisect
import io
import logging
import shutil
import tempfile
import weakref
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import pikepdf

from penfold.document.access_permissions import AccessPermissions
from penfold.document.forms import signed_fields
from penfold.document.pdf_a import read_pdf_a
from penfold.errors import (
    AssemblyNotAllowedError,
    DamagedPdfError,
    DocumentOpenError,
    EmptyFileError,
    MissingFileError,
    NotPdfError,
    PasswordRequiredError,
    ReadNotAllowedError,
)

COPY_NAME = "source.pdf"
VERSION_NAME = "version.pdf"
UNTOUCHED_NAME = "untouched.pdf"
# What every PDF starts with, its header, which readers look for in its first kilobyte (a PDF may have something before
# it): pikepdf fails in the same way on a damaged PDF and on a file that is not one, and this tells them apart.
PDF_HEADER = b"%PDF-"
HEADER_SEARCH = 1024

logger = logging.getLogger(__name__)


class SourceFile:
    """A private copy of a PDF as it was opened, and the PDF read from it with pikepdf.

    The copy lives in a temporary folder that only the user can read, removed when the source is closed (or, if Penfold
    stops before, when Python exits). The copy is as encrypted as the file; the password that opens it is kept only in
    memory, never written anywhere.
    """

    def __init__(self, path: Path, password: str = "", *, moved: bool = False) -> None:
        """Copy a PDF and open the copy, with its password if it needs one.

        A PDF that Penfold wrote for the document (a new version of a source: new_version) is moved in instead.

        Raises:
            PasswordRequiredError: the PDF needs a password to be opened, and this one is missing or wrong.
            DocumentOpenError: the file cannot be read or is not a PDF, or reading it went wrong for a reason not
                foreseen (unforeseen_open_error); a subclass says why, as far as it is known (open_error).
        """
        folder = Path(tempfile.mkdtemp(prefix="penfold-"))
        self._remove_folder = weakref.finalize(self, shutil.rmtree, folder, ignore_errors=True)
        self.path = folder / COPY_NAME
        self.password = password
        try:
            if moved:
                shutil.move(path, self.path)
            else:
                shutil.copyfile(path, self.path)
            # The file byte for byte as it was read, whatever is done with the copy to open it.
            self.as_read = self.path
            self.pdf = open_source(self.path, password)
            try:
                # Whether one of its fields holds a signature (forms.signed_fields).
                self.signed = bool(signed_fields(self.pdf))
                # The PDF/A conformance it declares, if any (pdf_a.read_pdf_a).
                self.pdf_a = read_pdf_a(self.pdf)
                # One of either byte for byte as it was opened, to be saved as it is; None for any other.
                keeps_bytes = self.signed or self.pdf_a is not None
                if has_broken_linearization(self.pdf):
                    self.pdf = self._write_again(path)
                self.untouched: Path | None = self.as_read if keeps_bytes else None
            except BaseException:
                self.pdf.close()
                raise
        except DocumentOpenError:
            self._remove_folder()
            raise
        except OSError as error:
            self._remove_folder()
            raise read_error(path, error) from error
        except Exception as error:
            self._remove_folder()
            raise unforeseen_open_error(path) from error

    def close(self) -> None:
        """Release the PDF and remove the copy."""
        self.pdf.close()
        self._remove_folder()

    def _write_again(self, path: Path) -> pikepdf.Pdf:
        """Write the copy again from the PDF read, without its linearization, and open it.

        It keeps the encryption, the passwords and the permissions of the file. The first copy is kept too (as_read).

        Raises:
            DamagedPdfError: the PDF cannot be written again.
        """
        written = self.path.with_name(f"written-{COPY_NAME}")
        try:
            # The XMP metadata as it is: pikepdf would empty one that cannot be read (properties.settle_metadata).
            self.pdf.save(written, encryption=self.pdf.is_encrypted, fix_metadata_version=False)
        except pikepdf.PdfError as error:
            raise DamagedPdfError(str(path)) from error
        finally:
            self.pdf.close()
        self.as_read = self.path.replace(self.path.with_name(UNTOUCHED_NAME))
        written.replace(self.path)
        return open_source(self.path, self.password)


def new_version(write: Callable[[Path], object], password: str) -> SourceFile:
    """Open a new version of a source PDF, that write writes to the file it is given (with the password it had).

    Raises:
        DocumentOpenError: what was written cannot be read; whatever write raises, too.
    """
    folder = Path(tempfile.mkdtemp(prefix="penfold-"))
    try:
        written = folder / VERSION_NAME
        write(written)
        return SourceFile(written, password, moved=True)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def open_source(path: Path, password: str = "") -> pikepdf.Pdf:
    """Open a PDF for reading, with its password if it needs one; the file itself is never changed here.

    Raises:
        PasswordRequiredError: the PDF needs a password to be opened, and this one is missing or wrong.
        DocumentOpenError: the file cannot be read or is not a PDF; a subclass says why, as far as it is known
            (open_error).
    """
    try:
        return pikepdf.open(path, password=password)
    except pikepdf.PasswordError as error:
        raise PasswordRequiredError(str(path)) from error
    except (pikepdf.PdfError, OSError, ValueError) as error:
        raise open_error(path, error) from error


def open_error(path: Path, error: Exception) -> DocumentOpenError:
    """The error that says why a file could not be opened as a PDF, from the one pikepdf raised: as far as it is known.

    A file that can be read is told apart by how it starts: empty, not a PDF, or a damaged PDF.
    """
    if isinstance(error, OSError):
        return read_error(path, error)
    try:
        with path.open("rb") as file:
            start = file.read(HEADER_SEARCH)
    except OSError as read_failure:
        return read_error(path, read_failure)
    if not start:
        return EmptyFileError(str(path))
    if PDF_HEADER not in start:
        return NotPdfError(str(path))
    return DamagedPdfError(str(path))


def starts_as_pdf(path: Path) -> bool:
    """Whether a file starts as a PDF, whatever its name; not a folder, nor a file that cannot be read."""
    try:
        with path.open("rb") as file:
            return PDF_HEADER in file.read(HEADER_SEARCH)
    except OSError:
        return False


def read_error(path: Path, error: OSError) -> DocumentOpenError:
    """The error that says a file could not be read, and why when it is something the user can see to (missing, say)."""
    if isinstance(error, FileNotFoundError):
        return MissingFileError(str(path))
    if isinstance(error, PermissionError):
        return ReadNotAllowedError(str(path))
    return DocumentOpenError(str(path))


def unforeseen_open_error(path: Path) -> DamagedPdfError:
    """The error that says a PDF cannot be opened, made while handling another that reading it raised, not foreseen.

    That one is logged with its traceback, to be looked into: a PDF damaged in a way not tolerated yet, or a mistake of
    Penfold's. The user is told that the PDF is damaged (a PDF that cannot be opened for a reason foreseen is logged in
    one line, without the traceback).
    """
    logger.warning("Could not read %s, for a reason not foreseen", path, exc_info=True)
    return DamagedPdfError(str(path))


def has_broken_linearization(pdf: pikepdf.Pdf) -> bool:
    """Whether a PDF says it is prepared for fast web viewing (linearized) but its linearization data is wrong."""
    if not pdf.is_linearized:
        return False
    try:
        return not pdf.check_linearization(io.StringIO())
    except pikepdf.PdfError:
        return True


@dataclass(frozen=True)
class SourceSpan:
    """Where the pages of one source are numbered: its file, the source index of its first page and how many.

    A PDF with an open password carries it, to be read again by Poppler, saving and printing.
    """

    path: Path
    start: int
    page_count: int
    password: str = field(default="", repr=False)


# The sources of a document, the opened PDF first.
Spans = tuple[SourceSpan, ...]


def locate(spans: Sequence[SourceSpan], source_index: int) -> tuple[int, int]:
    """Return which source a page comes from (its position in spans) and its index in that PDF.

    Raises:
        IndexError: no source has a page with this source index.
    """
    source = bisect.bisect_right([span.start for span in spans], source_index) - 1
    if source < 0 or source_index >= spans[source].start + spans[source].page_count:
        message = f"no source has the page {source_index}"
        raise IndexError(message)
    return source, source_index - spans[source].start


class Sources:
    """The source PDFs of a document: the opened one first, then the ones added, never removed while it is open.

    Undoing an addition takes its pages out of the document, but its source stays, so redoing it finds them. A source
    may be read from another version of its PDF, with the same pages (with text recognized on them, or their images made
    smaller); the versions it had stay too, so undoing goes back to them.
    """

    def __init__(self, opened: SourceFile) -> None:
        """Start with the PDF that was opened."""
        self._files = [opened]
        # Every file a source has been read from, to close them all at the end.
        self._every_file = [opened]
        self.spans: Spans = (SourceSpan(opened.path, 0, len(opened.pdf.pages), opened.password),)

    @property
    def next_start(self) -> int:
        """The source index of the first page of the next PDF to be added: the one after the pages of the last."""
        last = self.spans[-1]
        return last.start + last.page_count

    def add(self, added: SourceFile) -> SourceSpan:
        """Take another PDF, already copied and opened, numbering its pages after those of the last source."""
        span = SourceSpan(added.path, self.next_start, len(added.pdf.pages), added.password)
        self._files.append(added)
        self._every_file.append(added)
        self.spans = (*self.spans, span)
        return span

    def replace(self, source: int, version: SourceFile) -> SourceFile:
        """Read a source, by its position, from another version of its PDF; return the version it was read from.

        Raises:
            ValueError: the version does not have the same number of pages.
        """
        span = self.spans[source]
        if len(version.pdf.pages) != span.page_count:
            message = f"a version of a source of {span.page_count} pages has {len(version.pdf.pages)}"
            raise ValueError(message)
        before = self._files[source]
        self._files[source] = version
        if all(version is not known for known in self._every_file):
            self._every_file.append(version)
        self.spans = (*self.spans[:source], replace(span, path=version.path), *self.spans[source + 1 :])
        return before

    def pdf(self, source: int) -> pikepdf.Pdf:
        """The PDF of a source, by its position."""
        return self._files[source].pdf

    def close(self) -> None:
        """Release every PDF and remove their copies."""
        for source in self._every_file:
            source.close()


def count_pages(path: Path, *, respect_permissions: bool, password: str = "") -> int:
    """Return how many pages a PDF has, to list it before merging it; a PDF may need its password.

    Raises:
        AssemblyNotAllowedError: the PDF's permissions, if respected, do not let it be merged.
        PasswordRequiredError: the PDF needs a password to be opened, and this one is missing or wrong.
        DocumentOpenError: the file cannot be read or is not a PDF, or reading it went wrong for a reason not foreseen
            (unforeseen_open_error); a subclass says why, as far as it is known (open_error).
    """
    with open_source(path, password) as pdf:
        try:
            check_assembly(pdf, path, respect_permissions=respect_permissions)
            return len(pdf.pages)
        except AssemblyNotAllowedError:
            raise
        except Exception as error:
            raise unforeseen_open_error(path) from error


def check_assembly(pdf: pikepdf.Pdf, path: Path, *, respect_permissions: bool) -> None:
    """Make sure the pages of a PDF may go into another file: merged, or added to another document.

    Only its permissions stop it, while they are respected and it was not opened with its owner password; the result has
    neither its permissions nor its passwords.

    Raises:
        AssemblyNotAllowedError: they may not.
    """
    owner = pdf.is_encrypted and pdf.owner_password_matched
    if respect_permissions and not owner and not AccessPermissions.of(pdf).assemble:
        raise AssemblyNotAllowedError(str(path))


def needs_password(path: Path) -> bool:
    """Whether a PDF asks for a password to be opened."""
    return not opens_with(path, "")


def opens_with(path: Path, password: str) -> bool:
    """Whether a password opens a PDF; a file that cannot be read at all is reported when its pages are taken."""
    try:
        open_source(path, password).close()
    except PasswordRequiredError:
        return False
    except DocumentOpenError:
        return True
    return True
