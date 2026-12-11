"""The Signatures view of the side panel: shown only for a signed PDF, one row per signature."""

from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf

from tests.gtk_helpers import process_pending_events
from tests.sample_pdfs import make_pdf, make_signed_pdf
from tests.sample_signatures import SampleCertificate, make_pdf_with_signatures, name, simple_signature, utf8
from tests.test_document_window import open_and_wait, window

if TYPE_CHECKING:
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
    rows = window.signatures_view.rows()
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
    assert window.signatures_view.rows() == []


def test_each_row_says_who_signed_and_who_issued_the_certificate(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf_signed_by(tmp_path / "signed.pdf", "Ana Pérez"))
    [row] = window.signatures_view.rows()
    assert row.spoken == "Ana Pérez, Entidad de prueba"


def test_a_signature_without_a_name_or_certificate_is_named_so(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf_with_signatures(tmp_path / "signed.pdf", {"Contents": pikepdf.String(b"")}))
    [row] = window.signatures_view.rows()
    assert row.spoken == "Signature without a name"
