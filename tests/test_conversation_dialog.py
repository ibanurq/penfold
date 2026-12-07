"""The "Conversation" dialogue: a comment's conversation, opened from its menu or with a double click on its icon."""

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gdk, Gio, Gtk

from penfold import config
from penfold.document.annotations import Annotation, Kind
from penfold.document.commands.annotations import AddAnnotations, DeleteAnnotations
from penfold.ui.dialogs.conversation_dialog import ConversationDialog, ReplyCard
from tests.gtk_helpers import process_pending_events
from tests.sample_pdfs import make_pdf
from tests.test_annotation_menu import annotation, make_annotated_pdf
from tests.test_conversation_popover import cards, labels, message, widgets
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
    """The text of each message's card (not the card of a reply being written), out of its buttons."""
    return [own_labels(card)[-1] for card in cards(dialog) if not isinstance(card, ReplyCard)]


def own_labels(card: Gtk.Widget) -> list[str]:
    return [child.get_label() for child in widgets(card) if isinstance(child, Gtk.Label) and child.get_parent() is card]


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


def writing(dialog: ConversationDialog) -> ReplyCard:
    """The card of the reply being written (to read it again where it was seen closed)."""
    card = dialog.reply_card
    assert card is not None
    return card


def first_of(window: "PenfoldWindow") -> Annotation:
    assert window.document is not None
    return next(item for item in window.document.annotations if item.kind is Kind.COMMENT and not item.in_reply_to)


def reply_buttons(dialog: ConversationDialog) -> list[Gtk.Button]:
    return [
        widget
        for widget in widgets(dialog)
        if isinstance(widget, Gtk.Button) and widget.get_label() == "Reply" and widget.has_css_class("flat")
    ]


@pytest.fixture
def named_iban() -> Iterator[None]:
    """The name of the preferences is " Iban " meanwhile; none again afterwards."""
    settings = Gio.Settings(schema_id=config.APP_ID)
    settings.set_string("author-name", " Iban ")
    yield
    settings.reset("author-name")
    process_pending_events()


@pytest.mark.usefixtures("named_iban")
def test_reply_opens_a_card_under_the_replies_of_its_message_and_replies(conversation_window: "PenfoldWindow") -> None:
    document = conversation_window.document
    assert document is not None
    conversation_window.annotation_editing.show_conversation(first_of(conversation_window))
    process_pending_events()
    dialog = opened(conversation_window)
    first_button, _reply_button = reply_buttons(dialog)
    first_button.emit("clicked")
    process_pending_events()
    card = dialog.reply_card
    assert card is not None
    assert labels(card)[0] == "Iban"
    assert card.text_view.has_focus()
    content = dialog._scrolled.get_child()
    assert content is not None
    shown = [widget for widget in widgets(content) if widget.has_css_class("message-card")]
    assert shown.index(card) == len(shown) - 1  # After the reply to the first message: where its reply will go.
    assert not card.reply_button.get_sensitive()  # Nothing written yet.
    card.text_view.get_buffer().set_text("  Thanks  ")
    assert card.reply_button.get_sensitive()
    card.reply_button.emit("clicked")
    process_pending_events()
    assert dialog.reply_card is None
    assert texts(dialog) == ["First", LONG_TEXT, "Thanks"]
    reply = document.annotations[-1]
    assert (reply.text, reply.author, reply.in_reply_to) == ("Thanks", "Iban", first_of(conversation_window).key)
    document.undo()
    process_pending_events()
    assert texts(dialog) == ["First", LONG_TEXT]


def test_ctrl_enter_replies_and_esc_cancels(conversation_window: "PenfoldWindow") -> None:
    conversation_window.annotation_editing.show_conversation(first_of(conversation_window))
    process_pending_events()
    dialog = opened(conversation_window)
    _first_button, reply_button = reply_buttons(dialog)
    reply_button.emit("clicked")
    process_pending_events()
    card = dialog.reply_card
    assert card is not None
    card._on_key_pressed(None, Gdk.KEY_Escape, 0, Gdk.ModifierType(0))  # type: ignore[arg-type]
    process_pending_events()
    assert dialog.reply_card is None
    assert len(cards(dialog)) == 2  # The card of the reply is gone.
    reply_buttons(dialog)[1].emit("clicked")
    process_pending_events()
    card = writing(dialog)
    card.text_view.get_buffer().set_text("Line one\nLine two")
    card._on_key_pressed(None, Gdk.KEY_Return, 0, Gdk.ModifierType.CONTROL_MASK)  # type: ignore[arg-type]
    process_pending_events()
    assert texts(dialog)[-1] == "Line one\nLine two"


def test_the_reply_being_written_stays_through_a_change(conversation_window: "PenfoldWindow") -> None:
    document = conversation_window.document
    assert document is not None
    first = first_of(conversation_window)
    conversation_window.annotation_editing.show_conversation(first)
    process_pending_events()
    dialog = opened(conversation_window)
    dialog.reply_to(first)
    card = dialog.reply_card
    assert card is not None
    card.text_view.get_buffer().set_text("Half written")
    document.execute(AddAnnotations(document, [message("Meanwhile", first)]))
    process_pending_events()
    assert dialog.reply_card is card
    assert card.text == "Half written"
    assert texts(dialog) == ["First", LONG_TEXT, "Meanwhile"]


def test_without_permission_to_annotate_reply_is_greyed_out(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_annotated_pdf(tmp_path / "locked.pdf", permissions=("print_highres",)))
    window.annotation_editing.show_conversation(annotation(window, Kind.COMMENT))
    process_pending_events()
    dialog = opened(window)
    buttons = reply_buttons(dialog)
    assert buttons
    assert not any(button.get_sensitive() for button in buttons)
    dialog.reply_to(annotation(window, Kind.COMMENT))
    assert dialog.reply_card is None
