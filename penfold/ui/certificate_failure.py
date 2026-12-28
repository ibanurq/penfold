"""What Penfold tells when a certificate file cannot be used to sign, and why if it knows."""

from gettext import gettext as _

from penfold.errors import (
    CertificateFileError,
    ExpiredCertificateError,
    FutureCertificateError,
    MissingKeyError,
    NotForSigningError,
    UnknownKeyError,
)
from penfold.ui.dialogs.properties_dialog import format_day


def certificate_failure(error: CertificateFileError) -> tuple[str, str]:
    """The heading and the body of the message that tells why a certificate file cannot be used.

    The heading does not name the file, which the user has just chosen, so that it fits in a line.
    """
    if isinstance(error, MissingKeyError):
        return _("Missing Private Key"), _("The file has the certificate, but not the key needed to sign.")
    if isinstance(error, ExpiredCertificateError):
        body = _("It expired on {date} and cannot be used to sign.")
        return _("Expired Certificate"), body.format(date=format_day(error.valid_until))
    unusable = _("Invalid Certificate")
    if isinstance(error, FutureCertificateError):
        return unusable, _("Its validity starts on {date}").format(date=format_day(error.valid_from))
    if isinstance(error, NotForSigningError):
        return unusable, _("It cannot be used to sign digitally")
    if isinstance(error, UnknownKeyError):
        return unusable, _("Unsupported type")
    return _("Could not read the file"), _("It is not a certificate or it is damaged.")
