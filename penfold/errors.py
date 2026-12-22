"""Errors that Penfold explains to the user.

Every error raised on purpose derives from PenfoldError, so the interface can tell them apart from programming errors.
"""


class PenfoldError(Exception):
    """An expected problem that Penfold reports to the user."""


class DocumentOpenError(PenfoldError):
    """The file could not be opened as a PDF (missing, unreadable or damaged)."""


class PasswordRequiredError(DocumentOpenError):
    """The PDF needs a password to be opened, and the one given is missing or wrong."""


class AssemblyNotAllowedError(PenfoldError):
    """The PDF's user access permissions, which are respected, do not let its pages be added to another or merged.

    The pages would end up in a file without those permissions.
    """


class SaveError(PenfoldError):
    """The PDF could not be saved; the file that was there is left as it was."""


class FileInUseError(SaveError):
    """The file could not be replaced: another program has it open, and the system does not let it be (Windows)."""


class ImageOpenError(PenfoldError):
    """The file could not be read as an image to insert (missing, unreadable, damaged, or of another format)."""
