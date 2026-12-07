"""The "Conversation" dialogue: a comment's conversation, opened from its menu or with a double click on its icon."""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from penfold.document.annotations import Kind
from penfold.document.commands.annotations import AddAnnotations, DeleteAnnotations
from penfold.ui.dialogs.conversation_dialog import ConversationDialog
from tests.gtk_helpers import process_pending_events
from tests.sample_pdfs import make_pdf
from tests.test_conversation_popover import cards, labels, message
from tests.test_document_window import open_and_wait, window
from tests.test_shape_drawing import widget_point

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]

LONG_TEXT = "\n".join(f"Line {number}" for number in range(1, 30))


@pytest.fixture
def conversation_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf", page_count=1))
    assert window.document is not None
    first = message("First")
    window.document.execute(AddAnnotations(window.document, [first, message(LONG_TEXT, first, "Luis")]))
    process_pending_events()
    return window


def texts(dialog: ConversationDialog) -> list[str]:
    return [labels(card)[-1] for card in cards(dialog)]


def opened(window: "PenfoldWindow") -> ConversationDialog:
    dialog = window.annotation_editing.conversation
    assert dialog is not None
    return dialog


def test_a_double_click_on_the_icon_opens_the_whole_conversation(conversation_window: "PenfoldWindow") -> None:
    view = conversation_window.document_view
    view._on_pressed(None, 2, *widget_point(conversation_window, 0, 200, 300))  # type: ignore[arg-type]
    process_pending_events()
    dialog = opened(conversation_window)
    assert dialog.get_title() == "Conversation"
    assert texts(dialog) == ["First", LONG_TEXT]  # The text whole, not cut as in the popover.
    assert view.selection is None


def test_a_double_click_elsewhere_selects_a_word_as_before(conversation_window: "PenfoldWindow") -> None:
    conversation_window.document_view._on_pressed(None, 2, *widget_point(conversation_window, 0, 400, 500))  # type: ignore[arg-type]
    process_pending_events()
    assert conversation_window.annotation_editing.conversation is None


def test_open_conversation_in_the_menu_of_a_comment(conversation_window: "PenfoldWindow") -> None:
    view = conversation_window.document_view
    view._ask_for_menu(*widget_point(conversation_window, 0, 200, 300))
    process_pending_events()
    assert conversation_window.annotation_editing.annotation is not None
    conversation_window.activate_action("win.open-conversation")
    process_pending_events()
    assert texts(opened(conversation_window)) == ["First", LONG_TEXT]


def test_it_follows_the_changes_and_closes_when_the_conversation_goes(conversation_window: "PenfoldWindow") -> None:
    document = conversation_window.document
    assert document is not None
    first = next(item for item in document.annotations if item.kind is Kind.COMMENT and not item.in_reply_to)
    conversation_window.annotation_editing.show_conversation(first)
    process_pending_events()
    dialog = opened(conversation_window)
    document.execute(AddAnnotations(document, [message("Thanks", first)]))
    process_pending_events()
    assert texts(dialog) == ["First", LONG_TEXT, "Thanks"]
    document.undo()
    process_pending_events()
    assert texts(dialog) == ["First", LONG_TEXT]
    document.execute(DeleteAnnotations(document, list(document.annotations)))
    process_pending_events()
    assert conversation_window.annotation_editing.conversation is None
