"""Document properties: what is read from the PDF and how the Properties dialogue shows it."""

import gettext
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf
import pytest
from gi.repository import Adw, Gio, Gtk

from penfold.document.commands.pages import RotatePages
from penfold.document.document import OpenDocument, PdfToMerge
from penfold.document.pages import PaperSize
from penfold.document.properties import common_size, paper_size, pdf_date
from penfold.document.saving import save
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import (
    USER_PASSWORD,
    declare_pdf_a,
    make_pdf,
    make_pdf_with_password,
    make_pdf_with_permissions,
    make_signed_pdf,
)
from tests.test_document_information import BROKEN_WAYS, with_broken_metadata
from tests.test_document_window import action_enabled, open_and_wait, window

if TYPE_CHECKING:
    from penfold.ui.dialogs.properties_dialog import PenfoldPropertiesDialog
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]

A4 = PaperSize.A4.value
A5 = PaperSize.A5.value


@pytest.fixture
def described_pdf(tmp_path: Path) -> Path:
    """A PDF of three A4 pages with every kind of document information."""
    path = make_pdf(tmp_path / "report.pdf", title="Annual Report")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.docinfo["/Author"] = "Ana Pérez"
        pdf.docinfo["/Subject"] = "  "
        pdf.docinfo["/Keywords"] = "budget, 2026"
        pdf.docinfo["/Creator"] = "Writer"
        pdf.docinfo["/Producer"] = "Some PDF library"
        pdf.docinfo["/CreationDate"] = "D:20261105120000Z"
        pdf.docinfo["/ModDate"] = "not a date"
        pdf.save(path, min_version="1.7")
    return path


def test_reads_the_document_information(described_pdf: Path) -> None:
    properties = OpenDocument.open(described_pdf).properties()
    information = properties.information
    assert (information.title, information.author, information.keywords) == (
        "Annual Report",
        "Ana Pérez",
        "budget, 2026",
    )
    assert information.subject is None  # Only spaces.
    assert (information.creator, information.producer) == ("Writer", "Some PDF library")
    assert information.created == datetime(2026, 11, 5, 12, tzinfo=UTC)
    assert information.modified is None  # Not a valid date.
    assert properties.pdf_version == "1.7"


def test_reads_the_file_and_the_pages(described_pdf: Path) -> None:
    properties = OpenDocument.open(described_pdf).properties()
    assert properties.file == described_pdf
    assert properties.file_size == described_pdf.stat().st_size
    assert properties.page_count == 3
    assert properties.page_size == pytest.approx(A4, abs=1)  # The sample's A4 is rounded to whole points.
    assert not properties.has_password
    assert properties.denied == []


def test_the_pages_are_described_as_they_are_now(described_pdf: Path) -> None:
    document = OpenDocument.open(described_pdf)
    document.execute(RotatePages(document, [0, 1, 2], 90))
    assert document.properties().page_size == pytest.approx(A4[::-1], abs=1)
    document.undo()
    document.execute(RotatePages(document, [0], 90))
    assert document.properties().page_size is None  # One lies, the others stand.


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("D:20261118155021+01'00'", datetime(2026, 11, 18, 15, 50, 21, tzinfo=timezone(timedelta(hours=1)))),
        ("D:20261118155021+01'00", datetime(2026, 11, 18, 15, 50, 21, tzinfo=timezone(timedelta(hours=1)))),
        ("D:202611181550-05'30'", datetime(2026, 11, 18, 15, 50, tzinfo=timezone(-timedelta(hours=5, minutes=30)))),
        ("D:20261118Z", datetime(2026, 11, 18, tzinfo=UTC)),
        ("D:2026", datetime(2026, 1, 1)),
        ("20261118", datetime(2026, 11, 18)),
        ("D:20261318", None),
        ("D:20261118155021+24'00'", None),  # No time zone is a day or more off UTC.
        ("yesterday", None),
    ],
)
def test_pdf_dates_may_leave_out_everything_after_the_year(text: str, expected: datetime | None) -> None:
    assert pdf_date(text) == expected


def test_pages_of_different_sizes_have_no_common_size() -> None:
    assert common_size([A4, (A4[0] + 0.5, A4[1])]) == A4
    assert common_size([A4, A5]) is None
    assert common_size([]) is None


@pytest.mark.parametrize(
    ("size", "expected"),
    [(A4, PaperSize.A4), (A4[::-1], PaperSize.A4), ((612.4, 791.8), PaperSize.LETTER), ((500.0, 700.0), None)],
)
def test_known_papers_are_named_upright_or_lying(size: tuple[float, float], expected: PaperSize | None) -> None:
    assert paper_size(size) is expected


def test_security_says_whether_it_has_a_password_and_what_it_denies(tmp_path: Path) -> None:
    protected = OpenDocument.open(make_pdf_with_password(tmp_path / "secret.pdf", "print_highres"), USER_PASSWORD)
    assert protected.properties().has_password
    restricted = OpenDocument.open(make_pdf_with_permissions(tmp_path / "locked.pdf", "print_lowres", "extract"))
    properties = restricted.properties()
    assert not properties.has_password
    assert properties.denied == ["fill_forms", "annotate", "assemble", "modify"]


@pytest.mark.usefixtures("application")
def test_the_permissions_denied_are_named_as_in_the_protection_window() -> None:
    from penfold.ui.dialogs.properties_dialog import denied_list

    listed = denied_list(["print", "fill_forms", "modify"])
    assert listed == "Does not allow:\n• Print\n• Modify Content\n• Fill In Forms"
    assert denied_list([]) == "Unrestricted"


def test_a_merged_document_has_no_file_information_or_version(described_pdf: Path, tmp_path: Path) -> None:
    merged = OpenDocument.merge(
        [PdfToMerge(described_pdf)],
        tmp_path / "merged.pdf",
        bookmark_per_file=False,
        keep_bookmarks=False,
        respect_permissions=True,
    )
    properties = merged.properties()
    assert properties.information.title is None
    assert (properties.file, properties.file_size, properties.pdf_version) == (None, None, None)
    assert properties.page_count == 3


@pytest.mark.usefixtures("application")
def test_page_sizes_and_dates_are_written_for_people() -> None:
    from penfold.ui.dialogs.properties_dialog import describe_page_size, format_date

    assert describe_page_size(A4) == "A4, 210 × 297 mm"  # noqa: RUF001
    assert describe_page_size(PaperSize.LETTER.value[::-1]) == "Letter, 279 × 216 mm"  # noqa: RUF001
    assert describe_page_size((500.0, 700.0)) == "176 × 247 mm"  # noqa: RUF001
    assert describe_page_size(None) == "Various"
    assert format_date(None) is None
    written = format_date(datetime(2026, 11, 5, 12, tzinfo=UTC))
    assert written is not None
    assert "2026" in written


@pytest.mark.usefixtures("application")
@pytest.mark.parametrize(("zone", "first_time", "last_time"), [("CET-1", "01:00", "23:59"), ("EST5", "00:00", "18:59")])
def test_dates_that_cannot_be_in_the_local_time_zone_are_written_as_they_are(
    time_zone: Callable[[str], None], zone: str, first_time: str, last_time: str
) -> None:
    """The first moment of the year 1 is in the year 0 west of UTC, the last of 9999 in 10000 east: out of GLib's."""
    from penfold.ui.dialogs.properties_dialog import format_date, format_day

    time_zone(zone)
    first, last = datetime(1, 1, 1, tzinfo=UTC), datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC)
    assert (format_date(first) or "").endswith(f"1, 1, {first_time}")
    assert (format_date(last) or "").endswith(f"31, 9999, {last_time}")
    assert (format_day(first) or "").endswith("1, 1")
    assert (format_day(last) or "").endswith("31, 9999")


def descendants(widget: Gtk.Widget) -> list[Gtk.Widget]:
    """A widget and all the widgets inside it, each before its children."""
    found = [widget]
    child = widget.get_first_child()
    while child is not None:
        found.extend(descendants(child))
        child = child.get_next_sibling()
    return found


def property_rows(dialog: Adw.PreferencesDialog) -> dict[str, dict[str, str]]:
    """The rows of a dialogue, as name and value, by the title of their group, or of the row they are folded in."""
    groups: dict[str, dict[str, str]] = {}
    for group in descendants(dialog):
        if isinstance(group, Adw.PreferencesGroup):
            rows = [row for row in descendants(group) if isinstance(row, Adw.ActionRow)]
            groups[group.get_title()] = {row.get_title(): row.get_subtitle() or "" for row in rows}
        elif isinstance(group, Adw.ExpanderRow):
            # Its own title is a row inside it too.
            rows = [row for row in descendants(group) if isinstance(row, Adw.ActionRow)]
            title = group.get_title()
            groups[title] = {row.get_title(): row.get_subtitle() or "" for row in rows if row.get_title() != title}
    return groups


def test_properties_is_the_last_item_of_the_document_menu(window: "PenfoldWindow") -> None:
    [button] = [
        widget
        for widget in descendants(window.document_header)
        if isinstance(widget, Gtk.MenuButton) and widget.get_icon_name() == "view-more-symbolic"
    ]
    menu = button.get_menu_model()
    assert menu is not None
    last = menu.get_item_link(menu.get_n_items() - 1, Gio.MENU_LINK_SECTION)
    assert last is not None
    action = last.get_item_attribute_value(last.get_n_items() - 1, "action")
    assert action is not None
    assert action.get_string() == "win.properties"


def test_the_dialogue_shows_only_the_rows_with_a_value(window: "PenfoldWindow", described_pdf: Path) -> None:
    from penfold.ui.dialogs.properties_dialog import PenfoldPropertiesDialog

    assert not action_enabled(window, "properties")  # Without a document.
    assert open_and_wait(window, described_pdf)
    window.activate_action("win.properties", None)
    process_pending_events()
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldPropertiesDialog)
    rows = property_rows(dialog)
    assert rows["Document"] == {}  # Its rows are entries.
    assert rows["File"]["Name"] == "report.pdf"
    assert rows["File"]["Folder"] == str(described_pdf.parent)
    assert rows["Content"] == {  # The fonts' row has its count apart.
        "Pages": "3",
        "Page Size": "A4, 210 × 297 mm",  # noqa: RUF001
        "PDF Version": "1.7",
        "Fonts": "",
    }
    assert set(rows["History"]) == {"Created", "Creator", "Producer"}
    assert rows["Security"] == {"Password": "No", "Permissions": "Unrestricted"}
    dialog.force_close()


def information_entries(dialog: Adw.PreferencesDialog) -> dict[str, Adw.EntryRow]:
    """The entries of the information of a dialogue, by their title."""
    return {row.get_title(): row for row in descendants(dialog) if isinstance(row, Adw.EntryRow)}


def open_properties(window: "PenfoldWindow", path: Path) -> "PenfoldPropertiesDialog":
    """Open a PDF in a window and its Properties."""
    from penfold.ui.dialogs.properties_dialog import PenfoldPropertiesDialog

    assert open_and_wait(window, path)
    window.activate_action("win.properties", None)
    process_pending_events()
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldPropertiesDialog)
    return dialog


def test_the_information_is_always_written_in_place(window: "PenfoldWindow", tmp_path: Path) -> None:
    dialog = open_properties(window, make_pdf(tmp_path / "plain.pdf"))
    entries = information_entries(dialog)
    assert [(title, entry.get_text()) for title, entry in entries.items()] == [
        ("Title", ""),
        ("Author", ""),
        ("Subject", ""),
        ("Keywords", ""),
    ]
    assert all(entry.get_sensitive() for entry in entries.values())
    assert dialog.get_focus() is None  # Nothing is typed over by mistake.
    assert not any(Gtk.Editable.get_selection_bounds(entry) for entry in entries.values())  # Nor selected.
    dialog.force_close()


def test_the_entries_show_what_the_pdf_has(window: "PenfoldWindow", described_pdf: Path) -> None:
    dialog = open_properties(window, described_pdf)
    entries = information_entries(dialog)
    assert {title: entry.get_text() for title, entry in entries.items()} == {
        "Title": "Annual Report",
        "Author": "Ana Pérez",
        "Subject": "",  # Only spaces.
        "Keywords": "budget, 2026",
    }
    dialog.force_close()


def test_a_subject_and_keywords_can_be_added_to_a_pdf_without_them(window: "PenfoldWindow", tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "plain.pdf", title="Annual Report")
    dialog = open_properties(window, path)
    entries = information_entries(dialog)
    entries["Subject"].set_text("Money")
    entries["Keywords"].set_text("budget; 2026")  # Written as they are.
    dialog.close()
    process_pending_events()
    document = window.document
    assert document is not None
    assert (document.information.subject, document.information.keywords) == ("Money", "budget; 2026")
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    with pikepdf.open(target) as pdf:
        assert (str(pdf.docinfo["/Subject"]), str(pdf.docinfo["/Keywords"])) == ("Money", "budget; 2026")


def test_the_dialogue_opens_with_the_first_and_the_last_moments_there_are(
    window: "PenfoldWindow", tmp_path: Path, time_zone: Callable[[str], None]
) -> None:
    """As some programs write "no date", without a time zone: in local time, they are in the years 0 and 10000 there."""
    time_zone("CET-1")
    path = make_pdf(tmp_path / "dates.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.docinfo["/CreationDate"] = "D:00010101000000"
        pdf.docinfo["/ModDate"] = "D:99991231235959"
        pdf.save(path)
    dialog = open_properties(window, path)
    history = property_rows(dialog)["History"]
    assert history["Created"].endswith("1, 1, 00:00")
    assert history["Modified"].endswith("31, 9999, 23:59")
    dialog.force_close()


def test_what_was_written_is_applied_on_closing_as_one_edit(window: "PenfoldWindow", described_pdf: Path) -> None:
    from penfold.ui.dialogs.properties_dialog import PenfoldPropertiesDialog

    dialog = open_properties(window, described_pdf)
    entries = information_entries(dialog)
    entries["Title"].set_text("  Report 2026 ")
    entries["Keywords"].set_text("")
    document = window.document
    assert document is not None
    assert document.title == "Annual Report"  # Not while it is written.
    dialog.close()
    process_pending_events()
    assert (document.title, document.information.author, document.information.keywords) == (
        "Report 2026",
        "Ana Pérez",
        None,
    )
    assert window.document_header.title_widget.get_title() == "• Report 2026"
    window.activate_action("win.properties", None)
    process_pending_events()
    again = window.get_visible_dialog()
    assert isinstance(again, PenfoldPropertiesDialog)
    assert information_entries(again)["Keywords"].get_text() == ""  # Emptied, but still offered.
    again.force_close()
    document.undo()
    assert (document.title, document.information.keywords) == ("Annual Report", "budget, 2026")
    assert not document.can_undo


def test_closing_without_changes_makes_no_edit(window: "PenfoldWindow", described_pdf: Path) -> None:
    dialog = open_properties(window, described_pdf)
    dialog.close()
    process_pending_events()
    assert window.document is not None
    assert not window.document.can_undo


@pytest.mark.parametrize("signed", [False, True])
def test_grayed_out_where_the_content_may_not_be_changed(
    window: "PenfoldWindow", tmp_path: Path, *, signed: bool
) -> None:
    path = (
        make_signed_pdf(tmp_path / "signed.pdf")
        if signed
        else make_pdf_with_permissions(tmp_path / "locked.pdf", "print_lowres", "extract")
    )
    dialog = open_properties(window, path)
    entries = information_entries(dialog)
    assert entries
    assert not any(entry.get_sensitive() for entry in entries.values())
    dialog.close()
    process_pending_events()
    assert window.document is not None
    assert not window.document.can_undo


def declaring(
    path: Path, *, part: str | None = None, conformance: str | None = None, language: str | None = None
) -> Path:
    """Make a PDF declare a PDF/A conformance in its XMP metadata, a language (/Lang), or both."""
    if part is not None:
        declare_pdf_a(path, part, conformance)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        if language is not None:
            pdf.Root.Lang = pikepdf.String(language)
        pdf.save(path)
    return path


def test_reads_the_pdf_a_conformance_and_the_language_declared(tmp_path: Path) -> None:
    path = declaring(make_pdf(tmp_path / "archive.pdf"), part="2", conformance="B", language=" es-ES ")
    with pikepdf.open(path) as pdf:
        metadata = pdf.Root.Metadata.read_bytes()
    document = OpenDocument.open(path)
    properties = document.properties()
    assert (properties.pdf_a, properties.language) == ("PDF/A-2b", "es-ES")
    assert document.sources.pdf(0).Root.Metadata.read_bytes() == metadata  # Only read.
    assert OpenDocument.open(declaring(make_pdf(tmp_path / "pdf-a-4.pdf"), part="4")).properties().pdf_a == "PDF/A-4"
    plain = OpenDocument.open(make_pdf(tmp_path / "plain.pdf")).properties()
    assert (plain.pdf_a, plain.language) == (None, None)


@pytest.mark.parametrize("way", BROKEN_WAYS)
def test_metadata_that_cannot_be_read_declares_no_pdf_a(tmp_path: Path, way: str) -> None:
    path = with_broken_metadata(make_pdf(tmp_path / "broken.pdf"), way)
    assert OpenDocument.open(path).properties().pdf_a is None


@pytest.mark.usefixtures("application", "penfold_translations")
@pytest.mark.parametrize(
    ("language", "tag", "expected"),
    [
        ("en", "es-ES", "Spanish"),
        ("en", "EU", "Basque"),
        ("en", "deu", "German"),
        ("en", "xx-YY", "xx-YY"),
        ("es", "es_MX", "Español"),
        ("es", "en", "Inglés"),
        ("es", "gl", "Gallego"),  # Penfold's own name: iso-codes has it untranslated
        ("en", "el", "Greek"),  # and not "Modern Greek (1453-)"
        ("es", "haw", "Hawaiano"),  # not one Penfold recognizes: iso-codes
    ],
)
def test_languages_are_named_in_the_language_of_the_interface(
    monkeypatch: pytest.MonkeyPatch, language: str, tag: str, expected: str
) -> None:
    from penfold.ui.languages import language_name

    monkeypatch.setenv("LANGUAGE", language)
    assert language_name(tag) == expected


def test_the_names_of_languages_are_translated_where_the_system_has_their_translations() -> None:
    """Not where Python looks by itself: on Windows, iso-codes comes with Penfold."""
    from penfold.system.localization import language_translations
    from penfold.ui.languages import LANGUAGE_DOMAIN, language_name

    language_name("haw")
    assert gettext.bindtextdomain(LANGUAGE_DOMAIN) == str(language_translations())


def test_the_dialogue_shows_pdf_a_and_the_language(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LANGUAGE", "en")
    path = declaring(make_pdf(tmp_path / "archive.pdf"), part="1", conformance="a", language="ca")
    dialog = open_properties(window, path)
    content = property_rows(dialog)["Content"]
    assert (content["PDF Version"], content["PDF/A"], content["Language"]) == ("1.3", "PDF/A-1a", "Catalan")
    dialog.force_close()


def test_the_fonts_are_counted_and_listed(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.ui.dialogs.properties_dialog import PenfoldPropertiesDialog

    path = make_pdf(tmp_path / "fonts.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        fonts = {
            f"/F{number}": pdf.make_indirect(
                pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name(name))
            )
            for number, name in enumerate(("/Times-Roman", "/Helvetica"))
        }
        pdf.pages[0].obj.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(fonts))
        pdf.save(path)
    dialog = open_properties(window, path)
    assert isinstance(dialog, PenfoldPropertiesDialog)
    row = dialog.fonts_row
    wait_until(lambda: row.fonts is not None)
    process_pending_events()
    assert (row.get_title(), row.count_label.get_label(), row.get_activatable()) == ("Fonts", "2", True)
    row.activate()
    process_pending_events()
    listed = [
        (font.get_title(), font.get_subtitle())
        for font in descendants(dialog)
        if isinstance(font, Adw.ActionRow) and " · " in (font.get_subtitle() or "")
    ]
    assert listed == [("Helvetica", "Type 1 · Not embedded"), ("Times-Roman", "Type 1 · Not embedded")]
    dialog.force_close()


def test_without_fonts_there_is_nothing_to_list(window: "PenfoldWindow", tmp_path: Path) -> None:
    dialog = open_properties(window, make_pdf(tmp_path / "scanned.pdf"))
    row = dialog.fonts_row
    wait_until(lambda: row.fonts is not None)
    process_pending_events()
    assert (row.count_label.get_label(), row.get_activatable()) == ("None", False)
    dialog.force_close()
