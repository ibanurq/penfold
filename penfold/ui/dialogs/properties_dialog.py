"""The "Properties" dialogue: what is known about the document, to read and copy, and its information to change.

Rows are grouped as Document, File, Content, History and Security. Document has the title and the author, always, and
the subject and the keywords if the PDF has them, written in place; what was written is applied when the dialogue is
closed, as one edit. Elsewhere a row without a value is left out, and so is a group left empty. Values can be
selected, and dates and sizes follow the language.
"""

import functools
import gettext
import json
from dataclasses import replace
from datetime import datetime
from gettext import gettext as _
from pathlib import Path

from gi.repository import Adw, GLib

from penfold.document.commands.information import ChangeInformation
from penfold.document.document import OpenDocument
from penfold.document.properties import (
    DocumentProperties,
    EditableInformation,
    PdfInformation,
    millimetres,
    paper_size,
)
from penfold.ui.dialogs.add_pages_dialog import size_name
from penfold.ui.document_header import denied_sentences

# The names of languages by their codes, and their translations, from the system's iso-codes (as GNOME's own).
LANGUAGE_CODES = Path("/usr/share/iso-codes/json/iso_639-3.json")
LANGUAGE_DOMAIN = "iso_639-3"
# How long after the dialogue is shown the cursor it gives to the first entry is waited for, in milliseconds.
FIRST_FOCUS_WAIT = 1000
# Narrow, as Preferences; the height follows the rows, up to what the window allows.
CONTENT_WIDTH = 460


class PenfoldPropertiesDialog(Adw.PreferencesDialog):
    """Shows the properties of a document as they are when the dialogue opens; it does not follow later changes.

    Its information can be written only where the document lets its content be changed (not in a signed PDF, nor in one
    whose permissions, respected, do not allow it); elsewhere its entries are grayed out.
    """

    __gtype_name__ = "PenfoldPropertiesDialog"

    def __init__(self, document: OpenDocument) -> None:
        """Create the dialogue with the information to write and the other rows that have a value."""
        super().__init__(title=_("Properties"), content_width=CONTENT_WIDTH, search_enabled=False)
        self._document = document
        properties = document.properties()
        page = Adw.PreferencesPage()
        self.document_group = _InformationGroup(properties.information, editable=document.permissions.modify)
        page.add(self.document_group.group)
        for title, rows in _groups(properties):
            shown = [(name, value) for name, value in rows if value]
            if not shown:
                continue
            group = Adw.PreferencesGroup(title=title)
            for name, value in shown:
                group.add(property_row(name, value))
            page.add(group)
        self.add(page)
        # Nothing has the cursor at first, so nothing is typed over by mistake. Presenting the dialogue gives it to the
        # first entry a moment later: it is taken back then, and only then (and not after a while, in case it is not).
        self._first_focus = self.connect("notify::focus-widget", self._on_first_focus)
        self.connect("map", lambda _dialog: GLib.timeout_add(FIRST_FOCUS_WAIT, self._stop_waiting_for_focus))
        self.connect("closed", self._on_closed)

    def _on_first_focus(self, _dialog: Adw.Dialog, _spec: object) -> None:
        """Take the cursor given on presenting, and the selection of its text, once it is given."""
        self._stop_waiting_for_focus()
        GLib.idle_add(self._leave_unfocused)

    def _stop_waiting_for_focus(self) -> bool:
        """No longer take the cursor away: from now on, it is the reader's."""
        if self._first_focus:
            self.disconnect(self._first_focus)
            self._first_focus = 0
        return GLib.SOURCE_REMOVE

    def _leave_unfocused(self) -> bool:
        """Take the cursor from the entry that has it, and the selection of its text."""
        self.set_focus(None)
        self.document_group.select_nothing()
        return GLib.SOURCE_REMOVE

    def _on_closed(self, _dialog: Adw.Dialog) -> None:
        """Make what was written an edit of the document, if it changes anything."""
        chosen = self.document_group.chosen()
        if chosen != self._document.information.editable:
            self._document.execute(ChangeInformation(self._document, chosen))


class _InformationGroup:
    """The Document group: the title and the author, and the subject and the keywords the PDF has, to write in place."""

    def __init__(self, information: PdfInformation, *, editable: bool) -> None:
        """Make the entries with the information as it is now; grayed out if it may not be changed."""
        self._information = information.editable
        self._editable = editable
        self.group = Adw.PreferencesGroup(title=_("Document"))
        self._entries: dict[str, Adw.EntryRow] = {}
        for name, title, shown in (
            ("title", _("Title"), True),
            ("author", _("Author"), True),
            # Not offered to be filled in; but what the PDF has is shown, and can be corrected.
            ("subject", _("Subject"), information.subject is not None),
            ("keywords", _("Keywords"), information.keywords is not None),
        ):
            if shown:
                entry = Adw.EntryRow(title=title, text=getattr(information, name) or "", sensitive=editable)
                self._entries[name] = entry
                self.group.add(entry)

    def select_nothing(self) -> None:
        """Leave no text selected in the entries."""
        for entry in self._entries.values():
            entry.select_region(0, 0)

    def chosen(self) -> EditableInformation:
        """The information as written: without the spaces around it, and None for what is left empty."""
        if not self._editable:
            return self._information
        written = {name: entry.get_text().strip() or None for name, entry in self._entries.items()}
        return replace(self._information, **written)


def _groups(properties: DocumentProperties) -> list[tuple[str, list[tuple[str, str | None]]]]:
    """Each group's title and its rows, as a name and a value (None or empty to leave the row out)."""
    information = properties.information
    file = properties.file
    return [
        (
            _("File"),
            [
                (_("Name"), None if file is None else file.name),
                (_("Folder"), None if file is None else str(file.absolute().parent)),
                (_("Size"), None if properties.file_size is None else GLib.format_size(properties.file_size)),
            ],
        ),
        (
            _("Content"),
            [
                (_("Pages"), str(properties.page_count)),
                (_("Page Size"), describe_page_size(properties.page_size) if properties.page_count else None),
                (_("PDF Version"), properties.pdf_version),
                ("PDF/A", properties.pdf_a),
                (_("Language"), None if properties.language is None else language_name(properties.language)),
            ],
        ),
        (
            _("History"),
            [
                (_("Created"), format_date(information.created)),
                (_("Modified"), format_date(information.modified)),
                (_("Creator"), information.creator),
                (_("Producer"), information.producer),
            ],
        ),
        (
            _("Security"),
            [
                (_("Password"), _("Yes") if properties.has_password else _("No")),
                (_("Permissions"), "\n".join(denied_sentences(properties.denied)) or _("Unrestricted")),
            ],
        ),
    ]


def property_row(name: str, value: str) -> Adw.ActionRow:
    """A row that shows a value under its name, both as plain text, and lets the value be selected."""
    row = Adw.ActionRow(title=name, subtitle=value, use_markup=False, subtitle_selectable=True)
    # The value stands out and the name is the small text above it, as in GNOME's own property rows.
    row.add_css_class("property")
    return row


def describe_page_size(size: tuple[float, float] | None) -> str:
    """A page size as shown, such as "A4, 210 × 297 mm"; "Various" if the pages are not all the same size."""  # noqa: RUF002
    if size is None:
        return _("Various")
    width, height = size
    # The real multiplication sign, as GNOME writes sizes.
    measured = _("{width} × {height} mm").format(  # noqa: RUF001
        width=round(millimetres(width)), height=round(millimetres(height))
    )
    paper = paper_size(size)
    if paper is None:
        return measured
    return _("{paper}, {size}").format(paper=size_name(paper), size=measured)


def format_date(date: datetime | None) -> str | None:
    """A date and time in the language's format, in the local time zone; None without a date."""
    if date is None:
        return None
    shown = GLib.DateTime.new_from_unix_local(int(date.timestamp()))
    if shown is None:
        return None
    # Translators: how a date and time is written (GLib's format, such as "November 5, 2023, 12:00").
    return shown.format(_("%B %-d, %Y, %H:%M"))


def format_day(date: datetime | None) -> str | None:
    """A day in the language's format, in the local time zone; None without a date."""
    if date is None:
        return None
    shown = GLib.DateTime.new_from_unix_local(int(date.timestamp()))
    if shown is None:
        return None
    # Translators: how a day is written (GLib's format, such as "November 5, 2023").
    return shown.format(_("%B %-d, %Y"))


def language_name(tag: str) -> str:
    """The name of the language of a language tag ("es-ES": "Spanish"), in the interface's language; else the tag."""
    code = tag.replace("_", "-").split("-")[0].lower()
    name = _language_names().get(code)
    if name is None:
        return tag
    return gettext.dgettext(LANGUAGE_DOMAIN, name)


@functools.cache
def _language_names() -> dict[str, str]:
    """The English names of the languages, by their two- and three-letter codes; none if iso-codes is missing."""
    try:
        languages = json.loads(LANGUAGE_CODES.read_text(encoding="utf-8"))["639-3"]
    except (OSError, ValueError, KeyError):
        return {}
    names = {}
    for language in languages:
        for key in ("alpha_3", "alpha_2"):
            if key in language:
                names[language[key]] = language["name"]
    return names
