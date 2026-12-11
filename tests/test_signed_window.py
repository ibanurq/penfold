"""A signed PDF in a window: the banner on top, and every tool that changes it greyed out."""

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gio

from penfold import config
from tests.gtk_helpers import process_pending_events
from tests.sample_pdfs import make_pdf, make_signed_pdf
from tests.test_document_window import action_enabled, open_and_wait, window

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]

# What changes the document; with signatures, all of it is greyed out.
CHANGING = (
    "save",
    "add-pages",
    "add-bookmark",
    "annotate",
    "add-attachments",
    "protection",
)
# What leaves the document as it is.
KEPT = ("save-as", "print", "extract-pages", "properties", "find")


@pytest.fixture
def respected() -> Iterator[Gio.Settings]:
    """Return Penfold's settings, with "Respect Permissions" turned back on afterwards."""
    settings = Gio.Settings(schema_id=config.APP_ID)
    yield settings
    settings.reset("respect-permissions")
    process_pending_events()


def test_a_signed_pdf_says_so_on_top_and_allows_no_change(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_signed_pdf(tmp_path / "signed.pdf"))
    banner = window.signatures_banner
    assert banner.get_revealed()
    assert banner.get_title() == "Document with digital signatures. Changes are not allowed"
    assert banner.get_button_label() == "View Signatures"
    assert {name: action_enabled(window, name) for name in CHANGING} == dict.fromkeys(CHANGING, False)
    assert {name: action_enabled(window, name) for name in KEPT} == dict.fromkeys(KEPT, True)
    assert not window.document_header.protected_icon.get_visible()


def test_ignoring_permissions_does_not_unlock_a_signed_pdf(
    window: "PenfoldWindow", tmp_path: Path, respected: Gio.Settings
) -> None:
    assert open_and_wait(window, make_signed_pdf(tmp_path / "signed.pdf"))
    respected.set_boolean("respect-permissions", False)
    process_pending_events()
    assert {name: action_enabled(window, name) for name in CHANGING} == dict.fromkeys(CHANGING, False)
    assert not window.document_header.protected_icon.get_visible()


def test_a_pdf_without_signatures_has_no_banner(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_signed_pdf(tmp_path / "signed.pdf"))
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    assert not window.signatures_banner.get_revealed()
    assert {name: action_enabled(window, name) for name in CHANGING} == dict.fromkeys(CHANGING, True)


def test_pages_of_a_signed_pdf_may_be_extracted_but_not_deleted_after(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.ui.dialogs.extract_pages_dialog import PenfoldExtractPagesDialog

    assert open_and_wait(window, make_signed_pdf(tmp_path / "signed.pdf"))
    window.activate_action("win.extract-pages", None)
    process_pending_events()
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldExtractPagesDialog)
    assert not dialog.delete_row.get_sensitive()
