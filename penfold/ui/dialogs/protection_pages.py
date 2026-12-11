"""The protection blocks of "Protection and Initial View": the opening password, and the permissions with theirs.

Each block shows the document's protection and tells the dialogue whenever something is changed in it; the dialogue
puts the two together. A password is typed twice, and the dialogue cannot apply while the two do not match.
"""

from collections.abc import Callable
from dataclasses import replace
from gettext import gettext as _

from gi.repository import Adw, Gtk

from penfold.document.protection import Allowed, Protection


def permission_titles() -> dict[str, str]:
    """The name of each permission, by its field in Allowed, as the switches and the summary show it."""
    return {
        "print": _("Print"),
        "print_high_quality": _("Print in High Quality"),
        "modify": _("Modify Content"),
        "copy": _("Copy or Extract Text and Images"),
        "annotate": _("Annotate"),
        "fill_forms": _("Fill In Forms"),
        "assemble": _("Assemble Pages"),
    }


def permission_explanations() -> dict[str, str]:
    """What each permission allows, by its field in Allowed, under its switch; printing needs none."""
    return {
        "modify": _(
            "Change the content of the pages (text, images, drawings) and what belongs to the whole document, such as "
            "its initial view or its attached files (those not on a page)."
        ),
        "copy": _(
            "Select text to copy it and paste it elsewhere, or take the images out of the document. It does not "
            "affect accessibility: screen readers can always read it."
        ),
        "annotate": _(
            "Add and change annotations (comments, underlines, drawings, stamps, attachments on pages…) and fill in "
            "forms. If “Modify Content” is also allowed, it also allows creating or changing form fields."
        ),
        "fill_forms": _("Fill in the fields of a form that already exists. If “Annotate” is allowed, it is included."),
        "assemble": _("Insert, rotate and delete pages, as well as create and change bookmarks."),
    }


class OpeningPasswordPage(Adw.PreferencesPage):
    """The Opening Password block: whether the PDF asks for a password to be opened, and which."""

    def __init__(self, protection: Protection, changed: Callable[[], None]) -> None:
        """Show the opening password of a protection; changed is called on every change.

        An opening password Penfold does not know shows the switch on and the boxes empty.
        """
        super().__init__()
        self._changed = changed
        group = Adw.PreferencesGroup(
            description=_(
                "Officially called “user password”. It is the one asked for to open the document, although the "
                "permissions password, if there is one, also opens it. This password does not allow changing the "
                "access permissions if there is a permissions password."
            )
        )
        self.require_row = Adw.SwitchRow(title=_("Require Password to Open"), active=protection.has_opening_password)
        self.password_row, self.repeat_row = _password_rows(protection.opening_password or "")
        self.mismatch = _caption(_("The passwords do not match"), "error")
        for widget in (self.require_row, self.password_row, self.repeat_row, self.mismatch):
            group.add(widget)
        self.add(group)
        self._update()
        self.require_row.connect("notify::active", lambda _row, _spec: self._on_changed())
        for row in (self.password_row, self.repeat_row):
            row.connect("changed", lambda _row: self._on_changed())

    def take(self, protection: Protection) -> None:
        """Show the opening password of another protection (a preset loaded), as a change made here."""
        self.require_row.set_active(protection.has_opening_password)
        for row in (self.password_row, self.repeat_row):
            row.set_text(protection.opening_password or "")

    @property
    def opening_password(self) -> str | None:
        """The password chosen: empty for none, None when the switch is on and the box is empty."""
        if not self.require_row.get_active():
            return ""
        return self.password_row.get_text() or None

    @property
    def is_valid(self) -> bool:
        """Whether the password and its repetition match (or none is asked)."""
        return not self.require_row.get_active() or self.password_row.get_text() == self.repeat_row.get_text()

    def _on_changed(self) -> None:
        self._update()
        self._changed()

    def _update(self) -> None:
        required = self.require_row.get_active()
        self.password_row.set_sensitive(required)
        self.repeat_row.set_sensitive(required)
        self.mismatch.set_visible(not self.is_valid)


class PermissionsPage(Adw.PreferencesPage):
    """The Access Permissions block: the permissions password and what is allowed without it, a switch each."""

    def __init__(self, protection: Protection, changed: Callable[[], None]) -> None:
        """Show the permissions of a protection; changed is called on every change.

        A permissions password Penfold does not know shows the boxes empty.
        """
        super().__init__()
        self._changed = changed
        self._opening_password: str | None = None
        # A password it has but Penfold does not know (until unlocked) is not shown, yet it is there.
        self._unknown = protection.permissions_password is None
        self.allowed = protection.allowed
        password_group = Adw.PreferencesGroup(
            title=_("Permissions Password"),
            description=_(
                "Officially called “owner password”. It gives full control over the document: it is needed to change "
                "the permissions. If the document has an opening password, the permissions password also opens it."
            ),
        )
        self.password_row, self.repeat_row = _password_rows(protection.permissions_password or "")
        self.without_password = _caption(
            _("Without a permissions password, whoever opens the document will have every permission.")
        )
        self.same_as_opening = _caption(
            _("It is the same as the opening password: whoever opens the document will have every permission."),
            "warning",
        )
        self.mismatch = _caption(_("The passwords do not match"), "error")
        for widget in (
            self.password_row,
            self.repeat_row,
            self.without_password,
            self.same_as_opening,
            self.mismatch,
        ):
            password_group.add(widget)
        self.allowed_group = Adw.PreferencesGroup(
            title=_("Allowed"),
            description=_(
                "It is up to the program that opens the document whether to respect them. They are the permissions "
                "of the standard, some with a simpler name."
            ),
        )
        self.switches = self._switches()
        self.add(password_group)
        self.add(self.allowed_group)
        self.update()
        for row in (self.password_row, self.repeat_row):
            row.connect("changed", lambda _row: self._on_changed())
        for name, switch in self.switches.items():
            switch.connect("notify::active", self._on_switched, name)

    def _switches(self) -> dict[str, Adw.SwitchRow]:
        """A switch for each permission, in the order of Allowed, saying what it allows and showing it in the end."""
        effective = self.allowed.effective
        explanations = permission_explanations()
        switches = {}
        for name, title in permission_titles().items():
            switch = Adw.SwitchRow(title=title, subtitle=explanations.get(name, ""), active=getattr(effective, name))
            self.allowed_group.add(switch)
            switches[name] = switch
        return switches

    @property
    def permissions_password(self) -> str:
        """The password chosen, empty for none."""
        return self.password_row.get_text()

    @property
    def is_valid(self) -> bool:
        """Whether the password and its repetition match."""
        return self.password_row.get_text() == self.repeat_row.get_text()

    def take(self, protection: Protection) -> None:
        """Show the permissions of another protection (a preset loaded), as a change made here."""
        self._unknown = protection.permissions_password is None
        for row in (self.password_row, self.repeat_row):
            row.set_text(protection.permissions_password or "")
        effective = protection.allowed.effective
        for name, switch in self.switches.items():
            switch.set_active(getattr(effective, name))
        self.allowed = protection.allowed
        self._on_changed()

    def show_password(self, password: str) -> None:
        """Show a permissions password learnt after the block was made (unlocking)."""
        self._unknown = False
        self.password_row.set_text(password)
        self.repeat_row.set_text(password)

    def follow_opening_password(self, password: str | None) -> None:
        """Know the opening password chosen, to warn when both are the same."""
        self._opening_password = password
        self.update()

    def _on_changed(self) -> None:
        self.update()
        self._changed()

    def _on_switched(self, switch: Adw.SwitchRow, _spec: object, name: str) -> None:
        self.allowed = replace(self.allowed, **{name: switch.get_active()})
        if name == "annotate" and switch.get_active():
            # Annotating includes filling in forms: its switch shows it on.
            self.switches["fill_forms"].set_active(True)
        self._on_changed()

    def update(self) -> None:
        """Show the notes that apply now, and grey out what does not count."""
        password = self.password_row.get_text()
        has_password = bool(password) or self._unknown
        self.without_password.set_visible(not has_password)
        self.same_as_opening.set_visible(bool(password) and password == self._opening_password)
        self.mismatch.set_visible(not self.is_valid)
        # Without a permissions password the permissions protect nothing.
        self.allowed_group.set_sensitive(has_password)
        self.switches["print_high_quality"].set_sensitive(self.allowed.print)
        # Annotating includes filling in forms.
        self.switches["fill_forms"].set_sensitive(not self.allowed.annotate)


def allowed_names(allowed: Allowed) -> tuple[list[str], list[str]]:
    """The names of what is allowed and of what is denied in the end, in the order of the switches."""
    titles = permission_titles()
    return [titles[name] for name in allowed.allowed], [titles[name] for name in allowed.denied]


def _password_rows(password: str) -> tuple[Adw.PasswordEntryRow, Adw.PasswordEntryRow]:
    """The box for a password and the one to repeat it, both with it."""
    rows = (Adw.PasswordEntryRow(title=_("Password")), Adw.PasswordEntryRow(title=_("Repeat Password")))
    for row in rows:
        row.set_text(password)
    return rows


def _caption(text: str, style: str = "dim-label") -> Gtk.Label:
    """A short note under the rows of a group: dimmed, or in the colour of a warning or an error."""
    return Gtk.Label(label=text, wrap=True, xalign=0, margin_top=12, css_classes=[style, "caption"])
