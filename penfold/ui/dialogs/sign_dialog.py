"""The "Sign Digitally" dialogue: the certificate, whether to add a timestamp, and what may be changed afterwards.

It opens without a certificate, and "Sign" is off until one is chosen, in a page over the options
(certificates_page.py). Only the first signature of a document can limit its changes: if it has one already, the options
are greyed out, and it says why.

The timestamp is off at first; the server it is asked of is chosen among those Penfold comes with and those added in
another page (timestamp_servers_page.py), and the last one used is proposed. Without permission to connect (only in the
Flatpak), it is greyed out, and a line says why.

While something is being done with what was asked, it waits, or shows that the timestamp is being asked for; closing it,
with Cancel or Esc, stops it.
"""

from gettext import gettext as _

from gi.repository import Adw, GLib, GObject, Gtk

from penfold import config
from penfold.document.signature_limits import ANNOTATING, FILLING_IN, NOTHING
from penfold.document.signatures import Certificate
from penfold.ui.dialogs.certificates_page import PenfoldCertificatesPage, described
from penfold.ui.dialogs.timestamp_servers_page import PenfoldTimestampServersPage
from penfold.ui.timestamp_servers import TimestampServer, TimestampServers

OPTIONS = "options"
PROGRESS = "progress"
# How often the bar moves while the timestamp is asked for, in milliseconds, and how much of it each time.
PULSE_INTERVAL = 50
PULSE_STEP = 0.03


@Gtk.Template(resource_path=f"{config.RESOURCE_BASE_PATH}/ui/dialogs/sign_dialog.ui")
class PenfoldSignDialog(Adw.Dialog):
    """Asks with what certificate to sign the document, with what timestamp, and what may be changed afterwards.

    A certificate is chosen in its page (certificates), and show_certificate shows it. "sign-requested" is emitted to
    sign with it, with the server and the limit chosen.
    """

    __gtype_name__ = "PenfoldSignDialog"
    __gsignals__ = {  # noqa: RUF012 (GObject reads it)
        "sign-requested": (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    views: Gtk.Stack = Gtk.Template.Child()
    navigation: Adw.NavigationView = Gtk.Template.Child()
    options: Adw.PreferencesPage = Gtk.Template.Child()
    sign_button: Gtk.Button = Gtk.Template.Child()
    select_row: Adw.ButtonRow = Gtk.Template.Child()
    certificate_row: Adw.ActionRow = Gtk.Template.Child()
    stamp_row: Adw.SwitchRow = Gtk.Template.Child()
    server_row: Adw.ComboRow = Gtk.Template.Child()
    permission_note: Gtk.Label = Gtk.Template.Child()
    limits_group: Adw.PreferencesGroup = Gtk.Template.Child()
    no_limit_check: Gtk.CheckButton = Gtk.Template.Child()
    annotating_check: Gtk.CheckButton = Gtk.Template.Child()
    filling_in_check: Gtk.CheckButton = Gtk.Template.Child()
    nothing_check: Gtk.CheckButton = Gtk.Template.Child()
    progress_bar: Gtk.ProgressBar = Gtk.Template.Child()

    def __init__(self, servers: TimestampServers, *, may_limit: bool, may_connect: bool) -> None:
        """Ask it for a document.

        Args:
            servers: those the timestamp can be asked of.
            may_limit: whether the document has no signature yet, so that this one may limit its changes.
            may_connect: whether Penfold may connect to the internet, which the timestamp needs.
        """
        super().__init__()
        self.certificates = PenfoldCertificatesPage()
        self.servers = PenfoldTimestampServersPage(servers)
        for page in (self.certificates, self.servers):
            self.navigation.add(page)
        self._servers = servers
        self._show_servers(servers.proposed)
        self.servers.connect("added", lambda _page, server: self._show_servers(server))
        self.servers.connect("removed", lambda _page, _server: self._show_servers(self._chosen_server))
        self.stamp_row.set_sensitive(may_connect)
        self.permission_note.set_visible(not may_connect)
        self.progress_bar.set_pulse_step(PULSE_STEP)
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

    @property
    def server(self) -> TimestampServer | None:
        """The server to ask for the timestamp; None if the signature goes without one."""
        return self._chosen_server if self.stamp_row.get_active() else None

    def show_certificate(self, certificate: Certificate | None) -> None:
        """Show the certificate chosen, back in the options; None if there is no longer one."""
        self.select_row.set_visible(certificate is None)
        self.certificate_row.set_visible(certificate is not None)
        self.sign_button.set_sensitive(certificate is not None)
        if certificate is not None:
            self.certificate_row.set_title(certificate.holder)
            self.certificate_row.set_subtitle(described(certificate))
        self.certificates.mark(certificate)
        self.navigation.pop_to_tag(OPTIONS)

    def set_busy(self, busy: bool) -> None:
        """Wait, with everything off but Cancel, while a certificate is opened or the document signed."""
        self.options.set_sensitive(not busy)
        self.certificates.choices.set_sensitive(not busy)
        self.sign_button.set_sensitive(not busy and self.certificate_row.get_visible())
        if not busy:
            self.views.set_visible_child_name(OPTIONS)

    def show_progress(self) -> None:
        """Show that the timestamp is being asked for, until set_busy says that it is not."""
        self.views.set_visible_child_name(PROGRESS)
        GLib.timeout_add(PULSE_INTERVAL, self._pulse)

    def _pulse(self) -> bool:
        if self.views.get_visible_child_name() != PROGRESS or self.get_root() is None:
            return GLib.SOURCE_REMOVE
        self.progress_bar.pulse()
        return GLib.SOURCE_CONTINUE

    @property
    def _chosen_server(self) -> TimestampServer:
        """The one chosen in the list, whether it is to be asked or not."""
        return self._listed[self.server_row.get_selected()]

    def _show_servers(self, chosen: TimestampServer) -> None:
        """List the servers there are now, with this one chosen, if it is still there; if not, the first."""
        self._listed = self._servers.all
        self.server_row.set_model(Gtk.StringList.new([server.name for server in self._listed]))
        if chosen in self._listed:
            self.server_row.set_selected(self._listed.index(chosen))

    @Gtk.Template.Callback()
    def _on_cancel_clicked(self, _button: Gtk.Button) -> None:
        self.close()

    @Gtk.Template.Callback()
    def _on_sign_clicked(self, _button: Gtk.Button) -> None:
        self.emit("sign-requested")

    @Gtk.Template.Callback()
    def _on_select_activated(self, _row: Adw.ButtonRow) -> None:
        self.navigation.push(self.certificates)

    @Gtk.Template.Callback()
    def _on_change_clicked(self, _button: Gtk.Button) -> None:
        self.navigation.push(self.certificates)

    @Gtk.Template.Callback()
    def _on_more_servers_clicked(self, _button: Gtk.Button) -> None:
        self.navigation.push(self.servers)
