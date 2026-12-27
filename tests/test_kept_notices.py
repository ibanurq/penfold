"""What is told when something deleted or changed in a signed PDF stays in its file, to know it before sending it.

What was made since the PDF was opened leaves the file, as in any other PDF.
"""

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from penfold.document.annotations import Annotation, Kind, new_annotation, with_lock
from penfold.document.commands.annotations import AddAnnotations
from penfold.document.document import OpenDocument
from penfold.document.saving import save
from tests.gtk_helpers import process_pending_events
from tests.sample_pdfs import make_pdf
from tests.sample_signatures import sign_pdf
from tests.test_document_window import open_and_wait, window

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]

YELLOW = (1.0, 0.9, 0.2)
IN_FILE = "it is still in the file"


@pytest.mark.usefixtures("application")  # The package of its module needs the interface files.
def test_the_notices_count_what_stays() -> None:
    from penfold.ui.kept_notices import annotations_kept_notice, attachments_kept_notice, replies_kept_notice

    assert annotations_kept_notice(1, 0, 1) == f"The annotation is no longer shown, but {IN_FILE}"
    assert annotations_kept_notice(3, 0, 3) == "3 annotations are no longer shown, but they are still in the file"
    both = "are no longer shown, but they are still in the file"
    assert annotations_kept_notice(1, 1, 2) == f"The annotation and 1 reply {both}"
    assert annotations_kept_notice(2, 2, 4) == f"2 annotations and 2 replies {both}"
    assert annotations_kept_notice(3, 0, 1) == "3 annotations are no longer shown, but 1 is still in the file"
    assert annotations_kept_notice(1, 2, 2) == "3 annotations are no longer shown, but 2 are still in the file"
    locked = "; 1 locked one is still shown"
    assert annotations_kept_notice(1, 0, 1, 1) == f"The annotation is no longer shown, but {IN_FILE}{locked}"
    assert annotations_kept_notice(2, 0, 1, 2).endswith("but 1 is still in the file; 2 locked ones are still shown")
    assert replies_kept_notice(1, 1) == f"The reply is no longer shown, but {IN_FILE}"
    assert replies_kept_notice(2, 2) == "2 replies are no longer shown, but they are still in the file"
    assert replies_kept_notice(2, 1) == "2 annotations are no longer shown, but 1 is still in the file"
    assert attachments_kept_notice(1, 1) == "The attachment is no longer shown, but it is still in the document"
    assert attachments_kept_notice(2, 1, 1) == (
        "2 attachments are no longer shown, but 1 is still in the document; 1 locked attachment is still shown"
    )


def note(text: str, answers: Annotation | None = None) -> Annotation:
    made = new_annotation(Kind.COMMENT, 0, (50, 60, 70, 80), YELLOW, "Alex", text=text)
    return made if answers is None else dataclasses.replace(made, in_reply_to=answers.key)


def with_notes(path: Path, *notes: Annotation) -> Path:
    """Write these notes in a PDF."""
    document = OpenDocument.open(path)
    document.execute(AddAnnotations(document, notes))
    save(document.save_plan())
    document.close()
    return path


@pytest.fixture
def conversation(tmp_path: Path) -> Path:
    """A PDF with a comment, a reply and a locked note, signed afterwards."""
    first = note("First")
    locked = with_lock(note("Locked"), locked=True)
    return sign_pdf(with_notes(make_pdf(tmp_path / "contract.pdf"), first, note("Reply", first), locked))


def of_text(window: "PenfoldWindow", text: str) -> Annotation:
    assert window.document is not None
    return next(item for item in window.document.annotations if item.text == text)


def notice(window: "PenfoldWindow") -> str | None:
    process_pending_events()
    return None if window._edit_toast is None else window._edit_toast[0].get_title()


def undo(window: "PenfoldWindow") -> None:
    """Undo with the button of the notice."""
    assert window._edit_toast is not None
    window._edit_toast[0].emit("button-clicked")
    process_pending_events()


def add(window: "PenfoldWindow", *notes: Annotation) -> None:
    assert window.document is not None
    window.document.execute(AddAnnotations(window.document, notes))


def test_deleting_what_was_in_a_signed_pdf_says_it_stays(window: "PenfoldWindow", conversation: Path) -> None:
    assert open_and_wait(window, conversation)
    delete = window.annotation_editing.delete
    delete([of_text(window, "First")])
    assert notice(window) == "The annotation and 1 reply are no longer shown, but they are still in the file"
    undo(window)
    delete([of_text(window, "First"), of_text(window, "Locked")])
    assert notice(window) == (
        "The annotation and 1 reply are no longer shown, but they are still in the file; 1 locked one is still shown"
    )
    undo(window)
    add(window, note("New"))
    delete([of_text(window, "New")])
    assert notice(window) == "Annotation deleted"  # It leaves nothing behind.
    undo(window)
    delete([of_text(window, "New"), of_text(window, "Reply")])
    assert notice(window) == "2 annotations are no longer shown, but 1 is still in the file"


def test_deleting_in_a_conversation_says_it_stays(window: "PenfoldWindow", conversation: Path) -> None:
    assert open_and_wait(window, conversation)
    editing = window.annotation_editing
    editing.show_conversation(of_text(window, "First"))
    process_pending_events()
    editing.delete([of_text(window, "Reply")], from_dialog=True)
    assert notice(window) == f"The reply is no longer shown, but {IN_FILE}"
    editing.delete([of_text(window, "First")], from_dialog=True)
    assert notice(window) == f"The annotation is no longer shown, but {IN_FILE}"


def test_changing_the_text_a_signed_pdf_had_says_it_stays(window: "PenfoldWindow", conversation: Path) -> None:
    assert open_and_wait(window, conversation)
    editing = window.annotation_editing
    editing._change_text(of_text(window, "First"), "Second")
    assert notice(window) == f"The previous text is no longer shown, but {IN_FILE}"
    undo(window)
    assert of_text(window, "First")
    editing._change_text(of_text(window, "First"), "Second")
    editing._change_text(of_text(window, "Second"), "Third")
    assert notice(window) is None  # "Second" was never in the file; and "First" was already told.
    add(window, note("New"))
    editing._change_text(of_text(window, "New"), "Newer")
    assert notice(window) is None
    # Neither its colour nor its place is a text.
    editing.annotation = of_text(window, "Reply")
    editing.change_color("#99c1f1")
    assert notice(window) is None


def test_deleting_an_attachment_of_a_signed_page_says_it_stays(window: "PenfoldWindow", tmp_path: Path) -> None:
    from tests.sample_pdfs import make_pdf_with_page_attachment

    assert open_and_wait(window, sign_pdf(make_pdf_with_page_attachment(tmp_path / "attached.pdf")))
    window.sidebar.show_view("attachments")
    process_pending_events()
    window.attachments_view.selection.select_all()
    assert window.attachment_editing.delete_selected()
    assert notice(window) == "The attachment is no longer shown, but it is still in the document"


@pytest.mark.parametrize("after", [lambda path: path, sign_pdf], ids=["without signatures", "signed"])
def test_only_a_signed_pdf_keeps_what_is_deleted(
    after: Callable[[Path], Path], window: "PenfoldWindow", tmp_path: Path
) -> None:
    path = after(with_notes(make_pdf(tmp_path / "notes.pdf"), note("A secret")))
    assert open_and_wait(window, path)
    window.annotation_editing.delete([of_text(window, "A secret")])
    told = notice(window)
    assert window.document is not None
    save(window.document.save_plan(tmp_path / "copy.pdf"))
    kept = (tmp_path / "copy.pdf").read_bytes().startswith(path.read_bytes())
    assert told == (f"The annotation is no longer shown, but {IN_FILE}" if kept else "Annotation deleted")
    assert kept == (after is sign_pdf)
