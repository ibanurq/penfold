"""Another program changes the file of the document open in a window: Save does not touch it, and offers Save As."""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw

from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import make_pdf
from tests.sample_signatures import sign_pdf
from tests.test_document_window import action_enabled, open_and_wait, window
from tests.test_form_layer import ChosenFile
from tests.test_page_editing import answer, unsaved_question
from tests.test_signed_window import annotate, chosen, saved

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

__all__ = ["chosen", "window"]


def notice(window: "PenfoldWindow") -> Adw.AlertDialog:
    """The notice that another program changed the file, once the save ends."""
    wait_until(lambda: not window.document_saving._saving)
    process_pending_events()
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, Adw.AlertDialog)
    assert dialog.get_heading() == "Another program has changed the file"
    assert dialog.get_body() == "So as not to lose those changes, save yours in a copy."
    assert (dialog.get_response_label("cancel"), dialog.get_response_label("save-as")) == ("_Cancel", "Save _As…")
    return dialog


@pytest.mark.parametrize(
    ("is_signed", "proposed"), [(False, "contract (2).pdf"), (True, "contract_annotated.pdf")], ids=["plain", "signed"]
)
def test_the_changes_go_to_a_copy_and_the_file_is_left_alone(
    is_signed: bool, proposed: str, window: "PenfoldWindow", tmp_path: Path, chosen: ChosenFile
) -> None:
    path = make_pdf(tmp_path / "contract.pdf")
    if is_signed:
        sign_pdf(path)
    assert open_and_wait(window, path)
    annotate(window)
    theirs = sign_pdf(path, "Second").read_bytes()
    window.activate_action("win.save", None)
    dialog = notice(window)
    assert path.read_bytes() == theirs
    answer(dialog, "cancel")
    assert chosen.proposed == ""
    assert window.document is not None
    assert (window.document.is_modified, window.document.path) == (True, path)
    window.activate_action("win.save-shortcut", None)
    answer(notice(window), "save-as")
    saved(window)
    assert chosen.proposed == proposed
    assert path.read_bytes() == theirs
    assert window.document.path == chosen.path
    # From then on, the copy is its file.
    annotate(window)
    window.activate_action("win.save", None)
    saved(window)
    assert window.get_visible_dialog() is None


def test_saving_without_changes_leaves_it_alone_too(
    window: "PenfoldWindow", tmp_path: Path, chosen: ChosenFile
) -> None:
    path = sign_pdf(make_pdf(tmp_path / "contract.pdf"))
    assert open_and_wait(window, path)
    theirs = sign_pdf(path, "Second").read_bytes()
    assert action_enabled(window, "save")
    window.activate_action("win.save", None)
    answer(notice(window), "save-as")
    wait_until(lambda: chosen.path.exists() and not window.document_saving._saving)
    assert chosen.proposed == "contract (2).pdf"
    assert path.read_bytes() == theirs


def test_the_window_that_was_closing_stays(window: "PenfoldWindow", tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "contract.pdf")
    assert open_and_wait(window, path)
    annotate(window)
    theirs = sign_pdf(path).read_bytes()
    window.close()
    answer(unsaved_question(window), "save")
    answer(notice(window), "cancel")
    assert window.get_visible()
    assert window.document is not None
    assert window.document.is_modified
    assert path.read_bytes() == theirs
