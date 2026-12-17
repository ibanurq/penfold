"""The properties of a document: what the Properties dialogue shows, and writing what it lets be changed.

They describe the PDF as it was opened (its version and security), its document information as it is now (what was
written in Properties, and when it was last saved) and its pages as they are now (and their sizes, after the edits).
Saving writes the information changed (write_information).
"""

import logging
import re
from dataclasses import dataclass, fields, replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Self

import pikepdf

from penfold.document.pages import PaperSize
from penfold.document.pdf_values import decoded
from penfold.document.pdf_values import pdf_date as written_date

log = logging.getLogger(__name__)

# How far two sizes may be apart, in points, and still be the same size (about a third of a millimetre).
SIZE_TOLERANCE = 1.0
# Points in an inch.
POINTS_PER_INCH = 72.0
# A PDF date (7.9.4): D:YYYYMMDDHHmmSSOHH'mm, where everything after the year may be left out.
PDF_DATE = re.compile(
    r"(?:D:)?(?P<year>\d{4})(?P<month>\d{2})?(?P<day>\d{2})?(?P<hour>\d{2})?(?P<minute>\d{2})?(?P<second>\d{2})?"
    r"(?:(?P<utc>Z)|(?P<sign>[+-])(?P<zone_hours>\d{2})'?(?P<zone_minutes>\d{2})?'?)?"
)
# Where each part of the editable information is in the document information (/Info, 14.3.3) and in the XMP metadata
# (14.3.2), which many PDFs have as well: both are written, so that no reader shows the old one.
INFORMATION_KEYS = {
    "title": ("/Title", "dc:title"),
    "author": ("/Author", "dc:creator"),
    "subject": ("/Subject", "dc:description"),
    "keywords": ("/Keywords", "pdf:Keywords"),
}
# What reading XMP metadata that cannot be read raises: XML not well formed (lxml's XMLSyntaxError is a SyntaxError) or
# not XMP (ValueError); or, as some programs write it, not a stream or one that cannot be decoded (pikepdf.PdfError).
UNREADABLE_METADATA = (SyntaxError, ValueError, pikepdf.PdfError)


@dataclass(frozen=True)
class EditableInformation:
    """What Properties lets be written about a document; None for what it does not have."""

    title: str | None = None
    author: str | None = None
    subject: str | None = None
    keywords: str | None = None


@dataclass(frozen=True)
class PdfInformation:
    """The document information of a PDF (/Info, 14.3.3); None for what it does not have."""

    title: str | None = None
    author: str | None = None
    subject: str | None = None
    keywords: str | None = None
    creator: str | None = None
    """The program that made the original document."""
    producer: str | None = None
    """The program that turned it into a PDF."""
    created: datetime | None = None
    modified: datetime | None = None

    @classmethod
    def of(cls, pdf: pikepdf.Pdf) -> "PdfInformation":
        """Read the document information of a PDF; values that are empty or cannot be read are left out."""
        info = pdf.docinfo
        return cls(
            title=info_text(info, "/Title"),
            author=info_text(info, "/Author"),
            subject=info_text(info, "/Subject"),
            keywords=info_text(info, "/Keywords"),
            creator=info_text(info, "/Creator"),
            producer=info_text(info, "/Producer"),
            created=_info_date(info, "/CreationDate"),
            modified=_info_date(info, "/ModDate"),
        )

    @property
    def editable(self) -> EditableInformation:
        """The part of it that Properties lets be written."""
        return EditableInformation(**{field.name: getattr(self, field.name) for field in fields(EditableInformation)})

    def with_editable(self, editable: EditableInformation) -> Self:
        """The same information with this title, author, subject and keywords."""
        return replace(self, **{field.name: getattr(editable, field.name) for field in fields(editable)})


@dataclass(frozen=True)
class DocumentProperties:
    """What the Properties dialogue shows about a document."""

    information: PdfInformation
    file: Path | None
    """The file of the document; None for a new document, not saved yet."""
    file_size: int | None
    """The size of the file in bytes, as it is now on disk; None without a file."""
    page_count: int
    page_size: tuple[float, float] | None
    """The width and height of every page as shown, in points; None if they are not all the same size."""
    pdf_version: str | None
    """The version of the PDF, such as "1.7"; None for a new document."""
    pdf_a: str | None
    """The PDF/A conformance it declares, such as "PDF/A-2b"; None if it declares none."""
    language: str | None
    """The language it says its text is in, as a language tag such as "es-ES" (/Lang, 14.9.2); None if it says none."""
    has_password: bool
    """Whether it needs a password to be opened."""
    denied: list[str]
    """The names of the user access permissions it denies (access_permissions.py), whether respected or not."""


def read_pdf_a(pdf: pikepdf.Pdf) -> str | None:
    """The PDF/A conformance a PDF declares in its XMP metadata, such as "PDF/A-2b"; None if it declares none.

    Only read: what it declares is not checked, and metadata that cannot be read declares nothing.
    """
    if "/Metadata" not in pdf.Root:
        return None
    try:
        # Not opened to be changed ("with"): it is only read, and left as it is.
        metadata = pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False, strict=True)
        part, level = metadata.get("pdfaid:part"), metadata.get("pdfaid:conformance")
    except UNREADABLE_METADATA:
        return None
    if not isinstance(part, str) or not part.strip():
        return None
    return f"PDF/A-{part.strip()}{level.strip().lower() if isinstance(level, str) else ''}"


def read_language(pdf: pikepdf.Pdf) -> str | None:
    """The language a PDF says its text is in (/Lang), as it says it; None if it says none."""
    value = pdf.Root.get("/Lang")
    language = decoded(value).strip() if isinstance(value, pikepdf.String) else ""
    return language or None


def write_information(
    pdf: pikepdf.Pdf, read: EditableInformation, chosen: EditableInformation, modified: datetime | None = None
) -> None:
    """Write in a PDF what differs from the information read, and when it was modified, if given.

    It is written in the document information and, if the PDF has XMP metadata, there too; a PDF without it does not
    get it. Nothing else of either changes: neither the producer nor the other dates.
    """
    changed = {name: getattr(chosen, name) for name in INFORMATION_KEYS if getattr(chosen, name) != getattr(read, name)}
    if not changed and modified is None:
        return
    info = pdf.docinfo
    for name, value in changed.items():
        key = INFORMATION_KEYS[name][0]
        if value is not None:
            info[key] = pikepdf.String(value)
        elif key in info:
            del info[key]
    if modified is not None:
        info["/ModDate"] = written_date(modified)
    if "/Metadata" in pdf.Root:
        _write_metadata(pdf, changed, modified)


def _write_metadata(pdf: pikepdf.Pdf, changed: dict[str, str | None], modified: datetime | None) -> None:
    """Write the information changed in the XMP metadata of a PDF; metadata that cannot be read is left as it is.

    The document information is written apart: pikepdf's own update of it would delete what the XMP metadata lacks.
    """
    try:
        with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False, strict=True) as metadata:
            for name, value in changed.items():
                key = INFORMATION_KEYS[name][1]
                if value is not None:
                    # The authors are a list in XMP; the one written is all of them, as the document information has it.
                    metadata[key] = [value] if name == "author" else value
                elif key in metadata:
                    del metadata[key]
            if modified is not None:
                moment = modified.astimezone(UTC).isoformat(timespec="seconds")
                metadata["xmp:ModifyDate"] = moment
                metadata["xmp:MetadataDate"] = moment
    except UNREADABLE_METADATA as error:
        log.warning("The XMP metadata could not be read, so it was not changed: %s", error)


def settle_metadata(pdf: pikepdf.Pdf, *, changed: bool) -> bool:
    """Make XMP metadata that cannot be read again, if the document changed; return whether pikepdf may update it.

    Metadata that can be read is left to pikepdf, which writes it again with the same content when saving and updates
    the version of PDF it states. Metadata that cannot be read is kept as it is, byte for byte, unless the document has
    changes: then it is made again from the document information, so that every PDF changed has metadata that can be
    read. What only the broken metadata had is lost, as nothing could read it.

    The result is pikepdf's fix_metadata_version when saving: never for broken metadata kept, which pikepdf would
    change on its own (empty it, or drop part of its text).
    """
    if "/Metadata" not in pdf.Root or _metadata_can_be_read(pdf):
        return True
    if not changed:
        return False
    del pdf.Root["/Metadata"]
    with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as metadata:
        metadata.load_from_docinfo(pdf.docinfo)
        if "xmp:ModifyDate" in metadata:
            metadata["xmp:MetadataDate"] = metadata["xmp:ModifyDate"]
    return True


def _metadata_can_be_read(pdf: pikepdf.Pdf) -> bool:
    """Whether the XMP metadata of a PDF can be read."""
    try:
        # Not opened to be changed ("with"): it is only read, and left as it is.
        pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False, strict=True).get("dc:title")
    except UNREADABLE_METADATA:
        return False
    return True


def info_text(info: pikepdf.Dictionary, key: str) -> str | None:
    """A text of the document information, without spaces around it; None if it is missing, empty or not a text."""
    value = info.get(key)
    if not isinstance(value, pikepdf.String):
        return None
    text = decoded(value).strip()
    return text or None


def _info_date(info: pikepdf.Dictionary, key: str) -> datetime | None:
    """A date of the document information; None if it is missing or not a valid date."""
    text = info_text(info, key)
    return None if text is None else pdf_date(text)


def pdf_date(text: str) -> datetime | None:
    """Read a PDF date (7.9.4), in its time zone if it says one; None if it is not a valid date."""
    match = PDF_DATE.match(text)
    if match is None:
        return None
    parts = match.groupdict()
    zone = None
    try:
        if parts["utc"]:
            zone = UTC
        elif parts["sign"]:
            offset = timedelta(hours=int(parts["zone_hours"]), minutes=int(parts["zone_minutes"] or 0))
            zone = timezone(-offset if parts["sign"] == "-" else offset)
        return datetime(
            int(parts["year"]),
            int(parts["month"] or 1),
            int(parts["day"] or 1),
            int(parts["hour"] or 0),
            int(parts["minute"] or 0),
            int(parts["second"] or 0),
            tzinfo=zone,
        )
    except ValueError:  # Such as a 13th month, or an offset of a day or more.
        return None


def common_size(sizes: list[tuple[float, float]]) -> tuple[float, float] | None:
    """The size all the pages share, within SIZE_TOLERANCE; None if they differ or there are none."""
    if not sizes:
        return None
    width, height = sizes[0]
    for other_width, other_height in sizes[1:]:
        if abs(other_width - width) > SIZE_TOLERANCE or abs(other_height - height) > SIZE_TOLERANCE:
            return None
    return width, height


def paper_size(size: tuple[float, float]) -> PaperSize | None:
    """The known paper a page size is, upright or lying; None if it is none of them."""
    shorter, longer = sorted(size)
    for paper in PaperSize:
        paper_shorter, paper_longer = paper.value
        if abs(shorter - paper_shorter) <= SIZE_TOLERANCE and abs(longer - paper_longer) <= SIZE_TOLERANCE:
            return paper
    return None


def millimetres(points: float) -> float:
    """A length in points, in millimetres."""
    return points / POINTS_PER_INCH * 25.4
