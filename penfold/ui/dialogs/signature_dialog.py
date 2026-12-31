"""What a digital signature says, to read and copy: who signed, when, what it allows, and its certificate.

Nothing in it is checked, and the window says so first. It only shows, so it closes with its X, as Properties. Rows
without a value are left out, and so is the certificate, folded until it is asked for, if the signature comes with none
that can be read; the timestamp row says when there is none, as its absence matters. The name of each time says whose
clock it is.

"View Signed File" asks to show the file in which the signature was made; if it cannot be got back, it is greyed out.
"""

from gettext import gettext as _
from gettext import pgettext
from typing import ClassVar

from gi.repository import Adw, GObject, Gtk

from penfold.document.signature_limits import AllowedChanges
from penfold.document.signatures import Certificate, Signature
from penfold.ui.dialogs.properties_dialog import format_date, format_day, property_row
from penfold.ui.sidebar.signatures_view import signature_name
from penfold.ui.signed_document import signed_changes

# Wider than Properties: the names of certificate issuers are long.
CONTENT_WIDTH = 520
# An "i" in a circle: "dialog-information-symbolic" is a light bulb.
NOTICE_ICON = "help-about-symbolic"
ALLOWED_ICON = "object-select-symbolic"
NOT_ALLOWED_ICON = "window-close-symbolic"


class PenfoldSignatureDialog(Adw.PreferencesDialog):
    """Shows what one signature says."""

    __gtype_name__ = "PenfoldSignatureDialog"
    __gsignals__: ClassVar = {"signed-file-requested": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, signature: Signature, *, has_signed_file: bool) -> None:
        """Create the window of a signature; has_signed_file says whether the file it was made in can be shown."""
        super().__init__(title=dialog_title(signature), content_width=CONTENT_WIDTH, search_enabled=False)
        page = Adw.PreferencesPage()
        page.add(_notice())
        signed_by = _group(_("Signed By"), _signature_rows(signature))
        self.signed_file_row = Adw.ButtonRow(title=_("View Signed File"), sensitive=has_signed_file)
        if has_signed_file:
            self.signed_file_row.add_css_class("suggested-action")
        else:
            self.signed_file_row.set_tooltip_text(_("The signed file cannot be recovered"))
        self.signed_file_row.connect("activated", lambda _row: self.emit("signed-file-requested"))
        signed_by.add(self.signed_file_row)
        page.add(signed_by)
        page.add(_allowed_group(signature.allows))
        if signature.certificate is not None:
            page.add(_certificate_group(signature.certificate))
        self.add(page)


def _group(title: str, rows: list[tuple[str, str | None]]) -> Adw.PreferencesGroup:
    """A group of rows, each a name and a value; those without a value are left out."""
    group = Adw.PreferencesGroup(title=title)
    for name, value in rows:
        if value:
            group.add(property_row(name, value))
    return group


def _allowed_group(allowed: AllowedChanges) -> Adw.PreferencesGroup:
    """What the signature lets others do in the document, each with a tick or a cross.

    Without colours: nothing here says that the signature is good or bad.
    """
    # Translators: the changes that a digital signature allows in the document (a list, each with a tick or a cross).
    group = Adw.PreferencesGroup(title=_("Allowed Changes"))
    for name, is_allowed in signed_changes(allowed):
        row = Adw.ActionRow(title=name)
        mark = Gtk.Image(icon_name=ALLOWED_ICON if is_allowed else NOT_ALLOWED_ICON)
        mark.update_property([Gtk.AccessibleProperty.LABEL], [_("Allowed") if is_allowed else _("Not Allowed")])
        row.add_prefix(mark)
        group.add(row)
    return group


def _certificate_group(certificate: Certificate) -> Adw.PreferencesGroup:
    """What the certificate says, folded."""
    details = Adw.ExpanderRow(title=_("Certificate Details"))
    details.add_css_class("folded-group")
    for name, value in _certificate_rows(certificate):
        if value:
            details.add_row(property_row(name, value))
    group = Adw.PreferencesGroup()
    group.add(details)
    return group


def dialog_title(signature: Signature) -> str:
    """The window's title: the signature of whoever says they signed; for one that does not say, its panel name."""
    if not signature.name:
        return signature_name(signature)
    return _("Signature of {name}").format(name=signature.name)


def _notice() -> Adw.PreferencesGroup:
    """The notice on top: it shows what the signature says, unchecked, and what to use to check it.

    It is how the program works, not a suspicion about the document: hence the sign of information, not of warning.
    """
    text = _(
        "The details included in the signature are shown, but whether it is valid is not checked. "
        "To verify it, use a validation tool."
    )
    row = Adw.ActionRow(title=_("Signature not verified"), subtitle=text)
    icon = Gtk.Image(icon_name=NOTICE_ICON, valign=Gtk.Align.CENTER)
    icon.add_css_class("attachment-icon")
    row.add_prefix(icon)
    group = Adw.PreferencesGroup()
    group.add(row)
    return group


def _signature_rows(signature: Signature) -> list[tuple[str, str | None]]:
    """The rows of who signed: names and values (None or empty to leave the row out)."""
    timestamp = signature.timestamp
    if timestamp is None:
        # Translators: the signature carries no timestamp.
        stamped: list[tuple[str, str | None]] = [(_("Timestamp"), pgettext("timestamp", "None"))]
    else:
        stamped = [
            (_("Date and Time According to the Timestamp"), format_date(timestamp.time)),
            (_("Timestamp Issued By"), timestamp.issuer),
        ]
    return [
        (_("Name"), signature.name),
        # Translators: the time a signature says it was made, by the clock of the program (or web service) that made it.
        (_("Date and Time According to the Program It Was Signed With"), format_date(signature.signed_at)),
        *stamped,
        (_("Reason"), signature.reason),
        (_("Location"), signature.location),
    ]


def _certificate_rows(certificate: Certificate) -> list[tuple[str, str | None]]:
    """The rows of the certificate's group."""
    return [
        (_("Holder"), certificate.holder),
        (_("Issued By"), certificate.issuer),
        (_("Valid From"), format_day(certificate.valid_from)),
        (_("Valid Until"), format_day(certificate.valid_until)),
        (_("Serial Number"), certificate.serial_number),
        (_("Certificate Fingerprint (SHA-256)"), in_two_lines(certificate.fingerprint)),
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
