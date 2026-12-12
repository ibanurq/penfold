"""Files attached to a PDF (ISO 32000-2, 7.7.4, 7.11.4 and 12.5.6.15).

A PDF keeps those attached to the document as a whole in the EmbeddedFiles name tree of its catalogue: each has a unique
key and a file specification, which holds the file itself (an embedded file stream) or only names a file outside the
PDF. Those shown as an icon on a page are file attachment annotations (annotations.py), each with its file
specification (/FS); their names need not be unique.

The document lists them as Attachment values, read from its source PDFs or added in Penfold. A file added in Penfold is
copied at once to a private folder, so what is saved is the file as it was when it was added, whatever happens to it
afterwards.
"""

import hashlib
import itertools
import mimetypes
import shutil
import string
import tempfile
import weakref
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

import pikepdf

from penfold.document.names import free_name, plain
from penfold.document.pdf_values import name as pdf_name
from penfold.document.pdf_values import pdf_date, text

# The type of a file whose type is not known.
UNKNOWN_TYPE = "application/octet-stream"
# The name of an attached file whose file specification gives none.
UNNAMED = "attachment"
# What Penfold never opens, only downloads: programs, scripts and packages that install programs, by their extension.
PROGRAM_EXTENSIONS = frozenset(
    {
        ".apk",
        ".appimage",
        ".bash",
        ".bat",
        ".bin",
        ".cmd",
        ".com",
        ".csh",
        ".deb",
        ".desktop",
        ".exe",
        ".flatpak",
        ".flatpakref",
        ".jar",
        ".js",
        ".ksh",
        ".msi",
        ".pif",
        ".pl",
        ".ps1",
        ".py",
        ".rpm",
        ".run",
        ".scr",
        ".sh",
        ".snap",
        ".vbe",
        ".vbs",
        ".wsf",
        ".zsh",
    }
)
# How programs begin, whatever their name: a Linux program, a Windows one, and a script that names its interpreter.
PROGRAM_STARTS = (b"\x7fELF", b"MZ", b"#!")
# How much of a file is enough to see how it begins.
FILE_START_BYTES = 4


class AttachmentError(Exception):
    """A file attached could not be read or written."""


@dataclass(frozen=True)
class Attachment:
    """A file attached to the document as a whole, or to a page, shown as an icon (a file attachment annotation).

    Attributes:
        name: the file's name, shown in the list and given to the file downloaded (/UF, else /F, else its key).
        key: what names it while the document is open, whatever its name: "source:key in the tree" if it was read
            from the name tree of a PDF, "page:source index:origin" from an annotation, "added:number" if it was added
            in Penfold.
        source: the position among the document's sources of the PDF whose name tree it was read from; None if not.
        tree_key: its key in the name tree of that PDF.
        annotation: the source index of the page and the origin (annotations.py) of the annotation it was read from.
        file: the private copy of a file added in Penfold.
        mime_type: the file's type: what the PDF says (/Subtype), else what its name suggests.
        embedded: whether the file is inside the PDF; a file specification may only name a file outside it.
        locked: whether the file is encrypted apart from the rest of the PDF (see files_locked), and cannot be read.
        read_name: its name as read from the PDF; "" for one added in Penfold.
        made: the extension of a file Penfold makes of what an annotation has, a sound's or a 3D object's
            (multimedia.py): such a file has no name of its own (""), and is named after its annotation's type; None
            for any other file.
    """

    name: str
    key: str
    source: int | None = None
    tree_key: str | None = None
    annotation: tuple[int, int] | None = None
    file: Path | None = None
    mime_type: str = UNKNOWN_TYPE
    embedded: bool = True
    locked: bool = False
    read_name: str = ""
    made: str | None = None

    @property
    def renamed(self) -> bool:
        """Whether one read from a PDF has another name now."""
        return bool(self.read_name) and self.name != self.read_name


def read_attachments(pdf: pikepdf.Pdf, source: int) -> list[Attachment]:
    """The files attached to a PDF as a whole, in the order of their names; source is its position among the sources.

    A name tree that cannot be read counts as none.
    """
    locked = files_locked(pdf)
    return in_order(_read_from_tree(key, found, source, locked=locked) for key, found in tree_items(pdf))


def files_locked(pdf: pikepdf.Pdf) -> bool:
    """Whether the PDF encrypts its attached files apart from the rest (its /EFF crypt filter, PDF 1.6).

    Neither qpdf nor Poppler decrypts them that way: what they give of such a file is still encrypted.
    """
    if not pdf.is_encrypted:
        return False
    encryption = pdf.encryption
    return bool(encryption.file_method != encryption.stream_method)


def in_order(attachments: Iterable[Attachment]) -> list[Attachment]:
    """Attachments in the order of their names, without capitals or accents counting, the same on every computer."""
    return sorted(attachments, key=lambda attachment: (plain(attachment.name), attachment.name))


def with_free_names(added: Iterable[Attachment], present: Iterable[Attachment]) -> list[Attachment]:
    """The attachments added, each renamed like "photo (2).png" if another one already has its name."""
    taken = {attachment.name for attachment in present}
    renamed = []
    for attachment in added:
        name = free_name(attachment.name, taken)
        taken.add(name)
        renamed.append(attachment if name == attachment.name else replace(attachment, name=name))
    return renamed


def specification(pdf: pikepdf.Pdf, tree_key: str) -> pikepdf.Object | None:
    """The file specification with this key in the name tree of a PDF, if it has it."""
    return dict(tree_items(pdf)).get(tree_key)


def tree_items(pdf: pikepdf.Pdf) -> list[tuple[str, pikepdf.Object]]:
    """The keys and file specifications of the EmbeddedFiles name tree of a PDF; none if it cannot be read."""
    return list(_tree_items(_tree_object(pdf.Root.get("/Names"))))


def specified_name(found: pikepdf.Object, key: str) -> str:
    """The name of the file of a file specification, without any folder: /UF, else /F, else the key in the tree.

    One that is a web address (/FS /URL, 7.11.5) is named by the whole address.
    """
    if isinstance(found, pikepdf.String):
        return _file_name(text(found)) or key
    if not isinstance(found, pikepdf.Dictionary):
        return key
    if pdf_name(found.get("/FS")) == "URL":
        return text(found.get("/F")) or key
    return _file_name(text(found.get("/UF"))) or _file_name(text(found.get("/F"))) or key


def embedded_stream(found: pikepdf.Object) -> pikepdf.Stream | None:
    """The embedded file stream of a file specification: the file itself, if it is inside the PDF."""
    files = found.get("/EF") if isinstance(found, pikepdf.Dictionary) else None
    if not isinstance(files, pikepdf.Dictionary):
        return None
    stream = files.get("/UF", files.get("/F"))
    return stream if isinstance(stream, pikepdf.Stream) else None


def embedded_specification(pdf: pikepdf.Pdf, name: str, path: Path, mime_type: str) -> pikepdf.Dictionary:
    """A file specification with a file embedded in a PDF, as the standard asks (7.11.3, 7.11.4).

    The file has its type, its size, its dates and its checksum; saving compresses it. The date of creation is when it
    was attached.

    Raises:
        OSError: the file cannot be read.
    """
    data = path.read_bytes()
    changed = datetime.fromtimestamp(path.stat().st_mtime, UTC)
    stream = pikepdf.Stream(pdf, data)
    stream.Type = pikepdf.Name.EmbeddedFile
    stream.Subtype = pikepdf.Name(f"/{mime_type}")
    stream.Params = pikepdf.Dictionary(
        Size=len(data),
        CreationDate=pdf_date(datetime.now(UTC)),
        ModDate=pdf_date(changed),
        CheckSum=pikepdf.String(hashlib.md5(data, usedforsecurity=False).digest()),
    )
    return pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Filespec,
            F=pikepdf.String(name),
            UF=pikepdf.String(name),
            EF=pikepdf.Dictionary(F=stream, UF=stream),
        )
    )


def is_program(name: str, start: bytes) -> bool:
    """Whether a file is a program or a script, which Penfold does not open: by its extension or how it begins.

    The system's own guess is no help: it takes any text for a possible program. Either is enough: a program named as
    text is known by how it begins; a name made to look like another (spaces before ".exe", a mark that shows it
    backwards), by its real extension. Dots and spaces at the end do not count, as Windows drops them.
    """
    name = name.rstrip(string.whitespace + ".")
    dot = name.rfind(".")
    extension = name[dot:].casefold() if dot > 0 else ""
    return extension in PROGRAM_EXTENSIONS or start.startswith(PROGRAM_STARTS)


class AddedFiles:
    """The private copies of the files added in Penfold to a document, in a folder only the user can read.

    The folder is removed when the document is closed (or, if Penfold stops before, when Python exits).
    """

    def __init__(self) -> None:
        """Start without copies; the folder is made with the first."""
        self._folder: Path | None = None
        self._remove_folder: Callable[[], object] | None = None
        self._numbers = itertools.count(1)

    def take(self, path: Path) -> Attachment:
        """Copy a file, to attach it to the document with its name.

        Raises:
            AttachmentError: the file cannot be read, or is not a file.
        """
        number = next(self._numbers)
        copy = self._folder_for_copies() / str(number) / path.name
        try:
            if not path.is_file():
                message = f"{path} is not a file"
                raise AttachmentError(message)
            copy.parent.mkdir()
            # With its date of change, which is written in the PDF.
            shutil.copy2(path, copy)
        except OSError as error:
            shutil.rmtree(copy.parent, ignore_errors=True)
            raise AttachmentError(str(path)) from error
        guessed, _encoding = mimetypes.guess_type(path.name, strict=False)
        return Attachment(path.name, f"added:{number}", file=copy, mime_type=guessed or UNKNOWN_TYPE)

    def _folder_for_copies(self) -> Path:
        if self._folder is None:
            self._folder = Path(tempfile.mkdtemp(prefix="penfold-attachments-"))
            self._remove_folder = weakref.finalize(self, shutil.rmtree, self._folder, ignore_errors=True)
        return self._folder

    def close(self) -> None:
        """Remove the copies."""
        if self._remove_folder is not None:
            self._remove_folder()


def page_attachment(found: object, page: int, origin: int, *, locked: bool) -> Attachment | None:
    """The file of a file attachment annotation, from its file specification (/FS); None if it has none.

    The page is its source index, and origin the annotation's place in its /Annots (annotations.py). A file without a
    name is named after what it is.
    """
    if not isinstance(found, pikepdf.Dictionary | pikepdf.String):
        return None
    read = _read(f"page:{page}:{origin}", found, specified_name(found, UNNAMED), locked=locked)
    return replace(read, annotation=(page, origin))


def made_attachment(page: int, origin: int, extension: str, *, can_make: bool) -> Attachment:
    """The file Penfold makes of what an annotation has, a sound's or a 3D object's, with this extension.

    It is not inside the PDF (embedded) if Penfold cannot make it.
    """
    mime_type = mimetypes.guess_type(f"file{extension}", strict=False)[0] or UNKNOWN_TYPE
    key = f"page:{page}:{origin}"
    return Attachment("", key, annotation=(page, origin), mime_type=mime_type, embedded=can_make, made=extension)


def _read_from_tree(key: str, found: pikepdf.Object, source: int, *, locked: bool) -> Attachment:
    read = _read(f"{source}:{key}", found, specified_name(found, key), locked=locked)
    return replace(read, source=source, tree_key=key)


def _read(key: str, found: pikepdf.Object, name: str, *, locked: bool) -> Attachment:
    stream = embedded_stream(found)
    mime_type = pdf_name(stream.get("/Subtype")) if stream is not None else ""
    if not mime_type or "/" not in mime_type:
        mime_type = mimetypes.guess_type(name, strict=False)[0] or UNKNOWN_TYPE
    return Attachment(
        name,
        key,
        mime_type=mime_type,
        embedded=stream is not None,
        locked=locked and stream is not None,
        read_name=name,
    )


def _tree_object(names: object) -> pikepdf.Object | None:
    """The EmbeddedFiles name tree of a catalogue's /Names, if it has one."""
    tree = names.get("/EmbeddedFiles") if isinstance(names, pikepdf.Dictionary) else None
    return tree if isinstance(tree, pikepdf.Dictionary) else None


def _tree_items(tree: pikepdf.Object | None) -> Iterator[tuple[str, pikepdf.Object]]:
    """The keys and file specifications of a name tree; nothing if it cannot be read."""
    if tree is None:
        return
    try:
        items = list(pikepdf.NameTree(tree).items())
    except (pikepdf.PdfError, ValueError, TypeError):
        return
    for key, found in items:
        yield (key if isinstance(key, str) else key.decode("latin-1")), found


def _file_name(path: str) -> str:
    """The last part of a file specification string, which may name folders with a slash or a backslash (7.11.2)."""
    return path.replace("\\", "/").rsplit("/", 1)[-1].strip()
