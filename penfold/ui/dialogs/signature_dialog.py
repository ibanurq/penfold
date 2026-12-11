"""What a digital signature says, to read and copy: who signed, when, and the certificate it comes with.

Nothing in it is checked, and the window says so first. It only shows, so it closes with its X, as Properties. Rows
without a value are left out, and so is the certificate's group if the signature comes with none that can be read;
the timestamp row says when there is none, as its absence matters.
"""

from gettext import gettext as _
from gettext import pgettext

from gi.repository import Adw, Gtk

from penfold.document.signatures import Certificate, Signature, Timestamp
from penfold.ui.dialogs.properties_dialog import format_date, format_day, property_row
from penfold.ui.sidebar.signatures_view import signature_name

# Wider than Properties: the names of certificate issuers are long.
CONTENT_WIDTH = 520
WARNING_ICON = "dialog-warning-symbolic"


class PenfoldSignatureDialog(Adw.PreferencesDialog):
    """Shows what one signature says."""

    __gtype_name__ = "PenfoldSignatureDialog"

    def __init__(self, signature: Signature) -> None:
        """Create the window of a signature."""
        super().__init__(title=dialog_title(signature), content_width=CONTENT_WIDTH, search_enabled=False)
        page = Adw.PreferencesPage()
        page.add(_warning())
        for title, rows in groups(signature):
            shown = [(name, value) for name, value in rows if value]
            if shown:
                group = Adw.PreferencesGroup(title=title)
                for name, value in shown:
                    group.add(property_row(name, value))
                page.add(group)
        self.add(page)


def dialog_title(signature: Signature) -> str:
    """The window's title: the signature of whoever says they signed; for one that does not say, its panel name."""
    if not signature.name:
        return signature_name(signature)
    return _("Signature of {name}").format(name=signature.name)


def _warning() -> Adw.PreferencesGroup:
    """The notice on top, with the warning sign in a grey circle: none of it is checked."""
    row = Adw.ActionRow(title=_("This signature has not been checked"))
    icon = Gtk.Image(icon_name=WARNING_ICON, valign=Gtk.Align.CENTER)
    icon.add_css_class("attachment-icon")
    row.add_prefix(icon)
    group = Adw.PreferencesGroup()
    group.add(row)
    return group


def groups(signature: Signature) -> list[tuple[str, list[tuple[str, str | None]]]]:
    """Each group's title and its rows, as a name and a value (None or empty to leave the row out)."""
    signed = [
        (_("Name"), signature.name),
        (_("Date and Time"), _signing_time(signature)),
        (_("Timestamp"), _timestamp(signature.timestamp)),
        (_("Reason"), signature.reason),
        (_("Location"), signature.location),
    ]
    return [(_("Signed By"), signed), (_("Certificate Details"), _certificate_rows(signature.certificate))]


def _signing_time(signature: Signature) -> str | None:
    """When it was signed, saying that this is the time of the program it was signed with (a web service, often)."""
    shown = format_date(signature.signed_at)
    if shown is None:
        return None
    # Translators: the time a signature says it was made, by the clock of the program (or web service) that made it.
    return _("{date} (according to the program it was signed with)").format(date=shown)


def _timestamp(timestamp: Timestamp | None) -> str:
    """When the timestamp says the signature existed, and who issued it; that there is none, if so."""
    if timestamp is None:
        # Translators: the signature carries no timestamp.
        return pgettext("timestamp", "None")
    shown = format_date(timestamp.time) or ""
    if not timestamp.issuer:
        return shown
    # Translators: a timestamp's time, then who issued it (such as "December 11, 2026, 09:05 (Izenpe)").
    return _("{date} ({issuer})").format(date=shown, issuer=timestamp.issuer)


def _certificate_rows(certificate: Certificate | None) -> list[tuple[str, str | None]]:
    """The rows of the certificate's group; none without a certificate."""
    if certificate is None:
        return []
    return [
        (_("Holder"), certificate.holder),
        (_("Issued By"), certificate.issuer),
        (_("Valid From"), format_day(certificate.valid_from)),
        (_("Valid Until"), format_day(certificate.valid_until)),
        (_("Serial Number"), certificate.serial_number),
        (_("Fingerprint (SHA-256)"), in_two_lines(certificate.fingerprint)),
    ]


def in_two_lines(fingerprint: str) -> str:
    """A fingerprint ("9C:21:…") in two lines of as many pairs, the first ending with its colon, as tools write them.

    Left to wrap by itself, it would break anywhere and with a hyphen that is not part of it.
    """
    pairs = fingerprint.split(":")
    middle = (len(pairs) + 1) // 2
    if middle == len(pairs):
        return fingerprint
    return f"{':'.join(pairs[:middle])}:\n{':'.join(pairs[middle:])}"
