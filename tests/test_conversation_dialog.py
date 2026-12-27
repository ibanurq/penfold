"""The "Comment" dialogue: a comment and its replies, opened from its menu or with a double click on its icon."""

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw, Gdk, Gio, Graphene, Gtk

from penfold import config
from penfold.document.annotations import LOCKED_FLAG, Annotation, Kind
from penfold.document.commands.annotations import AddAnnotations, DeleteAnnotations
from penfold.ui.dialogs.conversation_dialog import CONTENT_WIDTH, ConversationDialog, WritingCard
from tests.gtk_helpers import process_pending_events, wait_until, wait_until_stable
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
    return [own_labels(card)[-1] for card in cards(dialog) if not isinstance(card, WritingCard)]


def own_labels(card: Gtk.Widget) -> list[str]:
    return [child.get_label() for child in widgets(card) if isinstance(child, Gtk.Label) and child.get_parent() is card]


def opened(window: "PenfoldWindow") -> ConversationDialog:
    dialog = window.annotation_editing.conversation
    assert dialog is not None
    return dialog


def test_a_double_click_on_the_icon_opens_the_whole_conversation(conversation_window: "PenfoldWindow") -> None:
    view = conversation_window.document_view
    view.view_pointer._on_pressed(None, 2, *widget_point(conversation_window, 0, 200, 300))  # type: ignore[arg-type]
    process_pending_events()
    dialog = opened(conversation_window)
    assert dialog.get_title() == "Comment"
    assert texts(dialog) == ["First", LONG_TEXT]  # The text whole, not cut as in the popover.
    assert view.selection is None


def test_a_double_click_elsewhere_selects_a_word_as_before(conversation_window: "PenfoldWindow") -> None:
    conversation_window.document_view.view_pointer._on_pressed(None, 2, *widget_point(conversation_window, 0, 400, 500))  # type: ignore[arg-type]
    process_pending_events()
    assert conversation_window.annotation_editing.conversation is None


def test_open_conversation_in_the_menu_of_a_comment(conversation_window: "PenfoldWindow") -> None:
    view = conversation_window.document_view
    view.view_pointer._ask_for_menu(*widget_point(conversation_window, 0, 200, 300))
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


def writing(dialog: ConversationDialog) -> WritingCard:
    """The card of the reply being written (to read it again where it was seen closed)."""
    card = dialog.writing_card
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
    """The name of the preferences is " Alex " meanwhile; none again afterwards."""
    settings = Gio.Settings(schema_id=config.APP_ID)
    settings.set_string("author-name", " Alex ")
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
    card = dialog.writing_card
    assert card is not None
    assert labels(card)[0] == "Alex"
    assert dialog.get_focus() is card.text_view
    content = dialog._scrolled.get_child()
    assert content is not None
    shown = [widget for widget in widgets(content) if widget.has_css_class("message-card")]
    assert shown.index(card) == len(shown) - 1  # After the reply to the first message: where its reply will go.
    assert not card.apply_button.get_sensitive()  # Nothing written yet.
    card.text_view.get_buffer().set_text("  Thanks  ")
    assert card.apply_button.get_sensitive()
    card.apply_button.emit("clicked")
    process_pending_events()
    assert dialog.writing_card is None
    assert texts(dialog) == ["First", LONG_TEXT, "Thanks"]
    reply = document.annotations[-1]
    assert (reply.text, reply.author, reply.in_reply_to) == ("Thanks", "Alex", first_of(conversation_window).key)
    assert reply.subject == "Comment"  # The title other programs show over it.
    document.undo()
    process_pending_events()
    assert texts(dialog) == ["First", LONG_TEXT]


def test_its_height_follows_the_card_of_a_reply_and_its_width_stays(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf", page_count=1))
    assert window.document is not None
    alone = message("Alone")
    window.document.execute(AddAnnotations(window.document, [alone]))
    process_pending_events()
    window.annotation_editing.show_conversation(alone)
    dialog = opened(window)
    sheet = dialog.get_child()
    assert sheet is not None

    def size() -> tuple[int, int]:
        return sheet.get_width(), sheet.get_height()

    wait_until_stable(size)
    width, height = size()
    assert width == CONTENT_WIDTH
    dialog.reply_to(alone)
    wait_until_stable(size)
    assert size()[0] == CONTENT_WIDTH
    assert size()[1] > height  # Taller: the comment answered is still seen over the card of the reply.
    dialog.cancel()
    wait_until_stable(size)
    assert size() == (width, height)


def test_ctrl_enter_replies_and_esc_cancels(conversation_window: "PenfoldWindow") -> None:
    conversation_window.annotation_editing.show_conversation(first_of(conversation_window))
    process_pending_events()
    dialog = opened(conversation_window)
    _first_button, reply_button = reply_buttons(dialog)
    reply_button.emit("clicked")
    process_pending_events()
    card = dialog.writing_card
    assert card is not None
    card._on_key_pressed(None, Gdk.KEY_Escape, 0, Gdk.ModifierType(0))  # type: ignore[arg-type]
    process_pending_events()
    assert dialog.writing_card is None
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
    card = dialog.writing_card
    assert card is not None
    card.text_view.get_buffer().set_text("Half written")
    document.execute(AddAnnotations(document, [message("Meanwhile", first)]))
    process_pending_events()
    assert dialog.writing_card is card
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
    assert dialog.writing_card is None


def footers(dialog: ConversationDialog) -> list[Gtk.Widget]:
    """The row of buttons under each message's card, where its menu's actions are."""
    return [
        parent
        for widget in widgets(dialog)
        if isinstance(widget, Gtk.MenuButton) and (parent := widget.get_parent()) is not None
    ]


@pytest.mark.usefixtures("named_iban")
def test_only_the_author_changes_a_text_and_anyone_deletes(conversation_window: "PenfoldWindow") -> None:
    document = conversation_window.document
    assert document is not None
    first = first_of(conversation_window)
    document.execute(AddAnnotations(document, [message("Mine", first, "Alex")]))
    conversation_window.annotation_editing.show_conversation(first)
    process_pending_events()
    dialog = opened(conversation_window)
    ana, luis, mine = footers(dialog)
    for others in (ana, luis):
        others.activate_action("message.edit-text", None)  # Greyed out: nothing happens.
        assert dialog.writing_card is None
    mine.activate_action("message.edit-text", None)
    card = dialog.writing_card
    assert card is not None
    assert (dialog.editing is not None, card.text) == (True, "Mine")
    card.text_view.get_buffer().set_text("Mine, changed")
    card.apply_button.emit("clicked")
    process_pending_events()
    assert texts(dialog) == ["First", LONG_TEXT, "Mine, changed"]
    assert dialog._undo_or_redo(redo=False)  # Ctrl+Z, with the dialogue open.
    process_pending_events()
    assert texts(dialog) == ["First", LONG_TEXT, "Mine"]
    assert dialog._undo_or_redo(redo=True)
    process_pending_events()
    assert texts(dialog) == ["First", LONG_TEXT, "Mine, changed"]


def test_the_cursor_goes_to_the_reply_also_before_the_next_frame(conversation_window: "PenfoldWindow") -> None:
    """Reply replaces the cards, the focused button among them; the cursor goes to the new card all the same."""
    first = first_of(conversation_window)
    conversation_window.annotation_editing.show_conversation(first)
    dialog = opened(conversation_window)
    wait_until(lambda: isinstance(dialog.get_focus(), Gtk.Button))  # Its own focus, on the first Reply.
    dialog.reply_to(first)
    dialog._focus_writing()  # What reply_to leaves for later, here before GTK's next frame.
    assert dialog.get_focus() is writing(dialog).text_view


def test_ctrl_z_while_writing_undoes_what_was_written(conversation_window: "PenfoldWindow") -> None:
    document = conversation_window.document
    assert document is not None
    first = first_of(conversation_window)
    conversation_window.annotation_editing.show_conversation(first)
    process_pending_events()
    dialog = opened(conversation_window)
    dialog.reply_to(first)
    process_pending_events()
    card = writing(dialog)
    assert dialog.get_focus() is card.text_view
    card.text_view.get_buffer().insert_interactive_at_cursor("Typed", -1, True)  # As typed, to be undone.
    edits = document.can_undo
    dialog._undo_or_redo(redo=False)
    process_pending_events()
    assert card.text == ""  # The box's own undo.
    assert (document.can_undo, len(cards(dialog))) == (edits, 3)


def test_deleting_a_reply_keeps_the_dialogue_open_with_its_notice(conversation_window: "PenfoldWindow") -> None:
    from penfold.ui.annotation_editing import deleted_notice, message_deleted_notice

    assert message_deleted_notice(reply=True, replies=0) == "Reply deleted"
    assert message_deleted_notice(reply=True, replies=2) == "Reply deleted, with 2 replies"
    assert message_deleted_notice(reply=False, replies=1) == "Comment deleted, with 1 reply"
    assert deleted_notice(1, 0) == "Annotation deleted"
    assert deleted_notice(1, 3) == "Annotation deleted, with 3 replies"
    assert deleted_notice(2, 1) == "2 annotations deleted, with 1 reply"
    assert deleted_notice(2, 1, 3) == "2 annotations deleted, with 1 reply; 3 locked ones were not"
    document = conversation_window.document
    assert document is not None
    first = first_of(conversation_window)
    conversation_window.annotation_editing.show_conversation(first)
    process_pending_events()
    dialog = opened(conversation_window)
    _first, reply = footers(dialog)
    reply.activate_action("message.delete", None)
    process_pending_events()
    assert opened(conversation_window) is dialog
    assert texts(dialog) == ["First"]
    toast = conversation_window._edit_toast
    assert toast is not None
    assert toast[0].get_title() == "Reply deleted"
    assert dialog._undo_or_redo(redo=False)
    process_pending_events()
    assert texts(dialog) == ["First", LONG_TEXT]
    footers(dialog)[0].activate_action("message.delete", None)  # The first: the whole conversation.
    process_pending_events()
    assert conversation_window.annotation_editing.conversation is None
    toast = conversation_window._edit_toast
    assert toast is not None
    assert toast[0].get_title() == "Comment deleted, with 1 reply"
    assert not [item for item in document.annotations if item.kind is Kind.COMMENT]


@pytest.mark.parametrize("annotating", [False, True], ids=["reading", "with the annotation bar"])
def test_its_notices_are_where_those_of_the_window(annotating: bool, conversation_window: "PenfoldWindow") -> None:
    """At its bottom, over the dialogue, so that Undo can be clicked; and they stay when the dialogue closes."""
    window = conversation_window
    window.annotation_toolbar.set_visible(annotating)
    window.annotation_editing.show_conversation(first_of(window))
    process_pending_events()
    dialog = opened(window)
    footers(dialog)[1].activate_action("message.delete", None)
    over_dialog = undo_place(window, dialog.toast_overlay)
    dialog.close()
    wait_until(lambda: window.annotation_editing.conversation is None)
    assert undo_place(window, window.toast_overlay) == over_dialog
    toast = window._edit_toast
    assert toast is not None
    assert toast[0].get_title() == "Reply deleted"
    toast[0].emit("button-clicked")
    process_pending_events()
    assert window.document is not None
    assert LONG_TEXT in [item.text for item in window.document.annotations]


def undo_place(window: "PenfoldWindow", overlay: Adw.ToastOverlay) -> tuple[float, float]:
    """Where the Undo button of the notice in an overlay is in the window, once still: a click there gets to it."""
    process_pending_events()
    button = next(child for child in widgets(overlay) if isinstance(child, Gtk.Button) and child.get_label() == "_Undo")

    def centre() -> tuple[float, float]:
        middle = Graphene.Point().init(button.get_width() / 2, button.get_height() / 2)
        placed, point = button.compute_point(window, middle)
        assert placed
        return point.x, point.y

    wait_until_stable(centre)
    clicked = window.pick(*centre(), Gtk.PickFlags.DEFAULT)
    assert clicked is not None
    assert clicked is button or clicked.is_ancestor(button)
    return centre()


@pytest.mark.usefixtures("named_iban")
def test_a_locked_message_is_answered_but_not_changed_nor_deleted(conversation_window: "PenfoldWindow") -> None:
    document = conversation_window.document
    assert document is not None
    first = first_of(conversation_window)
    locked = replace(message("Mine, locked", first, "Alex"), flags=LOCKED_FLAG)
    document.execute(AddAnnotations(document, [locked]))
    conversation_window.annotation_editing.show_conversation(first)
    process_pending_events()
    dialog = opened(conversation_window)
    head, luis, mine = footers(dialog)
    mine.activate_action("message.edit-text", None)  # Its own, but locked: greyed out.
    assert dialog.writing_card is None
    for held in (mine, head):  # The first goes with the locked reply.
        held.activate_action("message.delete", None)
        process_pending_events()
        assert len(texts(dialog)) == 3
    luis.activate_action("message.delete", None)  # Nothing locked hangs from it.
    process_pending_events()
    assert texts(dialog) == ["First", "Mine, locked"]
    assert all(button.get_sensitive() for button in reply_buttons(dialog))
    dialog.reply_to(locked)
    assert dialog.writing_card is not None


def test_lock_in_the_menu_of_a_message_puts_and_takes_its_lock(conversation_window: "PenfoldWindow") -> None:
    document = conversation_window.document
    assert document is not None
    first = first_of(conversation_window)
    conversation_window.annotation_editing.show_conversation(first)
    process_pending_events()
    dialog = opened(conversation_window)
    menus = [widget for widget in widgets(dialog) if isinstance(widget, Gtk.MenuButton)]
    assert [_lock_label(menu) for menu in menus] == ["_Lock", "_Lock"]
    footers(dialog)[1].activate_action("message.lock", None)
    process_pending_events()
    reply = next(item for item in document.annotations if item.in_reply_to)
    assert reply.locked
    menus = [widget for widget in widgets(dialog) if isinstance(widget, Gtk.MenuButton)]
    assert [_lock_label(menu) for menu in menus] == ["_Lock", "_Unlock"]
    footers(dialog)[0].activate_action("message.delete", None)  # Greyed out now: it would take the locked reply.
    process_pending_events()
    assert len(texts(dialog)) == 2
    assert dialog._undo_or_redo(redo=False)
    process_pending_events()
    assert not any(item.locked for item in document.annotations)


def _lock_label(menu: Gtk.MenuButton) -> str:
    """The label of the lock's item in the menu of a message."""
    model = menu.get_menu_model()
    assert model is not None
    section = model.get_item_link(0, "section")
    assert section is not None
    label = section.get_item_attribute_value(1, "label", None)
    assert label is not None
    return label.get_string()
