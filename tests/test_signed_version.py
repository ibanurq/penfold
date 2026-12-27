"""View Signed File: another window with the file in which a signature was made, only to be read and saved apart."""

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf
import pytest
from gi.repository import Gtk

from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import make_pdf
from tests.sample_signatures import (
    SampleCertificate,
    make_pdf_with_signatures,
    name,
    sign_pdf,
    simple_signature,
    utf8,
)
from tests.test_document_window import action_enabled, open_and_wait, window
from tests.test_form_layer import ChosenFile
from tests.test_new_windows import no_window_left, others
from tests.test_properties import descendants
from tests.test_signatures_view import open_signature
from tests.test_signed_file import annotate

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.window import PenfoldWindow

__all__ = ["no_window_left", "window"]

NOTICE = "Version signed by Ana Pérez, not verified. Read-only"


@pytest.fixture
def signed(tmp_path: Path) -> bytes:
    """What contract.pdf was when it was signed; it has a note since then."""
    data = sign_pdf(make_pdf(tmp_path / "contract.pdf")).read_bytes()
    annotate(tmp_path / "contract.pdf")
    return data


@pytest.fixture
def version(
    application: "PenfoldApplication", window: "PenfoldWindow", signed: bytes, tmp_path: Path
) -> Iterator["PenfoldWindow"]:
    """The window with the signed version of contract.pdf, asked for in the window of its signature."""
    assert len(signed) < (tmp_path / "contract.pdf").stat().st_size
    assert open_and_wait(window, tmp_path / "contract.pdf")
    dialog = open_signature(window)
    row = dialog.signed_file_row
    assert (row.get_title(), row.get_sensitive(), row.get_tooltip_text()) == ("View Signed File", True, None)
    assert row.has_css_class("suggested-action")
    row.emit("activated")
    process_pending_events()
    (new,) = others(application, window)
    yield new
    dialog.force_close()


def test_it_says_what_it_is_and_lets_nothing_change(window: "PenfoldWindow", version: "PenfoldWindow") -> None:
    document = version.document
    assert document is not None
    assert (len(document.annotations), window.document is not None) == (0, True)
    banner = version.signatures_banner
    assert (banner.get_revealed(), banner.get_title(), banner.get_button_label()) == (True, NOTICE, None)
    icon = version.document_header.signature_icon
    assert (icon.get_visible(), icon.get_tooltip_text()) == (True, NOTICE)
    assert version.document_header.title_widget.get_title() == "contract.pdf (signed version)"
    assert version.get_title() == "contract.pdf (signed version) — Penfold"
    greyed = ("annotate", "save", "add-pages", "add-bookmark", "add-attachments", "protection")
    assert {action_enabled(version, action) for action in greyed} == {False}
    assert {action_enabled(version, action) for action in ("save-as", "print", "extract-pages")} == {True}
    assert window.signatures_banner.get_button_label() == "View Signatures"


def test_save_as_saves_it_apart_as_it_was(
    version: "PenfoldWindow", signed: bytes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chosen = ChosenFile(tmp_path / "apart.pdf")
    monkeypatch.setattr("penfold.ui.document_saving.pdf_file_dialog", chosen)
    toasts: list[str] = []
    monkeypatch.setattr(version.toast_overlay, "add_toast", lambda toast: toasts.append(toast.get_title()))
    version.activate_action("win.save-as", None)
    wait_until(lambda: bool(toasts))
    assert chosen.proposed == "contract (signed version).pdf"
    assert toasts == ["Signed version saved as “apart.pdf”"]
    assert (tmp_path / "apart.pdf").read_bytes() == signed
    assert version.get_title() == "contract.pdf (signed version) — Penfold"  # It goes on being what it was.


def test_it_is_not_taken_for_the_document(
    application: "PenfoldApplication", window: "PenfoldWindow", version: "PenfoldWindow", tmp_path: Path
) -> None:
    from penfold.ui.window import window_showing

    assert window_showing(application, tmp_path / "contract.pdf") is window
    # Its window offers the document among the recent ones: it is not the one it shows.
    assert version.document_opening._recent_shown()[0] == tmp_path / "contract.pdf"
    # Asked for again, the same window shows it; closed, another.
    assert window.document is not None
    [signature] = window.document.signatures
    window.document_opening.view_signed_file(signature)
    assert others(application, window) == [version]
    version.close()
    process_pending_events()
    window.document_opening.view_signed_file(signature)
    [another] = others(application, window)
    assert another is not version


def test_the_next_document_of_its_window_says_its_own(version: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(version, tmp_path / "contract.pdf")
    banner = version.signatures_banner
    assert (banner.get_title(), banner.get_button_label()) == (
        "Document with digital signatures. Changes are saved in a copy",
        "View Signatures",
    )
    assert version.document_header.signature_icon.get_tooltip_text() == banner.get_title()


def test_without_the_file_the_button_is_greyed_out_and_says_so(window: "PenfoldWindow", tmp_path: Path) -> None:
    path = make_pdf_with_signatures(tmp_path / "again.pdf", {"Contents": pikepdf.String(simple_signature())})
    assert open_and_wait(window, path)
    dialog = open_signature(window)
    row = dialog.signed_file_row
    assert (row.get_sensitive(), row.get_tooltip_text()) == (False, "The signed file cannot be recovered")
    assert not row.has_css_class("suggested-action")
    dialog.force_close()


def version_of(application: "PenfoldApplication", window: "PenfoldWindow", path: Path) -> "PenfoldWindow":
    """The window with the file of the first signature of a PDF, shown in the window."""
    assert open_and_wait(window, path)
    assert window.document is not None
    window.document_opening.view_signed_file(window.document.signatures[0])
    process_pending_events()
    (version,) = others(application, window)
    return version


def test_a_signature_without_a_name_gives_a_version_without_one(
    application: "PenfoldApplication", window: "PenfoldWindow", tmp_path: Path
) -> None:
    path = sign_pdf(make_pdf(tmp_path / "contract.pdf"), signature=lambda _covered: b"\x30\x00")
    version = version_of(application, window, path)
    assert version.signatures_banner.get_title() == "Signed version, not verified. Read-only"


def test_a_name_is_not_taken_for_markup(
    application: "PenfoldApplication", window: "PenfoldWindow", tmp_path: Path
) -> None:
    firm = SampleCertificate(subject=name(utf8("Pérez & <Hijos>")))
    path = sign_pdf(make_pdf(tmp_path / "contract.pdf"), signature=lambda _covered: simple_signature(firm))
    version = version_of(application, window, path)
    banner = version.signatures_banner
    assert banner.get_title() == "Version signed by Pérez & <Hijos>, not verified. Read-only"
    shown = [each.get_text() for each in descendants(banner) if isinstance(each, Gtk.Label)]
    assert banner.get_title() in shown
