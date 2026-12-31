"""The Signatures view of the side panel: shown only for a signed PDF, one row per signature."""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf
import pytest
from gi.repository import Adw, Gtk

from tests.gtk_helpers import process_pending_events
from tests.sample_pdfs import make_pdf, make_signed_pdf
from tests.sample_signatures import (
    TIMESTAMP_TOKEN,
    SampleCertificate,
    attribute,
    generalized_time,
    make_pdf_with_signatures,
    name,
    sign_pdf,
    simple_signature,
    timestamp_token,
    utf8,
)
from tests.test_document_window import open_and_wait, window
from tests.test_properties import descendants, property_rows

if TYPE_CHECKING:
    from penfold.ui.dialogs.signature_dialog import PenfoldSignatureDialog
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]


def make_pdf_signed_by(path: Path, *signers: str) -> Path:
    """Write a PDF signed by these people, in this order, with certificates of the same issuer; return its path."""
    dictionaries = []
    for order, signer in enumerate(signers, start=1):
        certificate = SampleCertificate(subject=name(utf8(signer)))
        dictionaries.append(
            {
                "Contents": pikepdf.String(simple_signature(certificate)),
                "ByteRange": pikepdf.Array([0, 10, 20, 1000 * order]),
            }
        )
    return make_pdf_with_signatures(path, *dictionaries)


def test_a_signed_pdf_offers_its_signatures_last_in_the_panel(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf_signed_by(tmp_path / "signed.pdf", "Ana Pérez", "Iker Etxeberria"))
    panel = window.sidebar
    assert panel.signatures_button.get_visible()
    switcher = panel.signatures_button.get_parent()
    assert switcher is not None
    assert switcher.get_last_child() is panel.signatures_button
    assert panel.signatures_button.get_tooltip_text() == "Signatures"
    panel.signatures_button.set_active(True)
    process_pending_events()
    assert panel.visible_view == "signatures"
    rows = window.sidebar_control.signatures_view.rows()
    assert [row.signature.name for row in rows] == ["Ana Pérez", "Iker Etxeberria"]
    assert [row.signature.certificate.issuer for row in rows if row.signature.certificate] == [
        "Entidad de prueba",
        "Entidad de prueba",
    ]


def test_a_pdf_without_signatures_does_not_offer_them(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    assert not window.sidebar.signatures_button.get_visible()
    window.sidebar.show_view("signatures")
    assert window.sidebar.visible_view != "signatures"


def test_opening_a_pdf_without_signatures_leaves_the_signatures_for_the_pages(
    window: "PenfoldWindow", tmp_path: Path
) -> None:
    assert open_and_wait(window, make_signed_pdf(tmp_path / "signed.pdf"))
    window.sidebar.show_view("signatures")
    assert window.sidebar.visible_view == "signatures"
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    assert not window.sidebar.signatures_button.get_visible()
    assert window.sidebar.visible_view == "pages"
    assert window.sidebar_control.signatures_view.rows() == []


def test_each_row_says_who_signed_and_who_issued_the_certificate(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf_signed_by(tmp_path / "signed.pdf", "Ana Pérez"))
    [row] = window.sidebar_control.signatures_view.rows()
    assert row.spoken == "Ana Pérez, Entidad de prueba"


def test_a_signature_without_a_name_or_certificate_is_named_so(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf_with_signatures(tmp_path / "signed.pdf", {"Contents": pikepdf.String(b"")}))
    [row] = window.sidebar_control.signatures_view.rows()
    assert row.spoken == "Signature without a name"


# The window of a signature.


def open_signature(window: "PenfoldWindow", position: int = 0) -> "PenfoldSignatureDialog":
    """Click the row of a signature and return the window that opens."""
    from penfold.ui.dialogs.signature_dialog import PenfoldSignatureDialog

    window.sidebar_control.signatures_view.rows()[position].activate()
    process_pending_events()
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldSignatureDialog)
    return dialog


def first_row(dialog: "PenfoldSignatureDialog") -> str:
    """The title of the first row of a dialogue: its notice on top."""
    return next(row.get_title() for row in descendants(dialog) if isinstance(row, Adw.ActionRow))


NOT_VERIFIED = "Signature not verified"


def test_a_click_on_a_signature_shows_what_it_says(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.ui.dialogs.properties_dialog import format_date, format_day

    token = timestamp_token(generalized_time("20261211080526Z"))
    contents = simple_signature(unsigned_attributes=[attribute(TIMESTAMP_TOKEN, token)])
    path = make_pdf_with_signatures(
        tmp_path / "signed.pdf",
        {
            "Contents": pikepdf.String(contents),
            "M": pikepdf.String("D:20261211090514+01'00'"),
            "Reason": pikepdf.String("Conformidad"),
            "Location": pikepdf.String("Vitoria-Gasteiz"),
        },
    )
    assert open_and_wait(window, path)
    dialog = open_signature(window)
    assert dialog.get_title() == "Signature of Ana Pérez"
    assert first_row(dialog) == NOT_VERIFIED
    rows = property_rows(dialog)
    signed_by = rows["Signed By"]
    assert list(signed_by.items()) == [
        ("Name", "Ana Pérez"),
        (
            "Date and Time According to the Program It Was Signed With",
            format_date(datetime(2026, 12, 11, 8, 5, 14, tzinfo=UTC)),
        ),
        ("Date and Time According to the Timestamp", format_date(datetime(2026, 12, 11, 8, 5, 26, tzinfo=UTC))),
        ("Timestamp Issued By", "tsa.example"),
        ("Reason", "Conformidad"),
        ("Location", "Vitoria-Gasteiz"),
    ]
    certificate = rows["Certificate Details"]
    assert list(certificate) == [
        "Holder",
        "Issued By",
        "Valid From",
        "Valid Until",
        "Serial Number",
        "Certificate Fingerprint (SHA-256)",
    ]
    assert certificate["Holder"] == "Ana Pérez"
    assert certificate["Issued By"] == "Entidad de prueba"
    assert certificate["Valid From"] == format_day(datetime(2025, 3, 3, tzinfo=UTC))
    assert certificate["Serial Number"] == "5A 3F 0C"
    [folded] = [row for row in descendants(dialog) if isinstance(row, Adw.ExpanderRow)]
    assert not folded.get_expanded()
    assert folded.has_css_class("folded-group")
    first, second = certificate["Certificate Fingerprint (SHA-256)"].split("\n")
    assert first.endswith(":")
    assert len(first.split(":")) == 17
    assert len(second.split(":")) == 16
    dialog.force_close()


@pytest.mark.parametrize("zone", ["CET-1", "EST5"])
def test_a_certificate_valid_from_the_first_day_there_is_to_the_last_shows_them(
    window: "PenfoldWindow", tmp_path: Path, time_zone: Callable[[str], None], zone: str
) -> None:
    """As the standard writes "no end" (RFC 5280, 4.1.2.5): either is out of the years 1 to 9999 in some time zone."""
    time_zone(zone)
    certificate = SampleCertificate(
        not_before=generalized_time("00010101000000Z"), not_after=generalized_time("99991231235959Z")
    )
    contents = pikepdf.String(simple_signature(certificate))
    path = make_pdf_with_signatures(tmp_path / "signed.pdf", {"Contents": contents})
    assert open_and_wait(window, path)
    dialog = open_signature(window)
    details = property_rows(dialog)["Certificate Details"]
    assert details["Valid From"].endswith("1, 1")
    assert details["Valid Until"].endswith("31, 9999")
    dialog.force_close()


def test_a_signature_without_a_timestamp_says_so_and_leaves_out_what_it_does_not_say(
    window: "PenfoldWindow", tmp_path: Path
) -> None:
    assert open_and_wait(window, make_pdf_signed_by(tmp_path / "signed.pdf", "Ana Pérez"))
    dialog = open_signature(window)
    assert property_rows(dialog)["Signed By"] == {"Name": "Ana Pérez", "Timestamp": "None"}
    dialog.force_close()


def test_a_timestamp_whose_issuer_cannot_be_read_leaves_its_row_out(window: "PenfoldWindow", tmp_path: Path) -> None:
    token = timestamp_token(generalized_time("20261211080526Z"), with_certificate=False)
    contents = pikepdf.String(simple_signature(unsigned_attributes=[attribute(TIMESTAMP_TOKEN, token)]))
    assert open_and_wait(window, make_pdf_with_signatures(tmp_path / "signed.pdf", {"Contents": contents}))
    dialog = open_signature(window)
    assert list(property_rows(dialog)["Signed By"]) == ["Name", "Date and Time According to the Timestamp"]
    dialog.force_close()


def test_a_signature_that_cannot_be_read_shows_only_the_notice(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf_with_signatures(tmp_path / "signed.pdf", {"Contents": pikepdf.String(b"")}))
    dialog = open_signature(window)
    assert dialog.get_title() == "Signature without a name"
    assert first_row(dialog) == NOT_VERIFIED
    rows = property_rows(dialog)
    assert rows["Signed By"] == {"Timestamp": "None"}
    assert "Certificate Details" not in rows
    dialog.force_close()


def allowed_changes(dialog: "PenfoldSignatureDialog") -> dict[str, tuple[str | None, list[str]]]:
    """What the window says that the signature allows: the sign of each change, and its style."""
    [group] = [
        widget
        for widget in descendants(dialog)
        if isinstance(widget, Adw.PreferencesGroup) and widget.get_title() == "Allowed Changes"
    ]
    rows = [row for row in descendants(group) if isinstance(row, Adw.ActionRow)]
    signs = {
        row.get_title(): [
            sign for sign in descendants(row) if isinstance(sign, Gtk.Image) and sign.get_icon_name() is not None
        ]
        for row in rows
    }
    return {title: (sign.get_icon_name(), sign.get_css_classes()) for title, [sign] in signs.items()}


NO_STYLE: list[str] = []
TICK, CROSS = ("object-select-symbolic", NO_STYLE), ("window-close-symbolic", NO_STYLE)


def test_each_signature_says_the_changes_it_allows_without_colours(window: "PenfoldWindow", tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "signed.pdf")
    sign_pdf(path, "First", certification=2)
    assert open_and_wait(window, sign_pdf(path, "Second"))
    for position, annotating in ((0, CROSS), (1, TICK)):
        dialog = open_signature(window, position)
        assert allowed_changes(dialog) == {"Annotate": annotating, "Fill In Forms": TICK, "Sign": TICK}
        dialog.force_close()
        process_pending_events()


# "View Signatures", in the banner.


def test_view_signatures_opens_the_panel_on_them(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf_signed_by(tmp_path / "signed.pdf", "Ana Pérez"))
    window.split_view.set_show_sidebar(False)
    process_pending_events()
    window.signatures_banner.emit("button-clicked")
    process_pending_events()
    assert window.split_view.get_show_sidebar()
    assert window.sidebar.visible_view == "signatures"
    assert window.sidebar.signatures_button.get_active()
    assert not window.signatures_banner.get_revealed()  # The icon in the title stays.


@pytest.mark.usefixtures("application")  # Its module needs the interface files, which the application loads.
def test_a_short_fingerprint_stays_in_one_line() -> None:
    from penfold.ui.dialogs.signature_dialog import in_two_lines

    assert in_two_lines("9C") == "9C"
    assert in_two_lines("9C:21:4E") == "9C:21:\n4E"
