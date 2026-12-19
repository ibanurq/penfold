"""The conversation of a comment, in a popover while the pointer rests on its icon."""

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gtk

from penfold.document.annotations import LOCKED_CONTENTS_FLAG, LOCKED_FLAG, Annotation, Kind, new_annotation
from penfold.document.commands.annotations import AddAnnotations
from penfold.ui.annotation_icons import LOCK_ICON
from penfold.ui.conversation_popover import (
    HOVER_MILLISECONDS,
    MESSAGE_CHARACTERS,
    MESSAGE_LINES,
    conversation_content,
    fitting_content,
    shortened,
    written_on,
)
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import make_pdf
from tests.test_document_window import open_and_wait, window
from tests.test_shape_drawing import widget_point

if TYPE_CHECKING:
    from penfold.ui.document_view import DocumentView
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]

YELLOW = (1.0, 1.0, 0.0)


def message(text: str, answering: Annotation | None = None, author: str = "Ana") -> Annotation:
    made = new_annotation(Kind.COMMENT, 0, (190, 290, 210, 310), YELLOW, author, text=text)
    return replace(made, in_reply_to=answering.key if answering else "")


def widgets(root: Gtk.Widget) -> Iterator[Gtk.Widget]:
    yield root
    child = root.get_first_child()
    while child is not None:
        yield from widgets(child)
        child = child.get_next_sibling()


def cards(root: Gtk.Widget) -> list[Gtk.Widget]:
    return [widget for widget in widgets(root) if widget.has_css_class("message-card")]


def labels(root: Gtk.Widget) -> list[str]:
    return [widget.get_label() for widget in widgets(root) if isinstance(widget, Gtk.Label)]


def depth(card: Gtk.Widget, content: Gtk.Widget) -> int:
    """How many indented branches a card is in."""
    count, parent = 0, card.get_parent()
    while parent is not None and parent is not content:
        count += any(isinstance(child, Gtk.Separator) for child in widgets(parent) if child.get_parent() is parent)
        parent = parent.get_parent()
    return count


def test_a_long_message_is_cut() -> None:
    assert shortened("Check this\r\nand that\n") == "Check this\nand that"
    many_lines = "\n".join(f"Line {number}" for number in range(1, 15))
    assert shortened(many_lines) == "\n".join(f"Line {number}" for number in range(1, MESSAGE_LINES + 1)) + "…"
    one_long_line = "word " * 200
    assert shortened(one_long_line) == one_long_line[:MESSAGE_CHARACTERS].rstrip() + "…"


def test_the_date_has_the_whole_year_and_the_time_of_the_reader() -> None:
    written = written_on(datetime(2026, 12, 6, 5, 12).astimezone())
    assert "2026" in written
    assert written.endswith("05:12")


@pytest.mark.parametrize(("zone", "first_time", "last_time"), [("CET-1", "01:00", "23:59"), ("EST5", "00:00", "18:59")])
def test_a_date_that_cannot_be_in_the_reader_s_time_is_written_as_it_is(
    time_zone: Callable[[str], None], zone: str, first_time: str, last_time: str
) -> None:
    """The first moment of the year 1 is in the year 0 west of UTC, the last of 9999 in 10000 east: out of GLib's."""
    time_zone(zone)
    assert written_on(datetime(1, 1, 1, tzinfo=UTC)).endswith(first_time)
    last = written_on(datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC))
    assert "9999" in last
    assert last.endswith(last_time)


def test_each_message_has_a_card_and_the_replies_are_indented() -> None:
    first = message("First")
    reply = message("Reply", first, "Luis")
    answer = message("Answer", reply)
    content = conversation_content([(first, 0), (reply, 1), (answer, 2)])
    found = cards(content)
    assert len(found) == 3
    assert [depth(card, content) for card in found] == [0, 1, 2]
    assert labels(found[1])[0] == "Luis"
    assert labels(found[1])[-1] == "Reply"


def test_a_message_with_no_text_or_author_shows_what_it_has() -> None:
    bare = replace(message("", author="Ana"), author="", created=None, modified=None)
    (card,) = cards(conversation_content([(bare, 0)]))
    assert labels(card) == [""]  # The author's place, empty.


def test_what_does_not_fit_is_counted_in_a_last_line() -> None:
    first = message("First\n" * 8)
    replies = [(message(f"Reply {number}\n" * 8, first), 1) for number in range(6)]
    messages = [(first, 0), *replies]
    whole = fitting_content(messages, 10_000)
    assert len(cards(whole)) == len(messages)
    short = fitting_content(messages, 400)
    shown = len(cards(short))
    assert 1 <= shown < len(messages)
    left_out = len(messages) - shown
    assert labels(short)[-1] == f"and {left_out} more replies; double-click to open the comment"
    assert len(cards(fitting_content(messages, 1))) == 1  # The first, at least.


def opened(view: "DocumentView") -> bool:
    popover = view.conversation_hover.popover
    return popover is not None and popover.get_visible()


@pytest.fixture
def conversation_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf", page_count=1))
    assert window.document is not None
    first = message("First")
    window.document.execute(AddAnnotations(window.document, [first, message("Reply", first, "Luis")]))
    process_pending_events()
    return window


def test_resting_on_a_comment_opens_its_conversation_and_leaving_closes_it(
    conversation_window: "PenfoldWindow",
) -> None:
    view = conversation_window.document_view
    hover = view.conversation_hover
    hover.point_at(view.view_pointer.comment_at(*widget_point(conversation_window, 0, 200, 300)))
    assert not opened(view)  # Not at once: after a moment.
    wait_until(lambda: opened(view), timeout=HOVER_MILLISECONDS / 1000 + 5)
    popover = hover.popover
    assert popover is not None
    assert [labels(card)[-1] for card in cards(popover)] == ["First", "Reply"]
    view.view_pointer._on_leave(None)  # type: ignore[arg-type]
    process_pending_events()
    assert hover.popover is None


def test_a_click_or_a_change_closes_the_conversation(conversation_window: "PenfoldWindow") -> None:
    view = conversation_window.document_view
    hover = view.conversation_hover
    point = widget_point(conversation_window, 0, 200, 300)
    hover.point_at(view.view_pointer.comment_at(*point))
    wait_until(lambda: opened(view), timeout=HOVER_MILLISECONDS / 1000 + 5)
    view.view_pointer._on_pressed(None, 1, *point)  # type: ignore[arg-type]
    assert hover.popover is None
    hover.point_at(view.view_pointer.comment_at(*point))
    view.annotations_changed()  # Before it opens: it does not open.
    process_pending_events()
    assert (hover.popover, hover._timer) == (None, 0)


def test_off_the_icon_nothing_opens(conversation_window: "PenfoldWindow") -> None:
    view = conversation_window.document_view
    assert view.view_pointer.comment_at(*widget_point(conversation_window, 0, 250, 300)) is None


def red_locks(root: Gtk.Widget) -> list[Gtk.Image]:
    return [
        widget
        for widget in widgets(root)
        if isinstance(widget, Gtk.Image) and widget.get_icon_name() == LOCK_ICON and widget.has_css_class("error")
    ]


def test_a_message_with_a_lock_has_a_red_lock_after_its_author() -> None:
    first = message("First")
    locked = replace(message("Locked", first, "Luis"), flags=LOCKED_FLAG)
    text_locked = replace(message("Its text locked", first), flags=LOCKED_CONTENTS_FLAG)
    content = conversation_content([(first, 0), (locked, 1), (text_locked, 1)])
    plain, held, text_held = cards(content)
    assert (red_locks(plain), len(red_locks(held)), len(red_locks(text_held))) == ([], 1, 1)
    (lock,) = red_locks(held)
    header = lock.get_parent()
    assert header is not None
    author = header.get_first_child()
    assert isinstance(author, Gtk.Label)
    assert (author.get_label(), author.get_next_sibling()) == ("Luis", lock)
