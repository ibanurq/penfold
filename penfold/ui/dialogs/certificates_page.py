"""The "Select Certificate" page of the "Sign Digitally" dialogue: the certificates found, and one from a file.

Those found are the ones the system keeps for the user. One that cannot sign is greyed out, and says why. The one chosen
has a mark, to see it when it is going to be changed.
"""

from gettext import gettext as _

from gi.repository import Adw, GObject, Gtk

from penfold import config
from penfold.document.signatures import Certificate
from penfold.errors import CertificateFileError, ExpiredCertificateError, FutureCertificateError
from penfold.signing.signer import FoundCertificate
from penfold.ui.dialogs.properties_dialog import format_day


def described(certificate: Certificate, problem: CertificateFileError | None = None) -> str:
    """Who gave a certificate and, in another line, until when it is valid, or why it cannot sign."""
    if isinstance(problem, ExpiredCertificateError):
        validity = _("Expired on {date}").format(date=format_day(problem.valid_until))
    elif isinstance(problem, FutureCertificateError):
        validity = _("Its validity starts on {date}").format(date=format_day(problem.valid_from))
    elif problem is not None:
        validity = _("Unsupported type")
    else:
        day = format_day(certificate.valid_until)
        # Translators: until when a certificate is valid; {date} is a day, such as "March 14, 2028".
        validity = _("Valid until {date}").format(date=day) if day else ""
    return "\n".join(line for line in (certificate.authority, validity) if line)


class _CertificateRow(Adw.ActionRow):
    """A certificate found."""

    def __init__(self, found: FoundCertificate) -> None:
        super().__init__(use_markup=False, activatable=True, subtitle_lines=0, sensitive=found.problem is None)
        self.found = found
        self.set_title(found.certificate.holder)
        self.set_subtitle(described(found.certificate, found.problem))
        self.mark = Gtk.Image(icon_name="object-select-symbolic", visible=False, css_classes=["accent"])
        self.add_suffix(self.mark)


@Gtk.Template(resource_path=f"{config.RESOURCE_BASE_PATH}/ui/dialogs/certificates_page.ui")
class PenfoldCertificatesPage(Adw.NavigationPage):
    """The certificates to choose from.

    "certificate-chosen" is emitted with one of those found, a FoundCertificate; "file-requested", to choose one from a
    file.
    """

    __gtype_name__ = "PenfoldCertificatesPage"
    __gsignals__ = {  # noqa: RUF012 (GObject reads it)
        "certificate-chosen": (GObject.SignalFlags.RUN_LAST, None, (object,)),
        "file-requested": (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    choices: Adw.PreferencesPage = Gtk.Template.Child()
    found_group: Adw.PreferencesGroup = Gtk.Template.Child()
    file_row: Adw.ButtonRow = Gtk.Template.Child()

    def __init__(self) -> None:
        """Start with none, while they are being found."""
        super().__init__()
        self.rows: list[_CertificateRow] = []
        self._chosen: Certificate | None = None

    def show_found(self, found: list[FoundCertificate]) -> None:
        """Show the certificates found, once."""
        for each in found:
            row = _CertificateRow(each)
            row.connect("activated", self._on_row_activated)
            self.found_group.add(row)
            self.rows.append(row)
        if not found:
            self.found_group.set_description(_("None were found"))
        self.mark(self._chosen)

    def mark(self, chosen: Certificate | None) -> None:
        """Mark the certificate chosen, if it is one of those found."""
        self._chosen = chosen
        for row in self.rows:
            row.mark.set_visible(row.found.certificate == chosen)

    def _on_row_activated(self, row: _CertificateRow) -> None:
        self.emit("certificate-chosen", row.found)

    @Gtk.Template.Callback()
    def _on_file_activated(self, _row: Adw.ButtonRow) -> None:
        self.emit("file-requested")
