"""A comment's conversation, to read while the pointer rests on its icon: a card for each message, in a popover.

It opens a moment after the pointer stops on the icon, pointing at it, and closes when the pointer leaves it or the
reader clicks, scrolls or types. Each card has the author, the date and the text, cut if long; the replies go under
the message they answer, indented with a line. A comment without replies is a conversation of one card. What does
not fit in the view is counted in a last line, which says how to read it all: a double click opens the conversation
(ui/dialogs/conversation_dialog.py, whose cards are these, with their whole text).
"""

import locale
import math
from collections.abc import Callable, Sequence
from datetime import datetime
from gettext import ngettext

from gi.repository import Gdk, GLib, Gtk, Pango

from penfold.document.annotations import Annotation
from penfold.ui.annotation_icons import lock_image

# A message shows at most this many lines and characters, then "…".
MESSAGE_LINES = 10
MESSAGE_CHARACTERS = 500
# How long the pointer rests on an icon before its conversation opens, as a tooltip does.
HOVER_MILLISECONDS = 500
# The width of the cards, in pixels: narrow, for a comment alone is what is usual, and it covers little of the page.
CARDS_WIDTH = 260
# Room kept between the popover and the edges of the view, for its arrow, its padding and its shadow.
ROOM_MARGIN = 48
SPACING = 6

# What a conversation shows: each message with how deep it answers (0: the first), and the icon it points at.
Messages = list[tuple[Annotation, int]]
Conversation = tuple[Messages, Gdk.Rectangle]
# What goes under each message's card, if anything (the dialogue's buttons).
Footer = Callable[[Annotation], Gtk.Widget]


def shortened(text: str) -> str:
    """A message for its card: cut after some lines, and some characters for a long line, with "…"."""
    lines = text.strip().splitlines()
    whole = "\n".join(lines)
    short = "\n".join(lines[:MESSAGE_LINES])[:MESSAGE_CHARACTERS].rstrip()
    return whole if short == whole else short + "…"


def written_on(when: datetime) -> str:
    """The date and time of a message, in the reader's time and the date format of their region, the year whole."""
    pattern = locale.nl_langinfo(locale.D_FMT).replace("%y", "%Y") or "%x"
    moment = GLib.DateTime.new_from_unix_local(math.floor(when.timestamp()))
    return (moment.format(f"{pattern} %R") if moment is not None else None) or ""


def message_card(message: Annotation, whole: bool = False, footer: Footer | None = None) -> Gtk.Widget:
    """A card with who wrote a message, when, and what (only what it has): cut if long, or whole; and its footer.

    A red lock follows the author of a message with a lock.
    """
    header = Gtk.Box(spacing=6)
    author = Gtk.Label(label=message.author, xalign=0, ellipsize=Pango.EllipsizeMode.END)
    author.add_css_class("heading")
    header.append(author)
    if message.has_lock:
        header.append(lock_image())
    when = message.created or message.modified
    if when is not None:
        date = Gtk.Label(label=written_on(when), xalign=1, hexpand=True, margin_start=6)
        date.add_css_class("caption")
        date.add_css_class("dim-label")
        header.append(date)
    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    card.add_css_class("card")
    card.add_css_class("message-card")
    card.append(header)
    if message.text.strip():
        # The cards set the width; the text wraps to it.
        text = Gtk.Label(
            label=message.text.strip() if whole else shortened(message.text),
            xalign=0,
            wrap=True,
            wrap_mode=Pango.WrapMode.WORD_CHAR,
            max_width_chars=1,
        )
        card.append(text)
    if footer is not None:
        card.append(footer(message))
    return card


def conversation_content(
    messages: Sequence[tuple[Annotation | Gtk.Widget, int]],
    more: int = 0,
    *,
    whole: bool = False,
    footer: Footer | None = None,
) -> Gtk.Box:
    """The cards of some messages, as they are read, and a last line counting the ones left out, if any.

    Their texts cut, at the width of the popover; or whole, as wide as they are given, each with its footer. A widget
    among the messages goes as it is, in its place (the card where a reply is written).
    """
    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=SPACING, width_request=-1 if whole else CARDS_WIDTH)
    holders = [content]  # The box of the cards of each depth, along the branch being read.
    for message, depth in messages:
        del holders[depth + 1 :]
        if depth == len(holders):  # The first reply to the message before: under it, indented with a line.
            replies = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=SPACING, hexpand=True)
            branch = Gtk.Box(spacing=10, margin_start=6)
            branch.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
            branch.append(replies)
            holders[-1].append(branch)
            holders.append(replies)
        card = message if isinstance(message, Gtk.Widget) else message_card(message, whole, footer)
        holders[depth].append(card)
    if more:
        left_out = Gtk.Label(
            label=ngettext(
                "and {count} more message; double-click to open the conversation",
                "and {count} more messages; double-click to open the conversation",
                more,
            ).format(count=more),
            xalign=0,
            wrap=True,
            max_width_chars=1,
        )
        left_out.add_css_class("dim-label")
        content.append(left_out)
    return content


def fitting_content(messages: Messages, room: int) -> Gtk.Box:
    """The cards of as many messages as fit in a height (at least the first), and how many more there are."""
    content = conversation_content(messages)
    shown = len(messages)
    while shown > 1 and _height(content) > room:
        shown -= 1
        content = conversation_content(messages[:shown], len(messages) - shown)
    return content


def _height(content: Gtk.Widget) -> int:
    _minimum, natural, _minimum_baseline, _natural_baseline = content.measure(Gtk.Orientation.VERTICAL, CARDS_WIDTH)
    return natural


class ConversationHover:
    """Opens the conversation of the comment the pointer rests on, over a view, and closes it."""

    def __init__(self, view: Gtk.Widget, describe: Callable[[Annotation], Conversation | None]) -> None:
        """Watch a view; describe gives the messages of a comment and where its icon is in the view (None: nothing)."""
        self._view = view
        self._describe = describe
        self.popover: Gtk.Popover | None = None
        self._comment: Annotation | None = None
        self._timer = 0

    def point_at(self, comment: Annotation | None) -> None:
        """The pointer is on a comment's icon (None: on none): its conversation opens after a moment."""
        if comment is self._comment:
            return
        self.close()
        self._comment = comment
        if comment is not None:
            self._timer = GLib.timeout_add(HOVER_MILLISECONDS, self._open)

    def close(self) -> None:
        """Close the conversation, or forget the one about to open."""
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        self._comment = None
        if self.popover is not None:
            self.popover.popdown()

    def _open(self) -> bool:
        self._timer = 0
        if self._comment is None or self._view.get_root() is None:  # The window was closed meanwhile.
            return GLib.SOURCE_REMOVE
        described = self._describe(self._comment)
        if described is None:
            return GLib.SOURCE_REMOVE
        messages, place = described
        if not any(message.text.strip() for message, _depth in messages):
            return GLib.SOURCE_REMOVE
        room = max(place.y, self._view.get_height() - place.y - place.height) - ROOM_MARGIN
        popover = Gtk.Popover(
            child=fitting_content(messages, room), autohide=False, can_focus=False, position=Gtk.PositionType.BOTTOM
        )
        popover.set_parent(self._view)
        popover.set_pointing_to(place)
        popover.connect("closed", self._on_closed)
        self.popover = popover
        popover.popup()
        return GLib.SOURCE_REMOVE

    def _on_closed(self, popover: Gtk.Popover) -> None:
        if popover is self.popover:
            self.popover = None
        GLib.idle_add(popover.unparent)  # Once it has finished closing.
