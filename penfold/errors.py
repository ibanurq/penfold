"""Errors that Penfold explains to the user.

Every error raised on purpose derives from PenfoldError, so the interface can tell them apart from programming errors.
"""


class PenfoldError(Exception):
    """An expected problem that Penfold reports to the user."""


class DocumentOpenError(PenfoldError):
    """The file could not be opened as a PDF; its subclasses tell why, when it is known (ui/open_failure.py says it).

    Alone, the file could not be read, for a reason the user cannot remedy (a fault of the disk, say).
    """


class PasswordRequiredError(DocumentOpenError):
    """The PDF needs a password to be opened, and the one given is missing or wrong."""


class MissingFileError(DocumentOpenError):
    """The file is no longer there: it was deleted or moved."""


class ReadNotAllowedError(DocumentOpenError):
    """The system does not let the user read the file."""


class EmptyFileError(DocumentOpenError):
    """The file is empty: a download that failed, say."""


class NotPdfError(DocumentOpenError):
    """The file is not a PDF: it does not start as one (a text, a web page saved with the name of a PDF…)."""


class DamagedPdfError(DocumentOpenError):
    """The file starts as a PDF but cannot be read as one: it is damaged, in a way Penfold does not tolerate (yet)."""


class AssemblyNotAllowedError(PenfoldError):
    """The PDF's user access permissions, which are respected, do not let its pages be added to another or merged.

    The pages would end up in a file without those permissions.
    """


class SaveError(PenfoldError):
    """The PDF could not be saved; the file that was there is left as it was."""


class AppendError(SaveError):
    """The PDF cannot be changed by only adding to its file (document/appending.py), as a signed one has to be."""


class FileInUseError(SaveError):
    """The file could not be replaced: another program has it open, and the system does not let it be (Windows)."""


class ImageOpenError(PenfoldError):
    """The file could not be read as an image to insert (missing, unreadable, damaged, or of another format)."""
