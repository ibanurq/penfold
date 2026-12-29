"""The "More Servers" page of the "Sign Digitally" dialogue: the servers of timestamps, and adding one.

All are in the same list, with a bin for those the user added. Before adding one, it is asked for a timestamp, to see
that it gives them; if it does not, a line in red says so, and it is not added. Leaving the page meanwhile stops it.
"""

from gettext import gettext as _

from gi.repository import Adw, GObject, Gtk

from penfold import config
from penfold.ui.timestamp_servers import ServerTrial, TimestampServer, TimestampServers


@Gtk.Template(resource_path=f"{config.RESOURCE_BASE_PATH}/ui/dialogs/timestamp_servers_page.ui")
class PenfoldTimestampServersPage(Adw.NavigationPage):
    """The servers, and what adds one.

    "added" is emitted with the TimestampServer added; "removed", with the one removed.
    """

    __gtype_name__ = "PenfoldTimestampServersPage"
    __gsignals__ = {  # noqa: RUF012 (GObject reads it)
        "added": (GObject.SignalFlags.RUN_LAST, None, (object,)),
        "removed": (GObject.SignalFlags.RUN_LAST, None, (object,)),
    }

    servers_group: Adw.PreferencesGroup = Gtk.Template.Child()
    spinner: Adw.Spinner = Gtk.Template.Child()
    name_row: Adw.EntryRow = Gtk.Template.Child()
    address_row: Adw.EntryRow = Gtk.Template.Child()
    add_row: Adw.ButtonRow = Gtk.Template.Child()
    error_label: Gtk.Label = Gtk.Template.Child()

    def __init__(self, servers: TimestampServers) -> None:
        """Show these servers."""
        super().__init__()
        self._servers = servers
        self._trial: ServerTrial | None = None
        added = servers.added
        for server in servers.all:
            self._show(server, can_be_removed=server in added)

    def stop(self) -> None:
        """Stop trying a server, if one is being tried."""
        if self._trial is not None:
            self._trial.cancel()
            self._set_trial(None)

    @property
    def _written(self) -> TimestampServer:
        """The server written."""
        return TimestampServer(self.name_row.get_text().strip(), self.address_row.get_text().strip())

    def _show(self, server: TimestampServer, *, can_be_removed: bool) -> None:
        """Add a server to the list."""
        row = Adw.ActionRow(use_markup=False, subtitle_selectable=True)
        row.set_title(server.name)
        row.set_subtitle(server.url)
        if can_be_removed:
            button = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text=_("Remove"), valign=Gtk.Align.CENTER)
            button.set_css_classes(["flat", "circular"])
            button.update_property([Gtk.AccessibleProperty.LABEL], [_("Remove")])
            button.connect("clicked", lambda _button: self._remove(server, row))
            row.add_suffix(button)
        self.servers_group.add(row)

    def _remove(self, server: TimestampServer, row: Adw.ActionRow) -> None:
        self._servers.remove(server)
        # The focus would be lost with its button.
        self.name_row.grab_focus()
        self.servers_group.remove(row)
        self._show_what_can_be_done()
        self.emit("removed", server)

    def _set_trial(self, trial: ServerTrial | None) -> None:
        """Wait while a server is tried: what is written cannot change meanwhile."""
        self._trial = trial
        self.spinner.set_visible(trial is not None)
        # Not greyed out: one may have the focus, and GTK complains if a box being written in loses it so.
        for row in (self.name_row, self.address_row):
            row.set_editable(trial is None)
        self._show_what_can_be_done()

    def _show_what_can_be_done(self) -> None:
        written = self._written
        is_new = bool(written.name and written.url) and not self._servers.has(written.url)
        self.add_row.set_sensitive(is_new and self._trial is None)

    @Gtk.Template.Callback()
    def _on_changed(self, _row: Adw.EntryRow) -> None:
        self.error_label.set_visible(False)
        self._show_what_can_be_done()

    @Gtk.Template.Callback()
    def _on_entry_activated(self, _row: Adw.EntryRow) -> None:
        if self.add_row.get_sensitive():
            self._try()

    @Gtk.Template.Callback()
    def _on_add_activated(self, _row: Adw.ButtonRow) -> None:
        self._try()

    @Gtk.Template.Callback()
    def _on_hidden(self, _page: Adw.NavigationPage) -> None:
        self.stop()

    def _try(self) -> None:
        """Add the server written, if it gives timestamps."""
        server = self._written

        def finished(does: bool) -> None:
            self._set_trial(None)
            if not does:
                self.error_label.set_visible(True)
                return
            self._servers.add(server)
            self._show(server, can_be_removed=True)
            for row in (self.name_row, self.address_row):
                row.set_text("")
            self.emit("added", server)

        self.error_label.set_visible(False)
        trial = ServerTrial(server, finished)
        self._set_trial(trial)
        trial.start()
