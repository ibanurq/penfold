"""A document that declares itself as PDF/A in a window: its banner, and saving its changes only in a copy."""

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gio

from penfold import config
from penfold.document.document import OpenDocument
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import declare_pdf_a, make_pdf
from tests.sample_signatures import sign_pdf
from tests.test_document_window import action_enabled, open_and_wait, window
from tests.test_form_layer import ChosenFile
from tests.test_forms import build_form
from tests.test_page_editing import answer, unsaved_question
from tests.test_signed_window import IN_A_COPY, annotate, saved

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]

NOTICE = "The document declares itself as PDF/A. If it is modified, a copy without that declaration will be saved"


@pytest.fixture
def report(tmp_path: Path) -> Path:
    """A PDF that declares itself as PDF/A."""
    return declare_pdf_a(make_pdf(tmp_path / "report.pdf"))


@pytest.fixture
def chosen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ChosenFile:
    """What Save As chooses, without its dialogue."""
    file = ChosenFile(tmp_path / "copy.pdf")
    monkeypatch.setattr("penfold.ui.document_saving.pdf_file_dialog", file)
    return file


@pytest.fixture
def saving_over_signed() -> Iterator[None]:
    """Preferences let signed PDFs be saved over."""
    settings = Gio.Settings(schema_id=config.APP_ID)
    settings.set_boolean("save-signed-documents", True)
    process_pending_events()
    yield
    settings.reset("save-signed-documents")
    process_pending_events()


def save_as(window: "PenfoldWindow") -> None:
    window.activate_action("win.save-as", None)
    saved(window)


def declares(path: Path) -> bool:
    document = OpenDocument.open(path)
    document.close()
    return document.pdf_a is not None


# The banner.


def test_a_banner_says_so_until_it_is_dismissed(window: "PenfoldWindow", report: Path, tmp_path: Path) -> None:
    assert open_and_wait(window, report)
    banner = window.pdf_a_banner
    assert (banner.get_revealed(), banner.get_title(), banner.get_button_label()) == (True, NOTICE, "Got It")
    assert not window.signatures_banner.get_revealed()
    assert not window.document_header.signature_icon.get_visible()
    banner.emit("button-clicked")
    process_pending_events()
    assert not banner.get_revealed()
    annotate(window)
    assert not banner.get_revealed()
    assert window.document is not None
    window.document.undo()
    # Opened again, it is said again; not of a PDF that does not declare it.
    assert open_and_wait(window, report)
    assert banner.get_revealed()
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    assert not banner.get_revealed()


# Saving.


def test_the_changes_are_saved_in_a_copy_that_is_a_pdf_as_any_other(
    window: "PenfoldWindow", report: Path, chosen: ChosenFile
) -> None:
    before = report.read_bytes()
    assert open_and_wait(window, report)
    assert (action_enabled(window, "save"), action_enabled(window, "save-as")) == (False, True)
    annotate(window)
    assert not action_enabled(window, "save")
    assert window.pdf_a_banner.get_revealed()
    save_as(window)
    assert chosen.proposed == "report_modified.pdf"
    assert not declares(chosen.path)
    assert action_enabled(window, "save")
    assert not window.pdf_a_banner.get_revealed()
    first = chosen.path.read_bytes()
    annotate(window)
    chosen.proposed = ""
    window.activate_action("win.save", None)
    saved(window)
    assert chosen.path.read_bytes() != first
    assert not declares(chosen.path)
    assert report.read_bytes() == before
    annotate(window)
    save_as(window)
    assert chosen.proposed == "copy.pdf"


def test_without_changes_the_copy_is_exact_and_goes_on_being_pdf_a(
    window: "PenfoldWindow", report: Path, chosen: ChosenFile
) -> None:
    assert open_and_wait(window, report)
    window.activate_action("win.save-as", None)
    wait_until(lambda: not window.document_saving._saving)
    assert chosen.proposed == "report.pdf"
    assert chosen.path.read_bytes() == report.read_bytes()
    assert window.document is not None
    assert window.document.path == chosen.path
    assert not action_enabled(window, "save")
    assert window.pdf_a_banner.get_revealed()
    annotate(window)
    save_as(window)
    assert chosen.proposed == "copy_modified.pdf"


def test_control_s_asks_where_to_save_the_changes(window: "PenfoldWindow", report: Path, chosen: ChosenFile) -> None:
    assert open_and_wait(window, report)
    window.activate_action("win.save-shortcut", None)
    process_pending_events()
    assert (chosen.proposed, chosen.path.exists()) == ("", False)  # Without changes, there is nothing to ask.
    annotate(window)
    window.activate_action("win.save-shortcut", None)
    saved(window)
    assert chosen.proposed == "report_modified.pdf"


def test_saving_from_the_question_on_closing_asks_where(
    window: "PenfoldWindow", report: Path, chosen: ChosenFile
) -> None:
    before = report.read_bytes()
    assert open_and_wait(window, report)
    annotate(window)
    window.close()
    answer(unsaved_question(window), "save")
    wait_until(lambda: not window.get_visible())
    assert chosen.proposed == "report_modified.pdf"
    assert not declares(chosen.path)
    assert report.read_bytes() == before


def test_the_original_may_be_chosen_in_save_as(window: "PenfoldWindow", report: Path, chosen: ChosenFile) -> None:
    assert open_and_wait(window, report)
    annotate(window)
    chosen.path = report
    save_as(window)
    assert not declares(report)
    assert action_enabled(window, "save")


@pytest.mark.parametrize(
    ("names", "proposed"),
    [
        (["report.pdf", "report_modified.pdf"], "report_modified (2).pdf"),
        (["report_modified.pdf"], "report_modified (2).pdf"),
        (["report (2).pdf"], "report (2)_modified.pdf"),
    ],
)
def test_the_name_proposed_for_the_copy(
    names: list[str], proposed: str, window: "PenfoldWindow", tmp_path: Path, chosen: ChosenFile
) -> None:
    """The first is the document; the others are in its folder."""
    folder = tmp_path / "documents"
    folder.mkdir()
    for name in names:
        (folder / name).write_bytes(b"")
    assert open_and_wait(window, declare_pdf_a(make_pdf(folder / names[0])))
    annotate(window)
    save_as(window)
    assert chosen.proposed == proposed


def test_the_flattened_copy_is_named_as_that_of_any_other(
    window: "PenfoldWindow", tmp_path: Path, chosen: ChosenFile
) -> None:
    from penfold.ui.dialogs.save_as_dialog import PenfoldSaveAsDialog

    form = tmp_path / "form.pdf"
    build_form(form)
    assert open_and_wait(window, declare_pdf_a(form))
    annotate(window)
    window.activate_action("win.save-as", None)
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldSaveAsDialog)
    dialog.flatten_row.set_active(True)
    dialog.continue_button.emit("clicked")
    wait_until(lambda: chosen.path.exists() and not window.document_saving._saving)
    assert chosen.proposed == "form_flattened.pdf"
    assert not declares(chosen.path)
    # An exported copy: the document goes on being the one opened, with its changes.
    assert window.document is not None
    assert (window.document.is_modified, window.document.pdf_a) == (True, "PDF/A-2b")
    assert (action_enabled(window, "save"), window.pdf_a_banner.get_revealed()) == (False, True)


# Signed too.


@pytest.mark.usefixtures("saving_over_signed")
def test_of_a_signed_one_only_the_signatures_are_told_and_its_changes_go_to_a_copy_first(
    window: "PenfoldWindow", report: Path, chosen: ChosenFile
) -> None:
    """Also if Preferences let signed PDFs be saved over; its copy goes on declaring it."""
    signed = sign_pdf(report)
    before = signed.read_bytes()
    assert open_and_wait(window, signed)
    assert not window.pdf_a_banner.get_revealed()
    assert (window.signatures_banner.get_revealed(), window.signatures_banner.get_title()) == (True, IN_A_COPY)
    assert window.document_header.signature_icon.get_tooltip_text() == IN_A_COPY
    annotate(window)
    assert not action_enabled(window, "save")
    window.activate_action("win.save-shortcut", None)
    saved(window)
    assert chosen.proposed == "report_annotated.pdf"
    assert chosen.path.read_bytes().startswith(before)
    assert declares(chosen.path)
    assert signed.read_bytes() == before
    assert action_enabled(window, "save")
    assert not window.pdf_a_banner.get_revealed()


@pytest.mark.usefixtures("saving_over_signed")
def test_the_name_proposed_for_a_signed_pdf_stays_the_same(
    window: "PenfoldWindow", tmp_path: Path, chosen: ChosenFile
) -> None:
    """One that is not PDF/A, which may be saved over."""
    assert open_and_wait(window, sign_pdf(make_pdf(tmp_path / "contract.pdf")))
    annotate(window)
    assert action_enabled(window, "save")
    save_as(window)
    assert chosen.proposed == "contract_annotated.pdf"
