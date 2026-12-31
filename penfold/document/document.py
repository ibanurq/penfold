"""The open document: one PDF and what Penfold knows about it."""

import enum
import tempfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

import pikepdf

from penfold.document.access_permissions import AccessPermissions
from penfold.document.annotations import Annotation, AnnotationGroup, Kind, read_annotations
from penfold.document.appending import can_append
from penfold.document.attachments import (
    AddedFiles,
    Attachment,
    AttachmentError,
    embedded_stream,
    in_order,
    read_attachments,
    specification,
    with_free_names,
)
from penfold.document.bookmarks import Bookmark, for_added_pages, is_same_outline, leading_to, read_bookmarks
from penfold.document.conversations import folded_replies
from penfold.document.fonts import FontSource
from penfold.document.forms import FieldValue, FormField, is_dynamic_form, read_form_fields
from penfold.document.geometry import Rectangle, Size, turned_size
from penfold.document.history import Change, Command, History
from penfold.document.initial_view import read_initial_view, read_opening
from penfold.document.known_file import KnownFile
from penfold.document.multimedia import annotation_file, made_file
from penfold.document.page_frame import PageFrame
from penfold.document.page_images import picture_areas
from penfold.document.page_labels import read_page_labels
from penfold.document.pages import Page, PaperSize, alternated, initial_pages, write_blank_pdf, write_empty_pdf
from penfold.document.properties import (
    DocumentProperties,
    PdfInformation,
    common_size,
    read_language,
)
from penfold.document.protection import Protection, read_protection
from penfold.document.saving import SavePlan
from penfold.document.signature_limits import allowed_changes
from penfold.document.signatures import Signature, read_signatures
from penfold.document.signed_file import signed_length, write_signed_file
from penfold.document.size_reduction import ReducePlan
from penfold.document.sources import (
    SourceFile,
    Sources,
    SourceSpan,
    check_assembly,
    locate,
    read_error,
    unforeseen_open_error,
)
from penfold.errors import AssemblyNotAllowedError, DamagedPdfError, PenfoldError


@dataclass(frozen=True)
class AddedPdf:
    """A PDF ready to have its pages added to the document: its pages, with their labels, its bookmarks and its files.

    Its files are those attached to it as a whole (attachments.py).
    """

    pages: list[Page]
    bookmarks: list[Bookmark]
    attachments: tuple[Attachment, ...] = ()


@dataclass(frozen=True)
class PdfToMerge:
    """A PDF to merge, with its open password if it has one; the password is kept out of any log."""

    path: Path
    password: str = field(default="", repr=False)


class MergeOrder(enum.Enum):
    """How the pages of the PDFs merged follow each other."""

    ONE_AFTER_ANOTHER = enum.auto()
    ALTERNATING = enum.auto()
    """One page of each of two PDFs in turn: the fronts and the backs of some sheets, scanned apart."""
    ALTERNATING_REVERSED = enum.auto()
    """The same, the second PDF from its last page to its first: the stack was turned over to scan the backs."""


class OpenDocument:
    """A PDF opened in a window.

    Its pages are a list of Page that the edits change; the PDF itself is left as it is until it is saved. Every edit is
    a command run through execute, so it can be undone, and every change is announced to the listeners.
    """

    def __init__(
        self, path: Path, source: SourceFile, *, is_new: bool = False, signed_version: Signature | None = None
    ) -> None:
        """Wrap a PDF already copied and opened; use OpenDocument.open to open a file, or merge to merge several.

        A new document (merged) is not saved yet: path is where it is proposed to save it. The file a signature of a PDF
        was made in (open_signed_file) is a signed version of it: path is that of the PDF.
        """
        self.path = path
        self.is_new = is_new
        self.signed_version = signed_version
        # A merged document is built on an empty PDF of its own: it has no information or version worth showing.
        self._merged = is_new
        self.sources = Sources(source)
        pdf = source.pdf
        self.pages: list[Page] = initial_pages(len(pdf.pages), read_page_labels(pdf))
        # What it says of itself (title, author…), as read and as it is now: saving writes what Properties changed.
        self._read_information = PdfInformation() if is_new else PdfInformation.of(pdf)
        self.information = self._read_information
        self.access_permissions = AccessPermissions.of(pdf)
        # Opened with the owner password: the PDF's permissions do not bind its owner.
        self.opened_by_owner = pdf.is_encrypted and pdf.owner_password_matched
        self._respects_permissions = True
        # Signed: one of its fields holds a signature, so only its annotations may change (see permissions) and, if the
        # user wants, its bookmarks (can_edit_bookmarks), which are saved behind what was signed. A merged document,
        # built on a PDF of its own, never is.
        self.signed = source.signed
        self._untouched = source.untouched
        # What its file has, to save over it only while no other program changes it.
        self._file = KnownFile(source.as_read)
        # The PDF/A conformance it declares (pdf_a.py), as read and as its file does now: a copy with changes declares
        # none, and the document does not get it back, even if they are undone.
        self._read_pdf_a = source.pdf_a
        self.pdf_a = self._read_pdf_a
        # What those who signed it allow (signature_limits.py), and whether what they do not is let all the same, now or
        # at some time since it was opened: what was done then is still saved.
        self.allowed_by_signers = allowed_changes(pdf)
        self.can_invalidate_signatures = False
        self.could_invalidate_signatures = False
        # Known from the start, so that nobody changes or signs a PDF that cannot be saved then. The signed version of
        # another is only to be read.
        self.can_be_changed = signed_version is None and (
            not source.signed or (source.untouched is not None and can_append(source.untouched, source.password))
        )
        self._is_dynamic_form = is_dynamic_form(pdf)
        # Whether a signed PDF was already saved in a file chosen for it, which is then no longer the original.
        self.saved_in_copy = False
        # What its signatures say, in the order they were made, unchecked (signatures.py).
        self.signatures: list[Signature] = read_signatures(pdf)
        # Its bookmarks, as they are now and as they were read (edits replace the list).
        self.bookmarks: list[Bookmark] = read_bookmarks(pdf)
        self._read_bookmarks = self.bookmarks
        self.annotations: list[Annotation] = read_annotations(pdf)
        # The annotations of the source PDFs as they were read, by page and origin, to know which were removed.
        self._read_annotations = _by_origin(self.annotations)
        self.form_fields: list[FormField] = read_form_fields(pdf)
        # The values filled in that differ from the PDF's, by field key; a field set back to its value is not here.
        self._form_values: dict[tuple[int, str], FieldValue] = {}
        self._pictures: dict[int, list[Rectangle]] = {}
        # What the PDF asks a reader to show when it is opened, as read and as chosen since: saving writes what differs.
        self._read_view = read_initial_view(pdf)
        self.initial_view = self._read_view
        # Where it asks to be opened, as Penfold can show it (for "Respect Initial View").
        self.requested_opening = read_opening(pdf)
        # Its passwords and permissions, as read (with the passwords Penfold knows) and as chosen since.
        self._read_protection = read_protection(pdf, source.password)
        self.protection = self._read_protection
        # The files attached to the document as a whole, as read and as they are now: saving writes them if they differ.
        self.attachments: list[Attachment] = read_attachments(pdf, 0)
        self._read_attachments = tuple(self.attachments)
        self._added_files = AddedFiles()
        # Whether its objects are written compressed together, which reducing its size chooses (size_reduction.py).
        self.saves_compact = False
        # What is wrong in the PDF, as far as reading all this shows it: another program may read it otherwise.
        self._is_damaged = bool(pdf.get_warnings())
        self._positions = self._index_positions()
        self._history = History(saved=not is_new)
        self._listeners: list[Callable[[Change], None]] = []

    @classmethod
    def open(cls, path: Path, password: str = "") -> Self:
        """Open a PDF file, with its password if it needs one.

        Raises:
            PasswordRequiredError: the PDF needs a password to be opened, and this one is missing or wrong.
            DocumentOpenError: the file cannot be read or is not a PDF, or reading it went wrong for a reason not
                foreseen (sources.unforeseen_open_error); a subclass says why, as far as it is known.
        """
        return cls._of_source(path, SourceFile(path, password))

    @classmethod
    def _of_source(cls, path: Path, source: SourceFile, signed_version: Signature | None = None) -> Self:
        try:
            return cls(path, source, signed_version=signed_version)
        except Exception as error:
            source.close()
            raise unforeseen_open_error(path) from error

    def has_signed_file(self, signature: Signature) -> bool:
        """Whether the file in which a signature was made can be got back from the PDF (signed_file.py)."""
        return self._untouched is not None and signed_length(self._untouched, signature.covered) is not None

    @property
    def keeps_signed_file(self) -> bool:
        """Whether the file as its last signature left it can be got back from the PDF, so that it may be saved over.

        Finding it out reads all of it, which takes a while if it is large.
        """
        return bool(self.signatures) and self.has_signed_file(self.signatures[-1])

    def open_signed_file(self, signature: Signature) -> Self:
        """Open the file in which a signature was made, as it was then, to be read and saved apart.

        Nothing in it can be changed, not even its annotations: it is to see what was signed.

        Raises:
            DocumentOpenError: it cannot be got back (has_signed_file), or opened; a subclass says why.
        """
        length = None if self._untouched is None else signed_length(self._untouched, signature.covered)
        if self._untouched is None or length is None:
            raise DamagedPdfError(str(self.path))
        with tempfile.TemporaryDirectory(prefix="penfold-") as folder:
            path = Path(folder) / "signed.pdf"
            try:
                write_signed_file(self._untouched, length, path)
            except OSError as error:
                raise read_error(self.path, error) from error
            source = SourceFile(path, self.sources.spans[0].password, moved=True)
        return self._of_source(self.path, source, signature)

    @property
    def has_file(self) -> bool:
        """Whether its path is that of its own file: not that of a new document, nor of a signed version of a PDF."""
        return not self.is_new and self.signed_version is None

    @classmethod
    def merge(  # noqa: PLR0913 (what to merge, and each choice of the user)
        cls,
        files: Sequence[PdfToMerge],
        proposed: Path,
        *,
        order: MergeOrder = MergeOrder.ONE_AFTER_ANOTHER,
        bookmark_per_file: bool,
        keep_bookmarks: bool,
        respect_permissions: bool,
    ) -> Self:
        """Merge PDFs, in order, into a new document that is not saved yet; proposed is its file.

        It is built on a PDF of its own, so it takes nothing from the first file but its pages. With bookmark_per_file,
        each file has an unfolded bookmark named after it, holding the file's own bookmarks if keep_bookmarks; without
        it, the files' own bookmarks, if kept, go one after another. Two files may have their pages alternated (order).
        With respect_permissions off, a PDF that does not allow assembling it is merged too, and the result has no
        permissions. A PDF with an open password comes with it; the result has none.

        Raises:
            ValueError: the pages of more or fewer than two files were asked to alternate.
            AssemblyNotAllowedError: a PDF's permissions, respected, do not let it be merged.
            PasswordRequiredError: a PDF needs a password to be opened, and its one is missing or wrong.
            DocumentOpenError: a file cannot be read or is not a PDF; a subclass says why, as far as it is known.
        """
        alternating = order is not MergeOrder.ONE_AFTER_ANOTHER
        if alternating and len(files) != 2:  # noqa: PLR2004 (the fronts and the backs)
            message = f"only the pages of two files alternate, not of {len(files)}"
            raise ValueError(message)
        with tempfile.TemporaryDirectory(prefix="penfold-") as folder:
            empty = Path(folder) / "empty.pdf"
            write_empty_pdf(empty)
            document = cls(proposed, SourceFile(empty), is_new=True)
        document.respect_permissions(respect_permissions)
        try:
            for file in files:
                document._append_merged(file, bookmark_per_file=bookmark_per_file, keep_bookmarks=keep_bookmarks)
        except PenfoldError:
            document.close()
            raise
        if alternating:
            _empty, fronts, _backs = document.sources.spans
            document.pages = alternated(
                document.pages[: fronts.page_count],
                document.pages[fronts.page_count :],
                backwards=order is MergeOrder.ALTERNATING_REVERSED,
            )
        document._positions = document._index_positions()
        return document

    @property
    def title(self) -> str | None:
        """The title of the document, as it is now; without one, only the file name is shown."""
        return self.information.title

    def _append_merged(self, file: PdfToMerge, *, bookmark_per_file: bool, keep_bookmarks: bool) -> None:
        """Put the pages of a PDF at the end of a document being merged, with the bookmarks chosen."""
        added = self.add_source(file.path, file.password)
        self.pages.extend(added.pages)
        [file_bookmark] = added.bookmarks
        own = file_bookmark.children if keep_bookmarks else []
        if bookmark_per_file:
            file_bookmark.children = own
            self.bookmarks.append(file_bookmark)
        else:
            self.bookmarks.extend(own)
        self.attachments = in_order([*self.attachments, *with_free_names(added.attachments, self.attachments)])

    @property
    def permissions(self) -> AccessPermissions:
        """What Penfold lets the user do with the document: every tool asks this.

        The PDF's user access permissions while they are respected; everything once they are not, or if the PDF was
        opened with its owner password. In a signed PDF only the annotations may change, whatever its permissions say,
        and not even them if it cannot be added to, or if those who signed it do not allow it and the user does not go
        on despite them; it may be printed and its text copied, if they allow it (and its pages extracted: see
        can_extract). Its bookmarks are told apart (can_edit_bookmarks).
        """
        granted = self._granted
        if self.signed:
            let = self.allowed_by_signers.annotate or self.can_invalidate_signatures
            annotate = granted.annotate and self.can_be_changed and let
            return replace(granted, fill_forms=False, annotate=annotate, assemble=False, modify=False)
        return granted

    @property
    def _granted(self) -> AccessPermissions:
        """What the PDF's user access permissions allow, as Penfold follows them (see permissions)."""
        if self.opened_by_owner or not self._respects_permissions:
            return AccessPermissions()
        return self.access_permissions

    @property
    def can_edit_bookmarks(self) -> bool:
        """Whether the bookmarks may change: its permissions allow it with assembling the document.

        No signature allows it: those of a signed PDF may change only if the user goes on despite its signatures.
        """
        if self.signed:
            return self._granted.assemble and self.can_be_changed and self.can_invalidate_signatures
        return self.permissions.assemble

    @property
    def can_extract(self) -> bool:
        """Whether the document's pages may be extracted into other files.

        Its permissions allow it with assembling it. A signed PDF may not be assembled, but its pages may be extracted:
        the new files leave out its signatures (saving.py), and it stays as it is.
        """
        return self._granted.assemble

    @property
    def can_be_signed(self) -> bool:
        """Whether a signed copy of the document can be made (penfold/signing/).

        Not if those who signed it before do not allow it, whatever Preferences let, or it cannot be done without
        breaking their signatures; nor if it is damaged or its form is drawn by the program that opens it
        (forms.is_dynamic_form), as what others see would not be what was signed; nor if its permissions do not allow
        adding a signature field, which takes both that of annotating and that of changing the rest (ISO 32000-1,
        table 22).
        """
        granted = self._granted
        can_be_signed = self.can_be_changed and self.allowed_by_signers.sign and not self._is_dynamic_form
        return can_be_signed and not self._is_damaged and granted.annotate and granted.modify

    @property
    def is_as_opened(self) -> bool:
        """Whether nothing was changed in the document since it was opened, saved or not: it is as its file was.

        Not if it no longer declares itself as PDF/A, as its file did.
        """
        return not self._merged and self.last_edit is None and self.pdf_a == self._read_pdf_a

    def respect_permissions(self, respect: bool) -> None:
        """Follow the PDF's user access permissions, or ignore them ("Respect Permissions")."""
        if respect != self._respects_permissions:
            self._respects_permissions = respect
            self._notify(Change.PERMISSIONS)

    def let_invalidate_signatures(self, let: bool) -> None:
        """Let a signed PDF change as those who signed it do not allow, or not ("Allow Changes That Invalidate…").

        What was already done stays, and is saved.
        """
        if let != self.can_invalidate_signatures:
            self.can_invalidate_signatures = let
            self.could_invalidate_signatures = True
            self._notify(Change.PERMISSIONS)

    @property
    def can_change_protection(self) -> bool:
        """Whether Penfold knows the permissions password, which changing the protection needs (or there is none)."""
        return self.protection.permissions_password is not None

    def unlock_protection(self, password: str) -> bool:
        """Learn the permissions password, so the protection can be changed; return whether this one is it.

        It counts as having opened the PDF with it: the PDF's permissions no longer bind (see permissions).
        """
        try:
            with pikepdf.open(self.sources.spans[0].path, password=password) as pdf:
                matched = pdf.owner_password_matched
        except pikepdf.PasswordError:
            return False
        if not matched:
            return False
        unknown = self._read_protection
        self._read_protection = replace(unknown, permissions_password=password)
        if self.protection == unknown:
            self.protection = self._read_protection
        self.opened_by_owner = True
        self._notify(Change.PERMISSIONS)
        return True

    @property
    def denies_anything(self) -> bool:
        """Whether the PDF's permissions deny something, as Penfold follows them; an encrypted PDF may allow everything.

        Not what a signed PDF denies: that is told apart.
        """
        return self._granted.denies_anything

    @property
    def ignores_permissions(self) -> bool:
        """Whether the PDF denies something that Penfold allows because "Respect Permissions" is off.

        Opened with its owner password, nothing is ignored: its permissions do not apply.
        """
        return not self.opened_by_owner and not self._respects_permissions and self.access_permissions.denies_anything

    @property
    def file_name(self) -> str:
        """Name of the file, without its folder."""
        return self.path.name

    @property
    def page_count(self) -> int:
        """Number of pages the document has now."""
        return len(self.pages)

    @property
    def has_page_labels(self) -> bool:
        """Whether some page has a label of its own, so the page box shows labels and positions."""
        return any(page.label is not None for page in self.pages)

    def page_label(self, page_index: int) -> str:
        """Return the name of a page: its own label, or its number if it has none."""
        label = self.pages[page_index].label
        return str(page_index + 1) if label is None else label.text

    def page_position(self, source_index: int) -> int | None:
        """Return where a page is now, by its source index (sources.py), or None if it is not in the document.

        Bookmarks and annotations name their page by its source index, which never changes.
        """
        return self._positions.get(source_index)

    def _index_positions(self) -> dict[int, int]:
        return {page.source_index: position for position, page in enumerate(self.pages)}

    def add_source(
        self, path: Path, password: str = "", *, check: Callable[[SourceSpan], object] | None = None
    ) -> AddedPdf:
        """Copy and open a PDF whose pages will be added (by the AddPages command).

        A PDF with an open password needs it. Its pages come with a new bookmark, unfolded and named after the file,
        that leads to the first of them and holds the PDF's own bookmarks, and with the files attached to it as a whole.
        Its annotations are listed from now on, while their pages are in the document. Before it is taken, check is
        given where its pages would be (the window measures them with Poppler, to know they can be drawn): if it raises,
        it is not taken.

        Raises:
            AssemblyNotAllowedError: the PDF's permissions, respected, do not let its pages be added.
            PasswordRequiredError: the PDF needs a password to be opened.
            DocumentOpenError: the file cannot be read or is not a PDF, reading it went wrong for a reason not foreseen
                or check raised (a damaged PDF, sources.unforeseen_open_error); the document is left as it was.
        """
        source = SourceFile(path, password)
        start = self.sources.next_start
        try:
            check_assembly(source.pdf, path, respect_permissions=self._respects_permissions)
            # Everything it brings is read before it is taken, so that nothing changes if reading goes wrong.
            pdf = source.pdf
            own_bookmarks = for_added_pages(read_bookmarks(pdf), start)
            added = AddedPdf(
                _pages_of(pdf, start),
                [Bookmark(path.stem, page=start, is_open=True, children=own_bookmarks)],
                tuple(read_attachments(pdf, len(self.sources.spans))),
            )
            annotations, fields = read_annotations(pdf, start), read_form_fields(pdf, start)
            if check is not None:
                check(SourceSpan(source.path, start, len(pdf.pages), source.password))
        except AssemblyNotAllowedError:
            source.close()
            raise
        except Exception as error:
            source.close()
            raise unforeseen_open_error(path) from error
        self._take_source(source, annotations, fields)
        return added

    def add_blank_page(self, size: PaperSize) -> AddedPdf:
        """Make a blank page of a size, ready to be added (by the AddPages command) like the pages of a PDF."""
        with tempfile.TemporaryDirectory(prefix="penfold-") as folder:
            path = Path(folder) / "blank.pdf"
            write_blank_pdf(path, size)
            source = SourceFile(path)
        start = self.sources.next_start
        self._take_source(source, [], [])  # A blank page has neither annotations nor form fields.
        return AddedPdf(_pages_of(source.pdf, start), [])

    def _take_source(self, source: SourceFile, annotations: list[Annotation], fields: list[FormField]) -> None:
        """Take a PDF, already copied and read, as a new source; its annotations and fields are listed from now on."""
        self.sources.add(source)
        self.annotations = [*self.annotations, *annotations]
        self._read_annotations |= _by_origin(annotations)
        self.form_fields = [*self.form_fields, *fields]

    @property
    def page_attachments(self) -> list[Annotation]:
        """The files attached to the pages the document has, shown as icons: by page, then top to bottom, left to right.

        Each is a file attachment annotation with its file (annotations.py).
        """
        found = [
            (position, annotation)
            for annotation in self.annotations
            if annotation.kind is Kind.FILE_ATTACHMENT
            and annotation.file is not None
            and (position := self.page_position(annotation.page)) is not None
        ]
        found.sort(key=lambda item: (item[0], item[1].rectangle[1], item[1].rectangle[0]))
        return [annotation for _position, annotation in found]

    def take_file(self, path: Path) -> Attachment:
        """Copy a file, to attach it to the document (by the AddAttachments command); see attachments.AddedFiles.

        Raises:
            AttachmentError: the file cannot be read.
        """
        return self._added_files.take(path)

    def write_attachment(self, attachment: Attachment, target: Path) -> None:
        """Write the file of an attachment to a file of the computer, to open it or download it.

        Raises:
            AttachmentError: the file is not inside the PDF, cannot be read from it, or cannot be written.
        """
        try:
            target.write_bytes(self.attachment_data(attachment))
        except OSError as error:
            raise AttachmentError(str(target)) from error

    def attachment_data(self, attachment: Attachment) -> bytes:
        """The content of the file of an attachment; of one Penfold makes, what it makes (multimedia.py).

        Raises:
            AttachmentError: the file is not inside the PDF, or cannot be read from it (or made).
        """
        if attachment.file is not None:
            try:
                return attachment.file.read_bytes()
            except OSError as error:
                raise AttachmentError(attachment.name) from error
        if attachment.made is not None:
            item = self._annotation_of(attachment)
            made = None if item is None else made_file(item)
            if made is None:
                message = f"The file of the annotation {attachment.key} cannot be made"
                raise AttachmentError(message)
            return made
        found = self._specification_of(attachment)
        stream = None if found is None else embedded_stream(found)
        if stream is None:
            message = f"{attachment.name} is not inside the PDF"
            raise AttachmentError(message)
        if attachment.locked:
            message = f"{attachment.name} is encrypted apart from the PDF"
            raise AttachmentError(message)
        try:
            return stream.read_bytes()
        except pikepdf.PdfError as error:
            raise AttachmentError(attachment.name) from error

    def _specification_of(self, attachment: Attachment) -> pikepdf.Object | None:
        """The file specification an attachment was read from: in a name tree, or in an annotation (multimedia too)."""
        if attachment.source is not None and attachment.tree_key is not None:
            return specification(self.sources.pdf(attachment.source), attachment.tree_key)
        item = self._annotation_of(attachment)
        return None if item is None else annotation_file(item)

    def _annotation_of(self, attachment: Attachment) -> pikepdf.Dictionary | None:
        """The annotation of its PDF an attachment was read from, if any."""
        if attachment.annotation is None:
            return None
        page, origin = attachment.annotation
        found, index = locate(self.sources.spans, page)
        annots = self.sources.pdf(found).pages[index].obj.get("/Annots")
        item = annots[origin] if isinstance(annots, pikepdf.Array) and origin < len(annots) else None
        return item if isinstance(item, pikepdf.Dictionary) else None

    @property
    def _attachments_to_write(self) -> tuple[Attachment, ...] | None:
        """The attachments, if they are not those of the PDF; None keeps the PDF's as they are."""
        attachments = tuple(self.attachments)
        return None if attachments == self._read_attachments else attachments

    def properties(self) -> DocumentProperties:
        """What the Properties dialogue shows: the PDF as it was opened, its information and pages as they are now."""
        opened, opened_file = self.sources.pdf(0), self._untouched or self.path
        return DocumentProperties(
            information=self.information,
            file=self.path if self.has_file else None,
            file_size=None if self.is_new else _file_size(self.path if self.has_file else opened_file),
            page_count=self.page_count,
            page_size=common_size([self._shown_size(page) for page in self.pages]),
            pdf_version=None if self._merged else opened.pdf_version,
            pdf_a=self.pdf_a,
            language=self.language,
            has_password=bool(self.sources.spans[0].password),
            denied=self.access_permissions.denied,
        )

    @property
    def language(self) -> str | None:
        """The language the PDF says its text is in, as a language tag ("es-ES"); None if it does not say."""
        return None if self._merged else read_language(self.sources.pdf(0))

    def font_sources(self) -> list[FontSource]:
        """Where to read the fonts of the document's pages as they are now (fonts.read_fonts, in any thread)."""
        pages: dict[int, list[int]] = {}
        for page in self.pages:
            source, index = locate(self.sources.spans, page.source_index)
            pages.setdefault(source, []).append(index)
        spans = self.sources.spans
        return [
            FontSource(spans[source].path, tuple(indices), spans[source].password)
            for source, indices in sorted(pages.items())
        ]

    def pictures(self, source: int) -> list[Rectangle]:
        """Where the pictures of a page are (see page_images), by its source index, read once."""
        if source not in self._pictures:
            found, index = locate(self.sources.spans, source)
            self._pictures[source] = picture_areas(self.sources.pdf(found).pages[index])
        return self._pictures[source]

    def read_from(self, source: int, version: SourceFile) -> SourceFile:
        """Read the pages of a source, by its position, from another version of its PDF; return the version before.

        Only for commands (commands/text.py, commands/size.py), which make it an edit that can be undone. The version
        has the same pages and annotations, with text recognized on some of them (text_layers.py) or smaller images
        (size_reduction.py); a page read with a turn of Penfold's has it as its own.
        """
        before = self.sources.replace(source, version)
        span = self.sources.spans[source]
        for source_index in range(span.start, span.start + span.page_count):
            self._pictures.pop(source_index, None)
        return before

    def own_rotation(self, source: int) -> int:
        """The turn a page's own PDF gives it (/Rotate), by its source index, in degrees clockwise."""
        found, index = locate(self.sources.spans, source)
        return PageFrame.of(self.sources.pdf(found).pages[index]).rotation

    def _shown_size(self, page: Page) -> tuple[float, float]:
        """The width and height of a page as it is shown, with its own turn and Penfold's, in points."""
        source, index = locate(self.sources.spans, page.source_index)
        frame = PageFrame.of(self.sources.pdf(source).pages[index])
        return turned_size(frame.size, frame.rotation + page.rotation)

    def size_before(self, position: int) -> Size:
        """The size of the page before a position, as it is shown; at the start, of the first page."""
        return self._shown_size(self.pages[max(position - 1, 0)])

    def find_page(self, text: str) -> int | None:
        """Find the page that someone typed in the page box: a label first, then a page number.

        Returns the page index, or None if no page matches.
        """
        text = text.strip()
        if not text:
            return None
        labels = [None if page.label is None else page.label.text for page in self.pages]
        if text in labels:
            return labels.index(text)
        lowered = text.casefold()
        for page_index, label in enumerate(labels):
            if label is not None and label.casefold() == lowered:
                return page_index
        if text.isdecimal() and 1 <= int(text) <= self.page_count:
            return int(text) - 1
        return None

    @property
    def can_undo(self) -> bool:
        """Whether there is an edit to undo."""
        return self._history.can_undo

    @property
    def can_redo(self) -> bool:
        """Whether there is an undone edit to redo."""
        return self._history.can_redo

    @property
    def is_modified(self) -> bool:
        """Whether the document has changes that are not saved."""
        return self._history.is_modified

    @property
    def last_edit(self) -> Command | None:
        """The edit that undo would undo now, if any."""
        return self._history.checkpoint()

    def add_listener(self, listener: Callable[[Change], None]) -> None:
        """Call a function after every edit, undo and redo, with the parts of the document that changed."""
        self._listeners.append(listener)

    def execute(self, command: Command) -> None:
        """Make an edit that can be undone."""
        self._history.execute(command)
        self._notify(command.changes)

    def undo(self) -> None:
        """Undo the last edit; there must be one (can_undo)."""
        self._notify(self._history.undo().changes)

    def redo(self) -> None:
        """Redo the last undone edit; there must be one (can_redo)."""
        self._notify(self._history.redo().changes)

    def amend(self, command: Command, change: Callable[[], None]) -> bool:
        """Change the last edit in place instead of making a new one (typing in a field); see History.amend."""
        if not self._history.amend(command, change):
            return False
        self._notify(command.changes)
        return True

    def field_value(self, field: FormField) -> FieldValue:
        """The value a field has now: the one filled in, or else the PDF's."""
        return self._form_values.get(field.key, field.value)

    def set_field_value(self, field: FormField, value: FieldValue) -> None:
        """Give a field a value; only for commands, which make it an edit that can be undone."""
        if value == field.value:
            self._form_values.pop(field.key, None)
        else:
            self._form_values[field.key] = value

    @property
    def filled_fields(self) -> dict[tuple[int, str], FieldValue]:
        """The values filled in that differ from the PDF's, by field key."""
        return dict(self._form_values)

    def save_plan(self, target: Path | None = None, *, flatten: bool = False) -> SavePlan:
        """Take what saving needs, to write it in another thread with saving.save; by default, over the file.

        With flatten, the form fields become fixed page content: the file is an exported copy, and the document keeps
        its own file and its changes (do not mark it saved).

        The file says it was modified now, the moment it is taken. Saved without changes (Save As), it has none of its
        own: XMP metadata that cannot be read is kept as it is (properties.settle_metadata).

        A PDF with permissions is saved too, keeping them: its tools only make the changes it allows. A signed PDF is
        saved as it was opened, byte for byte, with what changed in its annotations and its bookmarks behind it: writing
        it again breaks its signatures. It keeps its date: other programs may take a new one for a change in what was
        signed.

        One that declares itself as PDF/A is copied byte for byte while it has no changes; with them, or flattened, the
        file no longer declares it.

        Its own file is only written over if no other program changed it since it was read or last saved; any other,
        chosen by the user, whatever it has.

        Raises:
            ValueError: flattening was asked of a PDF that does not allow changing its content.
        """
        if flatten and not self.permissions.modify:
            message = "this PDF does not allow flattening its form"
            raise ValueError(message)
        plan = replace(
            SavePlan.take(
                self.sources.spans, target or self.path, self.pages, self.bookmarks, self._history.checkpoint()
            ),
            replaces=self._file if target is None and self.has_file else None,
            leaves=KnownFile(),
        )
        if self.signed:
            return replace(
                self._with_annotation_edits(plan),
                untouched=self._untouched,
                changes_bookmarks=not is_same_outline(self.bookmarks, self._read_bookmarks),
                despite_signers=self.could_invalidate_signatures,
            )
        keeps_pdf_a = self.is_as_opened and not flatten
        return replace(
            self._with_annotation_edits(plan),
            form_values=self._filled_in(),
            flatten=flatten,
            read_view=self._read_view,
            initial_view=self.initial_view,
            protection=self._protection_to_write(),
            attachments=self._attachments_to_write,
            read_information=self._read_information.editable,
            information=self.information.editable,
            modified=datetime.now(UTC).replace(microsecond=0),
            changed=self.is_modified or flatten,
            compact=self.saves_compact,
            verbatim=self._untouched if keeps_pdf_a else None,
            drops_pdf_a=self._read_pdf_a is not None and not keeps_pdf_a,
        )

    def reduce_plan(self) -> ReducePlan:
        """Take what reducing the size of the document needs, to do it in another thread (size_reduction.py).

        Raises:
            ValueError: the PDF does not allow changing its content.
        """
        if not self.permissions.modify:
            message = "this PDF does not allow reducing its size"
            raise ValueError(message)
        return ReducePlan(
            # As it is written once reduced, which is a change: not copied as it is.
            replace(
                self.save_plan(), verbatim=None, drops_pdf_a=self._read_pdf_a is not None, replaces=None, leaves=None
            ),
            tuple(
                annotation
                for annotation in self.annotations
                if annotation.drawing and self.page_position(annotation.page) is not None
            ),
            None if self.is_new or self.is_modified else _file_size(self.path),
        )

    def print_plan(self, target: Path, left_out: frozenset[AnnotationGroup]) -> SavePlan:
        """Take what writing the PDF to print needs, to write it with saving.save.

        It has every page, with the form values and the signatures drawn on them, but no bookmarks and none of the
        groups of annotations left out.

        Raises:
            ValueError: the PDF does not allow printing.
        """
        if not self.permissions.print:
            message = "this PDF does not allow printing"
            raise ValueError(message)
        plan = SavePlan.take(self.sources.spans, target, self.pages, [], None)
        return replace(
            self._with_annotation_edits(plan), form_values=self._filled_in(), left_out=left_out, keeps_signatures=True
        )

    def page_plan(self, source: int, target: Path) -> SavePlan:
        """Take what writing a page alone needs (by its source index), to draw it as it is seen, with saving.save.

        It has its turn, its annotations, the values of its form fields and its signatures.

        Raises:
            ValueError: the PDF does not allow copying what it has.
        """
        if not self.permissions.copy:
            message = "this PDF does not allow copying what it has"
            raise ValueError(message)
        pages = [page for page in self.pages if page.source_index == source]
        plan = SavePlan.take(self.sources.spans, target, pages, [], None)
        return replace(
            self._with_annotation_edits(plan), form_values=self._filled_in(), attachments=(), keeps_signatures=True
        )

    def extract_plan(self, positions: list[int], target: Path) -> SavePlan:
        """Take what writing some pages to another file needs, to write it with saving.save.

        The file gets those pages as they are now, in that order, with the bookmarks that lead to them, the information,
        the protection of the document and its initial view (opening at its first page if the page to open at is not
        among them), and says it was modified now; it has changes of its own (only some of the pages). It gets none of
        the files attached to the document as a whole (only part of it is extracted), nor its signatures (saving.py),
        nor does it declare itself as PDF/A.

        Raises:
            ValueError: the PDF does not allow assembling it, so neither extracting its pages.
        """
        if not self.can_extract:
            message = "this PDF does not allow extracting its pages"
            raise ValueError(message)
        pages = [self.pages[position] for position in positions]
        bookmarks = leading_to(self.bookmarks, {page.source_index for page in pages})
        plan = SavePlan.take(self.sources.spans, target, pages, bookmarks, None)
        return replace(
            self._with_annotation_edits(plan),
            form_values=self._filled_in(),
            read_view=self._read_view,
            initial_view=self.initial_view,
            protection=self._protection_to_write(),
            attachments=(),
            read_information=self._read_information.editable,
            information=self.information.editable,
            modified=datetime.now(UTC).replace(microsecond=0),
            changed=True,
            compact=self.saves_compact,
            drops_pdf_a=self._read_pdf_a is not None,
        )

    def _protection_to_write(self) -> Protection | None:
        """The protection chosen, if it is not the PDF's; None keeps the PDF's as it is."""
        return None if self.protection == self._read_protection else self.protection

    def _with_annotation_edits(self, plan: SavePlan) -> SavePlan:
        """Add to a plan what saving changes in the annotations of the pages.

        Saving writes the managed annotations (made or changed in Penfold), takes out of their pages those of the PDFs
        that were deleted or changed, and changes in their pages those only moved, locked or unlocked; the rest are in
        their pages already.
        """
        managed = tuple(annotation for annotation in self.annotations if annotation.managed)
        as_is = tuple(annotation for annotation in self.annotations if annotation.changed_as_is)
        kept = {(annotation.page, annotation.origin) for annotation in as_is}
        removed = frozenset(
            (annotation.page, annotation.origin or 0)
            for annotation in self.replaced_annotations
            if (annotation.page, annotation.origin) not in kept
        )
        return replace(plan, annotations=managed, removed=removed, as_is=as_is)

    @property
    def replaced_annotations(self) -> list[Annotation]:
        """The annotations of the source PDFs, as they were read, that were deleted, changed, moved or (un)locked since.

        Poppler leaves them out when it draws the pages; saving takes those deleted or changed out of their pages, and
        changes in their pages those only moved, locked or unlocked.
        """
        unchanged = _by_origin(
            annotation for annotation in self.annotations if not annotation.managed and not annotation.changed_as_is
        )
        return [annotation for key, annotation in self._read_annotations.items() if key not in unchanged]

    def kept_in_file(self, annotation: Annotation) -> Annotation | None:
        """The annotation of a signed PDF that one is, or comes from, as it was read; None if it was made since then.

        Its file keeps it, whatever is done with it: all that was signed stays in it. In any other PDF nothing is kept.
        """
        if not self.signed or annotation.origin is None:
            return None
        return self._read_annotations.get((annotation.page, annotation.origin))

    @property
    def shown_annotations(self) -> list[Annotation]:
        """The annotations shown on the pages: all but the replies folded into the icon of their conversation."""
        folded = {id(annotation) for annotation in folded_replies(self.annotations)}
        return [annotation for annotation in self.annotations if id(annotation) not in folded]

    @property
    def left_out_by_poppler(self) -> list[Annotation]:
        """The annotations of the source PDFs Poppler does not draw: those replaced, and the replies folded."""
        folded = [annotation for annotation in folded_replies(self.annotations) if not annotation.managed]
        return [*self.replaced_annotations, *folded]

    def _filled_in(self) -> tuple[tuple[FormField, FieldValue], ...]:
        """The fields whose values differ from the PDF's, with those values, to write them."""
        return tuple(
            (field, self._form_values[field.key]) for field in self.form_fields if field.key in self._form_values
        )

    def mark_saved(self, plan: SavePlan) -> None:
        """Record that a plan was saved: the document now belongs to its file, and has nothing to save up to it.

        Its information says when it was modified, as its file does now, and it is PDF/A only if its file declares it.
        """
        self.path = plan.target
        if plan.modified is not None and plan.verbatim is None:
            self.information = replace(self.information, modified=plan.modified)
        self.is_new = False
        if plan.leaves is not None:
            self._file = plan.leaves
        self.saved_in_copy = self.saved_in_copy or (self.signed and plan.replaces is None)
        if plan.drops_pdf_a:
            self.pdf_a = None
        self._history.mark_saved(plan.checkpoint)
        self._notify(Change.FILE)

    def _notify(self, changes: Change) -> None:
        if Change.PAGES in changes:
            self._positions = self._index_positions()
        for listener in self._listeners:
            listener(changes)

    def close(self) -> None:
        """Release the source PDFs and their private copies, and those of the files attached in Penfold."""
        self.sources.close()
        self._added_files.close()


def _by_origin(annotations: Iterable[Annotation]) -> dict[tuple[int, int], Annotation]:
    """The annotations read from a PDF, by their page and origin (annotations.py)."""
    return {
        (annotation.page, annotation.origin): annotation for annotation in annotations if annotation.origin is not None
    }


def _pages_of(pdf: pikepdf.Pdf, start: int) -> list[Page]:
    """The pages of a source whose first source index is start, with their labels if it has any."""
    labels = read_page_labels(pdf)
    return [Page(start + index, label=None if labels is None else labels[index]) for index in range(len(pdf.pages))]


def _file_size(path: Path) -> int | None:
    """The size of a file in bytes as it is now on disk; None if it cannot be read (moved or deleted)."""
    try:
        return path.stat().st_size
    except OSError:
        return None
