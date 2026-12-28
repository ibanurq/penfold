"""The "Sign Digitally" dialogue: the certificate to sign with, and what the signature lets others change afterwards.

It opens without a certificate, and "Sign" is off until one is chosen, in a page over the options. Only the first
signature of a document can limit its changes: if it has one already, the options are greyed out, and it says why. While
something is being done with what was asked, it waits; closing it, with Cancel or Esc, stops it.
"""

from gettext import gettext as _

from gi.repository import Adw, GObject, Gtk

from penfold import config
from penfold.document.signature_limits import ANNOTATING, FILLING_IN, NOTHING
from penfold.document.signatures import Certificate
from penfold.ui.dialogs.properties_dialog import format_day

OPTIONS = "options"
CERTIFICATES = "certificates"


@Gtk.Template(resource_path=f"{config.RESOURCE_BASE_PATH}/ui/dialogs/sign_dialog.ui")
class PenfoldSignDialog(Adw.Dialog):
    """Asks with what certificate to sign the document, and what may be changed afterwards.

    "file-requested" is emitted to choose a certificate from a file, which show_certificate shows; "sign-requested", to
    sign with it, with the limit chosen.
    """

    __gtype_name__ = "PenfoldSignDialog"
    __gsignals__ = {  # noqa: RUF012 (GObject reads it)
        "file-requested": (GObject.SignalFlags.RUN_LAST, None, ()),
        "sign-requested": (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    navigation: Adw.NavigationView = Gtk.Template.Child()
    options: Adw.PreferencesPage = Gtk.Template.Child()
    sign_button: Gtk.Button = Gtk.Template.Child()
    select_row: Adw.ButtonRow = Gtk.Template.Child()
    certificate_row: Adw.ActionRow = Gtk.Template.Child()
    limits_group: Adw.PreferencesGroup = Gtk.Template.Child()
    no_limit_check: Gtk.CheckButton = Gtk.Template.Child()
    annotating_check: Gtk.CheckButton = Gtk.Template.Child()
    filling_in_check: Gtk.CheckButton = Gtk.Template.Child()
    nothing_check: Gtk.CheckButton = Gtk.Template.Child()
    file_row: Adw.ButtonRow = Gtk.Template.Child()

    def __init__(self, *, may_limit: bool) -> None:
        """Ask it for a document; may_limit says whether it has no signature yet, so that this one may limit changes."""
        super().__init__()
        if not may_limit:
            for check in (self.no_limit_check, self.annotating_check, self.filling_in_check, self.nothing_check):
                row = check.get_ancestor(Adw.ActionRow)
                assert row is not None
                row.set_sensitive(False)
            self.limits_group.set_description(
                _("Only the first signature can limit them, and this document is already signed.")
            )

    @property
    def limit(self) -> int | None:
        """The level of changes chosen, that the signature is to allow (signature_limits.py); None for no limit."""
        for check, level in (
            (self.annotating_check, ANNOTATING),
            (self.filling_in_check, FILLING_IN),
            (self.nothing_check, NOTHING),
        ):
            if check.get_active():
                return level
        return None

    def show_certificate(self, certificate: Certificate | None) -> None:
        """Show the certificate chosen, back in the options; None if there is no longer one."""
        self.select_row.set_visible(certificate is None)
        self.certificate_row.set_visible(certificate is not None)
        self.sign_button.set_sensitive(certificate is not None)
        if certificate is not None:
            self.certificate_row.set_title(certificate.holder)
            self.certificate_row.set_subtitle("\n".join(line for line in _said_of(certificate) if line))
        self.navigation.pop_to_tag(OPTIONS)

    def set_busy(self, busy: bool) -> None:
        """Wait, with everything off but Cancel, while a certificate is opened or the document signed."""
        self.options.set_sensitive(not busy)
        self.file_row.set_sensitive(not busy)
        self.sign_button.set_sensitive(not busy and self.certificate_row.get_visible())

    @Gtk.Template.Callback()
    def _on_cancel_clicked(self, _button: Gtk.Button) -> None:
        self.close()

    @Gtk.Template.Callback()
    def _on_sign_clicked(self, _button: Gtk.Button) -> None:
        self.emit("sign-requested")

    @Gtk.Template.Callback()
    def _on_select_activated(self, _row: Adw.ButtonRow) -> None:
        self.navigation.push_by_tag(CERTIFICATES)

    @Gtk.Template.Callback()
    def _on_change_clicked(self, _button: Gtk.Button) -> None:
        self.navigation.push_by_tag(CERTIFICATES)

    @Gtk.Template.Callback()
    def _on_file_activated(self, _row: Adw.ButtonRow) -> None:
        self.emit("file-requested")


def _said_of(certificate: Certificate) -> tuple[str, str]:
    """Who gave a certificate, and until when it is valid, as far as it says so."""
    day = format_day(certificate.valid_until)
    # Translators: until when a certificate is valid; {date} is a day, such as "March 14, 2028".
    return certificate.authority, _("Valid until {date}").format(date=day) if day else ""
