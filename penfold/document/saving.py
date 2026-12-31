"""Saving: writing the document to a PDF file.

The PDF as it was opened is changed, not rebuilt: its pages are put in their new order and turn, the pages added from
other PDFs copied in, their labels written again, the outline written from the bookmarks, and everything else is left as
it was. The result is written to a temporary file next to the target, checked, and only then put in the target's place,
so a failure never damages the file that was there. The file of the document itself is only replaced if no other program
changed it since it was read or last saved (known_file.py).

A signed PDF, whose signatures writing it again would break, is copied byte for byte instead, and its annotations
and its bookmarks, all that may change in it, are written behind (appending.py). One that declares itself as PDF/A is
copied byte for byte too if it has no changes; with them, the file written no longer declares it (pdf_a.py). Any other
file written leaves out the signatures that come with the pages of a signed PDF (extracted, merged or added), which it
would break; only printing keeps them, as they are drawn.

Saving runs in a worker thread: the main thread takes a SavePlan, a copy of all it needs, and keeps working.
"""

import contextlib
import copy
import dataclasses
import os
import secrets
import shutil
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import pikepdf

from penfold.document.annotations import Annotation, AnnotationGroup, group_of, is_state
from penfold.document.appearance import write_annotation
from penfold.document.appending import append_changes, check_appended
from penfold.document.attachments import (
    Attachment,
    embedded_specification,
    specification,
    specified_name,
    tree_items,
)
from penfold.document.bookmarks import BOLD_FLAG, ITALIC_FLAG, Bookmark, OutlinePlace, View, outline_items
from penfold.document.encryption import AesCbc
from penfold.document.form_filling import fill_in, flatten_form
from penfold.document.forms import (
    FieldValue,
    FormField,
    field_names,
    form_of,
    own_name,
    signature_fields,
    signed_fields,
    widget_dictionaries,
)
from penfold.document.history import Command
from penfold.document.initial_view import InitialView, keep_opening_page, write_initial_view
from penfold.document.known_file import KnownFile
from penfold.document.names import free_name
from penfold.document.page_frame import PageFrame
from penfold.document.page_labels import PageLabel, write_page_labels
from penfold.document.pages import FULL_TURN, Page
from penfold.document.pdf_a import remove_pdf_a
from penfold.document.pdf_values import number, numbers, pdf_date
from penfold.document.properties import EditableInformation, settle_metadata, write_information
from penfold.document.protection import Protection
from penfold.document.signed_checks import check_allowed, check_only_annotations
from penfold.document.sources import Spans, locate
from penfold.errors import SaveError
from penfold.system import files

# Keys of an outline item that tie it into the tree; the others (destination, action…) are kept on saving.
OUTLINE_LINKS = frozenset({"/Parent", "/Prev", "/Next", "/First", "/Last", "/Count"})
NEW_FILE_MODE = 0o666  # Narrowed by the user's umask, as for any new file.
RANDOM_NAME_BYTES = 6
# The entries of an annotation that are points of its page (x, y, x, y…), moved with it (12.5).
POINT_LISTS = ("/Rect", "/QuadPoints", "/L", "/Vertices", "/CL")
# The owner of a field name given on renaming, which no PDF owns.
RENAMED = -1
# The flag of /SigFlags that asks to change the PDF only by adding to it, as its signatures need (12.7.2, table 219).
APPEND_ONLY = 1 << 1


@dataclass(frozen=True)
class SavePlan:
    """What saving needs, copied from the document at the moment the user saves.

    Attributes:
        sources: the private copies of the source PDFs, the one opened first, and where their pages are numbered.
        target: the file to write.
        pages: the pages in their order, with their turn and label.
        bookmarks: the outline, copied so that later edits do not reach it.
        checkpoint: the last edit included, so the document knows what was saved even if it changes meanwhile.
        form_values: the values filled in that differ from the PDF's, with their fields.
        flatten: draw the form fields as fixed page content and remove the form: an exported copy.
        left_out: the groups of annotations to leave out, for printing.
        annotations: the annotations made in Penfold, written on their pages if the pages are saved.
        removed: the annotations of the source PDFs taken out of their pages, deleted or changed (then written again
            with the others): the source index of their page and their origin (annotations.py).
        as_is: the annotations of the source PDFs only moved, locked or unlocked, changed in their pages keeping their
            drawing.
        read_view: the initial view as it was read from the PDF opened.
        initial_view: the initial view chosen; only what differs from read_view is written.
        protection: the passwords and permissions to write; None keeps those of the PDF opened.
        attachments: the files attached to the document as a whole, to write; None keeps those of the PDF opened.
        read_information: the title, author, subject and keywords as they were read from the PDF opened.
        information: those chosen; only what differs from read_information is written.
        modified: when the document was modified, written as such; None leaves the date the PDF has (printing).
        changed: the file written has changes of its own, not only a new date (an edited document, a flattened copy,
            pages extracted): XMP metadata that cannot be read is then made again (properties.settle_metadata).
        untouched: a signed PDF as it was opened: saving copies it byte for byte, and writes behind it only what changed
            in its annotations and, if they did, its bookmarks.
        changes_bookmarks: the bookmarks of a signed PDF changed, and not only which are unfolded.
        despite_signers: write what changed in a signed PDF even if those who signed it do not allow it.
        verbatim: a PDF as it was opened, which saving only copies byte for byte: one that declares itself as PDF/A, if
            it has no changes. Whoever needs it written (signing, reducing) takes it out of the plan.
        drops_pdf_a: the PDF opened declares itself as PDF/A, and the file written must not.
        keeps_signatures: keep the signatures that come with the pages, drawn as they are shown (printing); a file to
            keep leaves them out, as writing it breaks them.
        compact: write the objects of the PDF that are not streams compressed together (object streams, PDF 1.5), which
            takes less and loses nothing (size_reduction.py); if not, they are written as the PDF opened has them.
        replaces: what the target has to have to be replaced, when saving over the file of the document; None replaces
            whatever is there, as the user chose it.
        leaves: saving takes here what it writes, to know the file by it from then on; None if it does not matter.
    """

    sources: Spans
    target: Path
    pages: tuple[Page, ...]
    bookmarks: tuple[Bookmark, ...]
    checkpoint: Command | None
    form_values: tuple[tuple[FormField, FieldValue], ...] = ()
    flatten: bool = False
    left_out: frozenset[AnnotationGroup] = frozenset()
    annotations: tuple[Annotation, ...] = ()
    removed: frozenset[tuple[int, int]] = frozenset()
    as_is: tuple[Annotation, ...] = ()
    read_view: InitialView = dataclasses.field(default_factory=InitialView)
    initial_view: InitialView = dataclasses.field(default_factory=InitialView)
    protection: Protection | None = None
    attachments: tuple[Attachment, ...] | None = None
    read_information: EditableInformation = dataclasses.field(default_factory=EditableInformation)
    information: EditableInformation = dataclasses.field(default_factory=EditableInformation)
    modified: datetime | None = None
    changed: bool = False
    untouched: Path | None = None
    changes_bookmarks: bool = False
    despite_signers: bool = False
    verbatim: Path | None = None
    drops_pdf_a: bool = False
    keeps_signatures: bool = False
    compact: bool = False
    replaces: KnownFile | None = None
    leaves: KnownFile | None = None

    @classmethod
    def take(
        cls,
        sources: Spans,
        target: Path,
        pages: list[Page],
        bookmarks: list[Bookmark],
        checkpoint: Command | None,
    ) -> "SavePlan":
        """Copy what will be saved, so that the document can keep changing while it is written.

        The form values are added with dataclasses.replace; they are frozen already.
        """
        return cls(sources, target, tuple(pages), tuple(copy.deepcopy(bookmarks)), checkpoint)


def save(plan: SavePlan, aes: AesCbc | None = None) -> int:
    """Write the document to its target file (in any thread); return how many form fields could not be written.

    A field that fails does not stop the save. What encrypts with AES is only needed to annotate a signed PDF with
    passwords or permissions; any other is encrypted by pikepdf.

    Raises:
        FileInUseError: another program has the target open, and the system does not let it be replaced (Windows).
        FileChangedError: another program changed the file of the document, which saving over it would erase.
        SaveError: the PDF could not be written or the result is not valid, or anything else went wrong (its cause
            says what); the target is left as it was.
    """
    try:
        if plan.verbatim is not None:
            _copy(plan.verbatim, plan)
            return 0
        if plan.untouched is not None:
            _save_signed(plan, plan.untouched, aes)
            return 0
        opened = plan.sources[0]
        with pikepdf.open(opened.path, password=opened.password) as pdf, _OtherSources(plan.sources) as others:
            failed = _fill_in_forms(pdf, others, plan.form_values)
            originals = list(pdf.pages)
            placed = _arrange_pages(pdf, originals, plan.pages, others)
            deleted = [original for index, original in enumerate(originals) if index not in placed]
            _change_annotations(pdf, plan, placed)
            _write_labels(pdf, plan.pages)
            _remove_fields_of_pages(pdf, deleted)
            _bring_in_forms(pdf, plan.pages, others)
            if not plan.keeps_signatures:
                _remove_signatures(pdf)
            if plan.flatten:
                flatten_form(pdf)
            if plan.left_out:
                _leave_out_annotations(pdf, plan.left_out)
            _write_outline(pdf, list(plan.bookmarks), placed)
            keep_opening_page(pdf)
            write_initial_view(pdf, plan.read_view, plan.initial_view, placed)
            _write_attachments(pdf, plan.attachments, others)
            # Before the information, which is then written in the metadata made again too.
            update_metadata = settle_metadata(pdf, changed=plan.changed)
            write_information(pdf, plan.read_information, plan.information, plan.modified)
            if plan.drops_pdf_a:
                remove_pdf_a(pdf)
            encryption: pikepdf.Encryption | bool
            if plan.protection is None:
                # A PDF with permissions or passwords keeps its encryption, its passwords and its permissions.
                encryption, password = pdf.is_encrypted, opened.password
            else:
                encryption, password = plan.protection.encryption(), plan.protection.opening_password or ""
            _write_safely(pdf, plan, encryption, password, update_metadata=update_metadata)
    except SaveError:
        raise
    except Exception as error:
        # Whatever else goes wrong (a PDF damaged in a way not foreseen, an error of pikepdf's that is not a PdfError),
        # whoever saves must hear of it: it says so, and saving can be tried again.
        raise SaveError(str(plan.target)) from error
    return failed


def _copy(opened: Path, plan: SavePlan) -> None:
    """Write a PDF as it was opened, byte for byte."""
    _put(plan, lambda temporary: shutil.copyfile(opened, temporary))


def _put(plan: SavePlan, write: Callable[[Path], object]) -> None:
    """Write the target of a plan and put it in place, unless another program changed what it replaces."""

    def check(written: Path) -> None:
        if plan.leaves is not None:
            plan.leaves.learn(written)
        if plan.replaces is not None:
            plan.replaces.check(plan.target)

    put_in_place(plan.target, write, check)


def _save_signed(plan: SavePlan, opened: Path, aes: AesCbc | None) -> None:
    """Write a signed PDF, as it was opened, with what changed in it behind; if nothing, only copy it.

    Only its annotations and its bookmarks may change. What is written is checked before it is put in place: all that
    was signed is there, and nothing else is different.
    """
    if not (plan.annotations or plan.removed or plan.as_is or plan.changes_bookmarks):
        _copy(opened, plan)
        return

    password = plan.sources[0].password

    def change(pdf: pikepdf.Pdf) -> None:
        if not plan.despite_signers:
            check_allowed(pdf, bookmarks=plan.changes_bookmarks)
        placed = dict(enumerate(pdf.pages))
        _change_annotations(pdf, plan, placed)
        if plan.changes_bookmarks:
            _write_outline(pdf, list(plan.bookmarks), placed)

    def write(temporary: Path) -> None:
        rewritten = append_changes(opened, temporary, change, password, aes)
        check_appended(opened, temporary, password)
        check_only_annotations(opened, temporary, rewritten, password, bookmarks=plan.changes_bookmarks)

    _put(plan, write)


def _change_annotations(pdf: pikepdf.Pdf, plan: SavePlan, placed: dict[int, pikepdf.Page]) -> None:
    """Write in the pages, by their source index, what changed in their annotations.

    It runs right after the pages are placed, while their /Annots are still in the order they were read in.
    """
    _change_as_is(pdf, plan.as_is, plan.pages, placed)
    read = _read_objects(placed)
    _remove_annotations(pdf, plan.removed, placed)
    written = _write_annotations(pdf, plan.annotations, plan.pages, placed, read)
    _link_replies(plan.annotations, placed, read, written)
    _remove_orphan_states(pdf, placed, read)


class _OtherSources(contextlib.ExitStack):
    """The source PDFs other than the opened one, opened when one of their pages is needed and closed at the end."""

    def __init__(self, spans: Spans) -> None:
        super().__init__()
        self.spans = spans
        self._opened: dict[int, pikepdf.Pdf] = {}

    def page(self, source_index: int) -> pikepdf.Page:
        """The page of an added PDF with this source index."""
        source, index = locate(self.spans, source_index)
        return self.pdf(source).pages[index]

    def pdf(self, source: int) -> pikepdf.Pdf:
        """An added PDF, by its position among the sources."""
        if source not in self._opened:
            span = self.spans[source]
            self._opened[source] = self.enter_context(pikepdf.open(span.path, password=span.password))
        return self._opened[source]

    def pages_by_source(self, pages: tuple[Page, ...]) -> dict[int, set[int]]:
        """The pages of each added PDF that are in the document, by their index in it; sources in order."""
        chosen: dict[int, set[int]] = {}
        for page in pages:
            source, index = locate(self.spans, page.source_index)
            if source:
                chosen.setdefault(source, set()).add(index)
        return dict(sorted(chosen.items()))


def _fill_in_forms(pdf: pikepdf.Pdf, others: "_OtherSources", values: tuple[tuple[FormField, FieldValue], ...]) -> int:
    """Write the values into the forms of their source PDFs, before their pages are arranged and copied."""
    by_source: dict[int, list[tuple[FormField, FieldValue]]] = {}
    for field, value in values:
        source, _index = locate(others.spans, field.source_start)
        by_source.setdefault(source, []).append((field, value))
    return sum(fill_in(pdf if source == 0 else others.pdf(source), chosen) for source, chosen in by_source.items())


def _arrange_pages(
    pdf: pikepdf.Pdf, originals: list[pikepdf.Page], pages: tuple[Page, ...], others: _OtherSources
) -> dict[int, pikepdf.Page]:
    """Put the pages in their new order and turn, copying in those of other PDFs; return them by source index."""
    for index in reversed(range(len(originals))):
        del pdf.pages[index]
    placed = {}
    for page in pages:
        opened = page.source_index < len(originals)
        # pikepdf copies a page of another PDF, with all it uses, when it is appended.
        pdf.pages.append(originals[page.source_index] if opened else others.page(page.source_index))
        placed[page.source_index] = pdf.pages[-1]
        if page.rotation:
            placed[page.source_index].rotate(page.rotation, relative=True)
    return placed


def _remove_annotations(pdf: pikepdf.Pdf, removed: frozenset[tuple[int, int]], placed: dict[int, pikepdf.Page]) -> None:
    """Take the removed annotations out of their pages, with the pop-up windows of their notes.

    It runs right after the pages are placed, while their /Annots are still in the order they were read in.
    """
    origins: dict[int, set[int]] = {}
    for source_index, origin in removed:
        origins.setdefault(source_index, set()).add(origin)
    for source_index, taken in origins.items():
        page = placed.get(source_index)
        if page is None:
            continue
        items = list(_items(page.obj.get("/Annots")))
        dropped = [item for position, item in enumerate(items) if position in taken]
        kept: list[object] = [item for position, item in enumerate(items) if position not in taken]
        page.obj.Annots = pdf.make_indirect(pikepdf.Array(_without_popups_of(dropped, kept)))


def _change_as_is(
    pdf: pikepdf.Pdf, changed: tuple[Annotation, ...], pages: tuple[Page, ...], placed: dict[int, pikepdf.Page]
) -> None:
    """Change in their pages the annotations only moved, (un)locked or renamed, not their drawing (/AP), which follows.

    A file attachment renamed has the new name in its file specification.

    It runs right after the pages are placed, while their /Annots are still in the order they were read in.
    """
    turns = {page.source_index: page.rotation for page in pages}
    for annotation in changed:
        page = placed.get(annotation.page)
        items = [] if page is None else list(_items(page.obj.get("/Annots")))
        if page is None or annotation.origin is None or annotation.origin >= len(items):
            continue
        item = items[annotation.origin]
        if annotation.moved_by != (0.0, 0.0):
            frame = PageFrame.of(page)
            frame = replace(frame, rotation=(frame.rotation - turns[annotation.page]) % FULL_TURN)
            start_x, start_y = frame.pdf_point(0.0, 0.0)
            end_x, end_y = frame.pdf_point(*annotation.moved_by)
            _move_in_pdf(item, end_x - start_x, end_y - start_y)
        if annotation.flags != annotation.read_flags and isinstance(item, pikepdf.Dictionary):
            item["/F"] = annotation.flags
            item["/M"] = pdf_date(None)
        if annotation.file is not None and annotation.file.renamed and isinstance(item, pikepdf.Dictionary):
            item["/FS"] = _renamed_file(pdf, item.FS, annotation.file.name)
            item["/M"] = pdf_date(None)


def _move_in_pdf(annotation: pikepdf.Object, dx: float, dy: float) -> None:
    """Move an annotation of a PDF by so much (in the PDF's units): its rectangle, its points and its note's window.

    It is changed now (/M).
    """
    if not isinstance(annotation, pikepdf.Dictionary):
        return
    for key in POINT_LISTS:
        points = numbers(annotation.get(key))
        if points:
            annotation[key] = _moved_points(points, dx, dy)
    strokes = annotation.get("/InkList")
    if isinstance(strokes, pikepdf.Array):
        annotation["/InkList"] = pikepdf.Array(
            [_moved_points(numbers(stroke) or [], dx, dy) for stroke in _items(strokes)]
        )
    popup = annotation.get("/Popup")
    if isinstance(popup, pikepdf.Dictionary) and numbers(popup.get("/Rect")):
        popup["/Rect"] = _moved_points(numbers(popup.get("/Rect")) or [], dx, dy)
    annotation["/M"] = pdf_date(None)


def _moved_points(values: list[float], dx: float, dy: float) -> pikepdf.Array:
    """A list of points (x, y, x, y…) moved by so much."""
    return pikepdf.Array([value + (dx if index % 2 == 0 else dy) for index, value in enumerate(values)])


def _write_annotations(
    pdf: pikepdf.Pdf,
    annotations: tuple[Annotation, ...],
    pages: tuple[Page, ...],
    placed: dict[int, pikepdf.Page],
    read: dict[str, pikepdf.Object],
) -> dict[str, pikepdf.Dictionary]:
    """Write the annotations made in Penfold on their pages, in the frame of each page before Penfold turned it.

    Read are the annotations of the pages as they were read (_read_objects), whose files those written again keep.
    Return what was written, by the key of each annotation (annotations.py).
    """
    turns = {page.source_index: page.rotation for page in pages}
    written = {}
    for annotation in annotations:
        page = placed.get(annotation.page)
        if page is not None:
            frame = PageFrame.of(page)
            frame = replace(frame, rotation=(frame.rotation - turns[annotation.page]) % FULL_TURN)
            found = _page_attachment_specification(pdf, annotation, read)
            written[annotation.key] = write_annotation(pdf, annotation, page, frame, found)
    return written


def _page_attachment_specification(
    pdf: pikepdf.Pdf, annotation: Annotation, read: dict[str, pikepdf.Object]
) -> pikepdf.Object | None:
    """The file specification of a file attachment to write, with its name now; None for the other types.

    A file added in Penfold is embedded as the standard asks; else it is the one it had when it was read.
    """
    attached = annotation.file
    if attached is None:
        return None
    if attached.file is not None:
        return embedded_specification(pdf, attached.name, attached.file, attached.mime_type)
    item = read.get(annotation.key) if annotation.origin is not None else None
    found = item.get("/FS") if isinstance(item, pikepdf.Dictionary) else None
    if found is not None and attached.renamed:
        found = _renamed_file(pdf, found, attached.name)
    return found


def _renamed_file(pdf: pikepdf.Pdf, found: pikepdf.Object, name: str) -> pikepdf.Object:
    """A copy of a file specification with another name (/UF and /F); one that is only a file's name is that name.

    The one it had stays as it is: it may be that of a file attached to the whole document too, or of another page.
    """
    if not isinstance(found, pikepdf.Dictionary):
        return pikepdf.String(name)
    renamed = copy.copy(found)
    renamed.UF = pikepdf.String(name)
    renamed.F = pikepdf.String(name)
    return pdf.make_indirect(renamed)


def _read_objects(placed: dict[int, pikepdf.Page]) -> dict[str, pikepdf.Object]:
    """The annotations of the pages as they were read, by their key (annotations.py): their page and origin.

    It runs right after the pages are placed, while their /Annots are still in the order they were read in. What they
    list that is not an annotation (null, a number) is no annotation read.
    """
    return {
        f"{source_index}:{origin}": item
        for source_index, page in placed.items()
        for origin, item in enumerate(_items(page.obj.get("/Annots")))
        if isinstance(item, pikepdf.Dictionary)
    }


def _link_replies(
    annotations: tuple[Annotation, ...],
    placed: dict[int, pikepdf.Page],
    read: dict[str, pikepdf.Object],
    written: dict[str, pikepdf.Dictionary],
) -> None:
    """Keep the conversations whole: each reply written answers its message, wherever that is now.

    A reply Penfold wrote answers the message as written again, or as it was read if it was not. A reply, mark or state
    of the PDF that answers a message written again answers what took its place.
    """
    for annotation in annotations:
        reply = written.get(annotation.key)
        message = written.get(annotation.in_reply_to, read.get(annotation.in_reply_to))
        if reply is not None and annotation.in_reply_to and message is not None:
            reply.IRT = message
    taking_place = {read[key].objgen: item for key, item in written.items() if key in read and read[key].is_indirect}
    for page in placed.values():
        for item in _items(page.obj.get("/Annots")):
            answered = item.get("/IRT") if isinstance(item, pikepdf.Dictionary) else None
            if isinstance(answered, pikepdf.Dictionary) and answered.is_indirect and answered.objgen in taking_place:
                item.IRT = taking_place[answered.objgen]


def _write_attachments(pdf: pikepdf.Pdf, attachments: tuple[Attachment, ...] | None, others: _OtherSources) -> None:
    """Write the files attached to the document as a whole, by name (7.11.4); None leaves the PDF's as they are.

    Those of the PDF opened stay as they are, renamed if they were; those of other PDFs are copied in; those added in
    Penfold are embedded with what the standard asks (type, size, dates, checksum). A file the PDF opened no longer has
    is taken out of its associated files too (/AF, PDF 2.0), so that it leaves the PDF.
    """
    if attachments is None:
        return
    read = dict(tree_items(pdf))
    written: dict[str, pikepdf.Object] = {}
    for attachment in attachments:
        found = _attachment_specification(pdf, attachment, read, others)
        if found is not None:
            written[free_name(attachment.name, written)] = found
    kept = {found.objgen for found in written.values() if found.is_indirect}
    _forget_associated(pdf, {found.objgen for found in read.values() if found.is_indirect} - kept)
    names = pdf.Root.get("/Names")
    if not isinstance(names, pikepdf.Dictionary):
        names = pdf.Root.Names = pikepdf.Dictionary()
    if "/EmbeddedFiles" in names:
        del names.EmbeddedFiles
    if written:
        tree = pikepdf.NameTree.new(pdf)
        for key, found in written.items():
            tree[key] = found
        names.EmbeddedFiles = tree.obj
    elif not names.keys():
        del pdf.Root.Names


def _attachment_specification(
    pdf: pikepdf.Pdf, attachment: Attachment, read: dict[str, pikepdf.Object], others: _OtherSources
) -> pikepdf.Object | None:
    """The file specification of an attachment in the PDF being saved, with its name; None if it cannot be found."""
    if attachment.file is not None:
        return embedded_specification(pdf, attachment.name, attachment.file, attachment.mime_type)
    if attachment.source is None or attachment.tree_key is None:
        return None
    if attachment.source == 0:
        found = read.get(attachment.tree_key)
    else:
        foreign = specification(others.pdf(attachment.source), attachment.tree_key)
        found = None if foreign is None else _copy_in(pdf, foreign)
    if isinstance(found, pikepdf.Dictionary) and specified_name(found, attachment.tree_key) != attachment.name:
        found.UF = pikepdf.String(attachment.name)
        found.F = pikepdf.String(attachment.name)
    return found


def _forget_associated(pdf: pikepdf.Pdf, removed: set[tuple[int, int]]) -> None:
    """Take file specifications out of the document's associated files (/AF), if it has them."""
    associated = pdf.Root.get("/AF")
    if removed and isinstance(associated, pikepdf.Array):
        pdf.Root.AF = pikepdf.Array(
            [item for item in _items(associated) if not (item.is_indirect and item.objgen in removed)]
        )


def _write_labels(pdf: pikepdf.Pdf, pages: tuple[Page, ...]) -> None:
    """Write the labels in the new order; pages without a label of their own are named by their number."""
    if all(page.label is None for page in pages):
        if "/PageLabels" in pdf.Root:
            del pdf.Root.PageLabels
        return
    write_page_labels(pdf, [page.label or PageLabel(number=position + 1) for position, page in enumerate(pages)])


def _remove_fields_of_pages(pdf: pikepdf.Pdf, pages: list[pikepdf.Page]) -> None:
    """Take out of the form the fields whose widgets were all on deleted pages."""
    form = pdf.Root.get("/AcroForm")
    if not pages or not isinstance(form, pikepdf.Dictionary):
        return
    fields = form.get("/Fields")
    if not isinstance(fields, pikepdf.Array):
        return
    widgets = {annotation.objgen for page in pages for annotation in _objects(_items(page.obj.get("/Annots")))}
    form.Fields = pikepdf.Array(_fields_without(fields, widgets))


def _bring_in_forms(pdf: pikepdf.Pdf, pages: tuple[Page, ...], others: _OtherSources) -> None:
    """Add to the form the fields of the pages copied from other PDFs.

    A field whose name a field of another PDF already has gets a number: "name_2", "name_3"… The form takes the
    default appearance, alignment and resources (fonts) of the forms it receives, without replacing its own.
    """
    owners = dict.fromkeys(field_names(pdf.Root.get("/AcroForm")), 0)
    for source, indexes in others.pages_by_source(pages).items():
        foreign = others.pdf(source)
        form = foreign.Root.get("/AcroForm")
        fields = form.get("/Fields") if isinstance(form, pikepdf.Dictionary) else None
        if not isinstance(form, pikepdf.Dictionary) or not isinstance(fields, pikepdf.Array):
            continue
        left_out = [page for index, page in enumerate(foreign.pages) if index not in indexes]
        widgets = {annotation.objgen for page in left_out for annotation in _objects(_items(page.obj.get("/Annots")))}
        kept = _fields_without(fields, widgets)
        if not kept:
            continue
        own_form = form_of(pdf)
        for field in kept:
            copied = _copy_in(pdf, field)
            _name_uniquely(copied, source, owners)
            own_form.Fields.append(copied)
        _take_form_settings(pdf, own_form, form)


def _remove_signatures(pdf: pikepdf.Pdf) -> None:
    """Take out the fields that hold a signature, with their widgets: the PDF is written again, which breaks them.

    The new file is not signed, and says so: no reader shows a broken signature, nor draws one on its page. What only
    the signatures use goes too: the certification (/Perms /DocMDP), their validation data (/DSS) and the request to
    change the PDF only by adding to it. The fields left to sign stay, as any field.
    """
    signed = signed_fields(pdf)
    if not signed:
        return
    removed = {node.objgen for field in signed for node in (field, *widget_dictionaries(field)) if node.is_indirect}
    for page in pdf.pages:
        items = list(_items(page.obj.get("/Annots")))
        kept = _without(items, removed)
        if len(kept) != len(items):
            page.obj.Annots = pdf.make_indirect(pikepdf.Array(kept))
    form = pdf.Root.AcroForm
    fields = form.get("/Fields")
    assert isinstance(fields, pikepdf.Array)  # it has signatures
    form.Fields = pikepdf.Array(_fields_without(fields, removed))
    flags = number(form.get("/SigFlags"))
    if signature_fields(pdf) and flags is not None:
        form.SigFlags = int(flags) & ~APPEND_ONLY
    elif "/SigFlags" in form:
        del form["/SigFlags"]
    permissions = pdf.Root.get("/Perms")
    if isinstance(permissions, pikepdf.Dictionary) and "/DocMDP" in permissions:
        del permissions["/DocMDP"]
        if not permissions.keys():
            del pdf.Root["/Perms"]
    if "/DSS" in pdf.Root:
        del pdf.Root["/DSS"]


def _name_uniquely(field: pikepdf.Object, source: int, owners: dict[str, int]) -> None:
    """Rename a field whose name a field of another PDF has, adding the first free number from 2.

    A name given this way belongs to no PDF, so no field takes it afterwards: otherwise, a PDF with both "name" and
    "name_2" could end with two fields "name_2".
    """
    if not isinstance(field, pikepdf.Dictionary) or "/T" not in field:
        return
    name = own_name(field)
    if owners.get(name, source) == source:
        owners[name] = source
        return
    suffix = 2
    while f"{name}_{suffix}" in owners:
        suffix += 1
    field.T = pikepdf.String(f"{name}_{suffix}")
    owners[f"{name}_{suffix}"] = RENAMED


def _take_form_settings(pdf: pikepdf.Pdf, form: pikepdf.Dictionary, foreign_form: pikepdf.Dictionary) -> None:
    """Take the default appearance, alignment, appearance flag and resources of another form, keeping its own."""
    for key in ("/DA", "/Q"):
        if key not in form and key in foreign_form:
            form[key] = _copy_in(pdf, foreign_form[key])
    if bool(foreign_form.get("/NeedAppearances")):
        form.NeedAppearances = True
    resources = foreign_form.get("/DR")
    if isinstance(resources, pikepdf.Dictionary):
        _take_resources(pdf, form, resources)


def _take_resources(pdf: pikepdf.Pdf, form: pikepdf.Dictionary, resources: pikepdf.Dictionary) -> None:
    """Add to the form's resources (fonts…) those of another form that it lacks."""
    own = form.get("/DR")
    if not isinstance(own, pikepdf.Dictionary):
        form.DR = _copy_in(pdf, resources)
        return
    for kind, entries in resources.items():
        if kind not in own:
            own[kind] = _copy_in(pdf, entries)
        elif isinstance(own[kind], pikepdf.Dictionary) and isinstance(entries, pikepdf.Dictionary):
            for name, value in entries.items():
                if name not in own[kind]:
                    own[kind][name] = _copy_in(pdf, value)


def _copy_in(pdf: pikepdf.Pdf, value: pikepdf.Object) -> pikepdf.Object:
    """Copy an object of another PDF, with all it uses; what was already copied with the pages is not copied again."""
    if value.is_indirect:
        return pdf.copy_foreign(value)
    if isinstance(value, pikepdf.Dictionary):
        return pikepdf.Dictionary({key: _copy_in(pdf, item) for key, item in value.items()})
    if isinstance(value, pikepdf.Array):
        return pikepdf.Array([_copy_in(pdf, item) for item in _items(value)])
    # Strings and names belong to their PDF too; numbers and booleans come as Python values.
    if isinstance(value, pikepdf.String):
        return pikepdf.String(bytes(value))
    if isinstance(value, pikepdf.Name):
        return pikepdf.Name(str(value))
    return value


def _items(array: object) -> Iterator[pikepdf.Object]:
    """The items of a PDF array; nothing if it is not one."""
    if isinstance(array, pikepdf.Array):
        yield from (array[index] for index in range(len(array)))


def _objects(items: Iterable[object]) -> list[pikepdf.Object]:
    """The items of a PDF array that are objects, not null or a number, which pikepdf reads as Python values.

    A page may list them besides its annotations (/Annots), as a reference to an object that does not exist, read as
    null, too: other programs leave them on taking an annotation out (annotations.read_annotations).
    """
    return [item for item in items if isinstance(item, pikepdf.Object)]


def _without(items: Iterable[object], removed: set[tuple[int, int]]) -> list[object]:
    """The items of a PDF array but the objects removed (by their number and generation); null and numbers stay."""
    return [item for item in items if not (isinstance(item, pikepdf.Object) and item.objgen in removed)]


def _fields_without(fields: pikepdf.Array, widgets: set[tuple[int, int]]) -> list[pikepdf.Object]:
    """Return the fields that still have a widget, with their kids on deleted pages left out."""
    kept = []
    for field in _items(fields):
        if not isinstance(field, pikepdf.Dictionary):
            kept.append(field)
            continue
        if field.objgen in widgets:
            continue
        kids = field.get("/Kids")
        if isinstance(kids, pikepdf.Array) and len(kids):
            remaining = _fields_without(kids, widgets)
            if not remaining:
                continue
            if len(remaining) != len(kids):
                field.Kids = pikepdf.Array(remaining)
        kept.append(field)
    return kept


def _leave_out_annotations(pdf: pikepdf.Pdf, groups: frozenset[AnnotationGroup]) -> None:
    """Take out of the pages the annotations of these groups, with the pop-up windows of their notes."""
    for page in pdf.pages:
        annots = page.obj.get("/Annots")
        if not isinstance(annots, pikepdf.Array):
            continue
        items = list(_items(annots))
        dropped = [item for item in items if _print_group(item) in groups]
        kept: list[object] = [item for item in items if _print_group(item) not in groups]
        page.obj.Annots = pdf.make_indirect(pikepdf.Array(_without_popups_of(dropped, kept)))


def _print_group(annotation: object) -> AnnotationGroup | None:
    if not isinstance(annotation, pikepdf.Dictionary) or not isinstance(annotation.get("/Subtype"), pikepdf.Name):
        return None
    return group_of(annotation)


def _remove_orphan_states(pdf: pikepdf.Pdf, placed: dict[int, pikepdf.Page], read: dict[str, pikepdf.Object]) -> None:
    """Take out of their pages the marks and states of the messages deleted, with their pop-up windows.

    It runs once the replies are linked: a mark whose message was written again answers it again.
    """
    for source_index, page in placed.items():
        items = list(_items(page.obj.get("/Annots")))
        present = {item.objgen for item in _objects(items) if item.is_indirect}
        deleted = {
            item.objgen
            for key, item in read.items()
            if key.partition(":")[0] == str(source_index) and item.is_indirect and item.objgen not in present
        }
        dropped: list[pikepdf.Object] = []
        kept: list[object] = [*items]
        # Several states given by the same person answer one another: only the first answers the message (12.5.6.3).
        while orphans := [item for item in _objects(kept) if _answers(item, deleted)]:
            dropped += orphans
            deleted = {item.objgen for item in orphans if item.is_indirect}
            kept = [item for item in kept if not any(item is orphan for orphan in orphans)]
        if dropped:
            page.obj.Annots = pdf.make_indirect(pikepdf.Array(_without_popups_of(dropped, kept)))


def _answers(item: pikepdf.Object, deleted: set[tuple[int, int]]) -> bool:
    """Whether it is a mark or a state of one of the annotations deleted from its page."""
    if not isinstance(item, pikepdf.Dictionary) or not is_state(item):
        return False
    answered = item.get("/IRT")
    return isinstance(answered, pikepdf.Dictionary) and answered.is_indirect and answered.objgen in deleted


def _without_popups_of(dropped: Iterable[object], items: list[object]) -> list[object]:
    """What a page lists but the pop-up windows of the annotations taken out of it.

    A window says whose it is (/Parent), but it may not: then it is that of the annotation that names it (/Popup).
    """
    notes = [item for item in dropped if isinstance(item, pikepdf.Dictionary)]
    parents = {note.objgen for note in notes if note.is_indirect}
    named = {popup.objgen for note in notes if isinstance(popup := note.get("/Popup"), pikepdf.Dictionary)}

    def goes(item: object) -> bool:
        if not isinstance(item, pikepdf.Dictionary):
            return False
        parent = item.get("/Parent")
        if isinstance(parent, pikepdf.Dictionary) and parent.is_indirect:
            return parent.objgen in parents
        return item.is_indirect and item.objgen in named

    return [item for item in items if not goes(item)]


def _write_outline(pdf: pikepdf.Pdf, bookmarks: list[Bookmark], placed: dict[int, pikepdf.Page]) -> None:
    """Write the outline from the bookmarks; remove it if there are none.

    The panel the PDF opens with is left as it was: only "Protection and Initial View" changes it.
    """
    if not bookmarks:
        if "/Outlines" in pdf.Root:
            del pdf.Root.Outlines
        return
    # What the items of the PDF had, by their place (as the bookmarks know them), taken before they are replaced.
    originals = outline_items(pdf)
    root = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Outlines))
    items = _write_items(pdf, bookmarks, root, placed, originals)
    root.First, root.Last, root.Count = items[0], items[-1], _visible_count(bookmarks)
    pdf.Root.Outlines = root


def _write_items(
    pdf: pikepdf.Pdf,
    bookmarks: list[Bookmark],
    parent: pikepdf.Dictionary,
    placed: dict[int, pikepdf.Page],
    originals: dict[OutlinePlace, pikepdf.Dictionary],
) -> list[pikepdf.Dictionary]:
    """Write one level of the outline, linked to its parent and to each other, and the levels under it."""
    items = [_outline_item(pdf, bookmark, placed, originals) for bookmark in bookmarks]
    for position, (item, bookmark) in enumerate(zip(items, bookmarks, strict=True)):
        item.Parent = parent
        if position > 0:
            item.Prev = items[position - 1]
        if position < len(items) - 1:
            item.Next = items[position + 1]
        if bookmark.children:
            children = _write_items(pdf, bookmark.children, item, placed, originals)
            item.First, item.Last = children[0], children[-1]
            count = _visible_count(bookmark.children)
            # ISO 32000-1, 12.3.3: negative when closed, counting what would show if it were opened.
            item.Count = count if bookmark.is_open else -count
    return items


def _outline_item(
    pdf: pikepdf.Pdf,
    bookmark: Bookmark,
    placed: dict[int, pikepdf.Page],
    originals: dict[OutlinePlace, pikepdf.Dictionary],
) -> pikepdf.Dictionary:
    """Make the item of one bookmark: what its original item had, with the title and style of the bookmark."""
    item = pikepdf.Dictionary()
    original = originals.get(bookmark.origin) if bookmark.origin is not None else None
    if isinstance(original, pikepdf.Dictionary):
        for key, value in original.items():
            if key not in OUTLINE_LINKS:
                item[key] = value
    elif bookmark.page in placed:
        item.Dest = _destination(placed[bookmark.page], bookmark.top, bookmark.view)
    item.Title = pikepdf.String(bookmark.title)
    _set_or_remove(item, "/F", (ITALIC_FLAG if bookmark.italic else 0) | (BOLD_FLAG if bookmark.bold else 0) or None)
    _set_or_remove(item, "/C", None if bookmark.color is None else pikepdf.Array(bookmark.color))
    return pdf.make_indirect(item)


def _destination(page: pikepdf.Page, top: float | None, view: View | None) -> pikepdf.Array:
    """A destination to a page (ISO 32000-1, 12.3.2.2): as its view says, or else at a height from its top if any."""
    if view is not None:
        kind, numbers = view
        return pikepdf.Array([page.obj, pikepdf.Name(kind), *numbers])
    if top is None:
        return pikepdf.Array([page.obj, pikepdf.Name.Fit])
    height = float(page.mediabox[3])
    return pikepdf.Array([page.obj, pikepdf.Name.XYZ, None, height - top, None])


def _set_or_remove(item: pikepdf.Dictionary, key: str, value: object) -> None:
    if value is None:
        if key in item:
            del item[key]
    else:
        item[key] = value


def _visible_count(bookmarks: list[Bookmark]) -> int:
    """How many items show at this level and under the open ones."""
    return sum(1 + (_visible_count(bookmark.children) if bookmark.is_open else 0) for bookmark in bookmarks)


def _write_safely(
    pdf: pikepdf.Pdf, plan: SavePlan, encryption: pikepdf.Encryption | bool, password: str, *, update_metadata: bool
) -> None:
    """Write to a new file next to the plan's target with this encryption, check it, and put it in the target's place.

    The password must open the written file, with every page of the plan: a PDF that its own password does not open is
    never put in place. With update_metadata, pikepdf writes the XMP metadata again (settle_metadata); without it, the
    metadata is kept as it is.
    """
    objects = pikepdf.ObjectStreamMode.generate if plan.compact else pikepdf.ObjectStreamMode.preserve

    def write(temporary: Path) -> None:
        pdf.save(temporary, encryption=encryption, fix_metadata_version=update_metadata, object_stream_mode=objects)
        _check(temporary, len(plan.pages), password)

    _put(plan, write)


def put_in_place(
    target: Path, write: Callable[[Path], object], check: Callable[[Path], object] = lambda _written: None
) -> None:
    """Write a new file next to the target and, only once it is written, put it in the target's place.

    It takes the target's permissions, if the target exists. If writing fails, or the new file cannot be put in place
    (on Windows, while another program has the target open: FileInUseError), or check, given the new file at the very
    last moment, finds a reason not to, the new file is removed and the target is left as it was.
    """
    temporary = _new_file_next_to(target)
    try:
        write(temporary)
        if target.exists():
            shutil.copymode(target, temporary)
        check(temporary)
        files.replace_file(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _new_file_next_to(target: Path) -> Path:
    """Create an empty hidden file in the target's folder, with the permissions of a new file."""
    while True:
        candidate = target.with_name(f".{target.name}.{secrets.token_hex(RANDOM_NAME_BYTES)}.part")
        try:
            descriptor = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, NEW_FILE_MODE)
        except FileExistsError:
            continue
        os.close(descriptor)
        return candidate


def _check(path: Path, page_count: int, password: str) -> None:
    """Open the written PDF again and read every page, so a broken result is never put in place.

    Raises:
        SaveError: the PDF does not have the pages it should.
    """
    with pikepdf.open(path, password=password) as written:
        if len(written.pages) != page_count:
            message = f"{path} has {len(written.pages)} pages instead of {page_count}"
            raise SaveError(message)
        for page in written.pages:
            _ = page.mediabox
