"""What Penfold tells when a file could not be opened, and why, as far as it knows (errors.DocumentOpenError).

The heading of a message is short and does not name the file, which the user has just chosen: libadwaita fits it in a
line (a heading in two makes GTK warn). Why goes in it, or in the body. Where several files are told of at once (Merge
Files), each gets its name and why, in a few words. Images that cannot be read are told of in the same way.
"""

from gettext import gettext as _

from penfold.errors import (
    DamagedPdfError,
    DocumentOpenError,
    EmptyFileError,
    ImageOpenError,
    MissingFileError,
    NotPdfError,
    ReadNotAllowedError,
)


def open_failure(error: DocumentOpenError | ImageOpenError) -> tuple[str, str]:
    """The heading and the body of the message that says a file could not be opened; the body may be empty."""
    if isinstance(error, NotPdfError):
        return _("This file is not a PDF"), ""
    if isinstance(error, EmptyFileError):
        return _("This file is empty"), ""
    if isinstance(error, DamagedPdfError):
        return damaged_pdf(), ""
    if isinstance(error, MissingFileError):
        return _("Could not read the file"), _("It no longer exists or has been moved.")
    if isinstance(error, ReadNotAllowedError):
        return _("Could not read the file"), _("You do not have permission to read it.")
    return _("Could not read the file"), ""


def unreadable_drop() -> tuple[str, str]:
    """The heading and the body of the message for something dropped that has no file on the computer to read.

    What it was, or how many files, is not known: Windows gives nothing of the files of a phone but their contents.
    """
    return _("Could not read what you dropped"), _(
        "If it is on a phone or inside a compressed file, copy it to a folder on the computer first."
    )


def damaged_pdf() -> str:
    """The heading for a PDF that cannot be read, or that Poppler cannot draw."""
    return _("This PDF is damaged")


def reason(error: DocumentOpenError | ImageOpenError) -> str:
    """Why a file could not be opened, in a few words, to go after its name when several are told of."""
    if isinstance(error, NotPdfError):
        return _("it is neither a PDF nor an image that Penfold can read")
    if isinstance(error, EmptyFileError):
        return _("it is empty")
    if isinstance(error, DamagedPdfError):
        return _("it is damaged")
    if isinstance(error, MissingFileError):
        return _("it no longer exists or has been moved")
    if isinstance(error, ReadNotAllowedError):
        return _("you do not have permission to read it")
    return _("it could not be read")


def file_reason(name: str, error: DocumentOpenError | ImageOpenError) -> str:
    """A file that could not be opened, by its name, and why."""
    return _("“{name}”: {reason}").format(name=name, reason=reason(error))
