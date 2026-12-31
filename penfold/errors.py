"""Errors that Penfold explains to the user.

Every error raised on purpose derives from PenfoldError, so the interface can tell them apart from programming errors.
"""

from datetime import datetime
from pathlib import Path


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


class FileChangedError(SaveError):
    """Another program changed the file since Penfold read it or last saved it: saving over it would erase that."""


class ImageOpenError(PenfoldError):
    """The file could not be read as an image (missing, unreadable, damaged, or of another format)."""

    def __init__(self, path: Path) -> None:
        """Say which file."""
        super().__init__(f"{path} could not be read as an image")
        self.path = path


class SigningError(PenfoldError):
    """The PDF could not be signed; there is no signed copy of it."""


class SigningCancelledError(SigningError):
    """The user did not give the system what the key needs, such as its PIN: nothing went wrong."""


class NoTimestampAnswerError(SigningError):
    """The server asked for the timestamp of the signature does not answer."""


class InvalidTimestampError(SigningError):
    """What the server gives is not a good timestamp of the signature."""


class CertificateStoreError(PenfoldError):
    """The certificates the system keeps for the user could not be read, or one of them could not sign."""


class KeyCancelledError(CertificateStoreError):
    """The user did not give the system what a key needs to sign, such as its PIN."""


class CertificateFileError(PenfoldError):
    """The certificate chosen, from a file or of the system, cannot be used to sign; its subclasses tell why, if known.

    Alone, it is not a certificate file, or it is damaged or cannot be read.
    """


class CertificatePasswordError(CertificateFileError):
    """The certificate needs a password, and the one given is missing or wrong."""


class MissingKeyError(CertificateFileError):
    """The file has the certificate, but not the key that signs."""


class NotForSigningError(CertificateFileError):
    """The certificate says it is for other uses, such as encrypting."""


class UnknownKeyError(CertificateFileError):
    """The key of the certificate is of a kind that Penfold does not sign with."""


class ExpiredCertificateError(CertificateFileError):
    """The certificate is no longer valid."""

    def __init__(self, valid_until: datetime) -> None:
        """Keep when it stopped being valid."""
        super().__init__(valid_until.isoformat())
        self.valid_until = valid_until


class FutureCertificateError(CertificateFileError):
    """The certificate is not valid yet."""

    def __init__(self, valid_from: datetime) -> None:
        """Keep when it starts to be valid."""
        super().__init__(valid_from.isoformat())
        self.valid_from = valid_from
