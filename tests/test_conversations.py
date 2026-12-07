"""Conversations: a message and the replies that hang from it go as a whole."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from penfold.document.annotations import LOCKED_CONTENTS_FLAG, LOCKED_FLAG, Annotation, Kind, new_annotation
from penfold.document.commands.annotations import AddAnnotations, ChangeAnnotation
from penfold.document.conversations import (
    changed_alongside,
    conversation,
    folded_replies,
    locked_conversations,
    may_change,
    may_change_text,
    may_delete,
    new_reply,
    reply_counts,
    thread,
    with_replies,
)
from penfold.document.document import OpenDocument
from tests.sample_pdfs import make_pdf

YELLOW = (1.0, 1.0, 0.0)
BLUE = (0.0, 0.0, 1.0)
A4 = (595.0, 842.0)


def comment(left: float, text: str, answering: Annotation | None = None) -> Annotation:
    made = new_annotation(Kind.COMMENT, 0, (left, 100, left + 20, 120), YELLOW, "Ana", text=text)
    return replace(made, in_reply_to=answering.key if answering else "")


@pytest.fixture
def messages() -> list[Annotation]:
    """A comment, a reply, a reply to the reply, another reply, and a comment of its own."""
    first = comment(100, "First")
    reply = comment(105, "Reply", first)
    answer = comment(110, "Answer", reply)
    other = comment(105, "Other reply", first)
    alone = comment(300, "Alone")
    return [first, alone, answer, reply, other]


def texts(annotations: list[Annotation]) -> list[str]:
    return [annotation.text for annotation in annotations]


def named(annotations: list[Annotation], text: str) -> Annotation:
    return next(annotation for annotation in annotations if annotation.text == text)


def test_a_message_goes_with_the_replies_that_hang_from_it(messages: list[Annotation]) -> None:
    assert texts(with_replies(messages, [named(messages, "Reply")])) == ["Answer", "Reply"]
    assert texts(with_replies(messages, [named(messages, "First")])) == ["First", "Answer", "Reply", "Other reply"]
    assert texts(with_replies(messages, [named(messages, "Alone")])) == ["Alone"]


def test_the_conversation_of_any_message_is_all_of_it(messages: list[Annotation]) -> None:
    whole = ["First", "Answer", "Reply", "Other reply"]
    assert texts(conversation(messages, named(messages, "Answer"))) == whole
    assert texts(conversation(messages, named(messages, "First"))) == whole
    assert texts(conversation(messages, named(messages, "Alone"))) == ["Alone"]


def test_moving_a_comment_moves_its_conversation_as_far(messages: list[Annotation]) -> None:
    first = named(messages, "First")
    moved_first = replace(first, rectangle=(130, 140, 150, 160))
    alongside = changed_alongside(messages, first, moved_first, A4)
    assert {before.text: after.rectangle for before, after in alongside} == {
        "Answer": (140, 140, 160, 160),
        "Reply": (135, 140, 155, 160),
        "Other reply": (135, 140, 155, 160),
    }


def test_colouring_a_comment_colours_its_conversation(messages: list[Annotation]) -> None:
    reply = named(messages, "Reply")
    alongside = changed_alongside(messages, reply, replace(reply, color=BLUE), A4)
    assert {before.text: after.color for before, after in alongside} == {
        "First": BLUE,
        "Answer": BLUE,
        "Other reply": BLUE,
    }
    assert all(after.managed and after.rectangle == before.rectangle for before, after in alongside)


def test_other_changes_and_other_types_do_not_go_alongside(messages: list[Annotation]) -> None:
    first = named(messages, "First")
    assert changed_alongside(messages, first, replace(first, text="Changed"), A4) == []
    square = new_annotation(Kind.RECTANGLE, 0, (0, 0, 50, 50), YELLOW, "Ana")
    reply = comment(105, "To the square", square)
    assert changed_alongside([square, reply], square, replace(square, color=BLUE), A4) == []


def test_a_change_alongside_is_one_edit(tmp_path: Path, messages: list[Annotation]) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf", page_count=1))
    document.execute(AddAnnotations(document, messages))
    first = named(document.annotations, "First")
    blue = replace(first, color=BLUE)
    document.execute(ChangeAnnotation(document, first, blue, changed_alongside(document.annotations, first, blue, A4)))
    colors = {annotation.text: annotation.color for annotation in document.annotations}
    assert colors == {"First": BLUE, "Alone": YELLOW, "Answer": BLUE, "Reply": BLUE, "Other reply": BLUE}
    document.undo()
    assert {annotation.color for annotation in document.annotations} == {YELLOW}


def test_the_replies_of_a_comment_fold_into_its_icon(messages: list[Annotation]) -> None:
    assert texts(folded_replies(messages)) == ["Answer", "Reply", "Other reply"]


def test_replies_to_another_type_show_on_their_own() -> None:
    highlight = new_annotation(Kind.HIGHLIGHT, 0, (0, 0, 50, 10), YELLOW, "Ana")
    reply = comment(105, "On the highlight", highlight)
    answer = comment(110, "On the reply", reply)
    assert folded_replies([highlight, reply, answer]) == []


def test_the_document_shows_the_first_comment_of_each_conversation(tmp_path: Path, messages: list[Annotation]) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf", page_count=1))
    document.execute(AddAnnotations(document, messages))
    assert texts(document.shown_annotations) == ["First", "Alone"]
    assert document.left_out_by_poppler == []  # Penfold draws its own.


def test_each_conversation_counts_its_replies(messages: list[Annotation]) -> None:
    assert reply_counts(messages) == {named(messages, "First").key: 3}


def test_a_thread_reads_each_message_before_its_replies_oldest_first(messages: list[Annotation]) -> None:
    read = [(message.text, depth) for message, depth in thread(messages, named(messages, "Answer"))]
    assert read == [("First", 0), ("Reply", 1), ("Answer", 2), ("Other reply", 1)]
    assert [(message.text, depth) for message, depth in thread(messages, named(messages, "Alone"))] == [("Alone", 0)]


def test_a_thread_puts_the_replies_with_no_date_last() -> None:
    first = comment(100, "First")
    undated = replace(comment(105, "Undated", first), created=None)
    late = replace(comment(105, "Late", first), created=datetime(2026, 12, 6, 12, tzinfo=UTC))
    early = replace(comment(105, "Early", first), created=datetime(2026, 12, 6, 9, tzinfo=UTC))
    read = [message.text for message, _depth in thread([undated, late, first, early], first)]
    assert read == ["First", "Early", "Late", "Undated"]


def test_a_reply_to_another_type_is_a_thread_of_its_own() -> None:
    highlight = new_annotation(Kind.HIGHLIGHT, 0, (0, 0, 50, 10), YELLOW, "Ana")
    reply = comment(105, "On the highlight", highlight)
    answer = comment(110, "On the reply", reply)
    assert thread([highlight, reply, answer], reply) == [(reply, 0)]


def test_a_new_reply_goes_a_step_down_the_staircase_with_the_colour_of_the_first(messages: list[Annotation]) -> None:
    first = named(messages, "First")
    blue_first = replace(first, color=BLUE)
    annotations = [blue_first if item is first else item for item in messages]
    reply = new_reply(annotations, blue_first, "Thanks", "Luis", A4)
    assert (reply.kind, reply.text, reply.author, reply.color) == (Kind.COMMENT, "Thanks", "Luis", BLUE)
    assert reply.in_reply_to == first.key
    assert reply.rectangle == (115.0, 105.0, 135.0, 125.0)  # From the last icon, the answer at 110, not from the first.
    again = new_reply([*annotations, reply], blue_first, "And again", "Luis", A4)
    assert again.rectangle == (120.0, 110.0, 140.0, 130.0)  # Two replies to the same message do not fall on one place.


def test_a_new_reply_stays_inside_its_page() -> None:
    first = replace(comment(100, "First"), rectangle=(570.0, 820.0, 590.0, 840.0))
    reply = new_reply([first], first, "Reply", "", A4)
    assert reply.rectangle == (575.0, 822.0, 595.0, 842.0)
    assert reply.author == "Penfold"  # As every annotation made without a name in the preferences.


def test_only_the_author_may_change_a_text_and_a_message_without_one_is_everyones() -> None:
    message = comment(100, "Hello")  # By Ana.
    assert may_change_text(message, " Ana ")
    assert not may_change_text(message, "Luis")
    assert may_change_text(replace(message, author="  "), "Luis")


def locking(annotations: list[Annotation], text: str, flags: int = LOCKED_FLAG) -> list[Annotation]:
    """The annotations with the one of a text locked (the flags given)."""
    return [replace(item, flags=flags) if item.text == text else item for item in annotations]


def test_a_lock_in_a_branch_keeps_it_from_being_deleted(messages: list[Annotation]) -> None:
    held = locking(messages, "Answer")
    assert [may_delete(held, named(held, text)) for text in ("First", "Reply", "Answer")] == [False, False, False]
    assert [may_delete(held, named(held, text)) for text in ("Other reply", "Alone")] == [True, True]


def test_a_lock_in_a_conversation_keeps_its_comments_from_moving(messages: list[Annotation]) -> None:
    held = locking(messages, "Answer")
    assert not any(may_change(held, named(held, text)) for text in ("First", "Reply", "Answer", "Other reply"))
    assert may_change(held, named(held, "Alone"))
    assert all(may_change(messages, item) and may_delete(messages, item) for item in messages)  # No lock, no limit.


def test_a_lock_of_the_text_alone_only_keeps_the_text(messages: list[Annotation]) -> None:
    held = locking(messages, "Reply", LOCKED_CONTENTS_FLAG)
    reply = named(held, "Reply")
    assert (reply.locked, reply.text_locked) == (False, True)
    assert may_delete(held, reply)
    assert may_change(held, reply)
    first = named(locking(messages, "First"), "First")
    assert (first.locked, first.text_locked) == (True, True)  # A lock holds its text too.


def test_a_conversation_with_a_lock_in_a_reply_is_known_by_its_first(messages: list[Annotation]) -> None:
    assert locked_conversations(messages) == set()
    held = locking(messages, "Answer", LOCKED_CONTENTS_FLAG)
    assert locked_conversations(held) == {named(held, "First").key}
    assert locked_conversations(locking(messages, "First")) == set()  # Its own lock: its row shows it already.
