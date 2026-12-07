"""The "Conversation" dialogue: a comment's conversation, a card for each message with its whole text, to reply.

It opens from Open Conversation… in a comment's menu (on the page or in the Annotations view) and with a double click
on its icon. The cards are those of the popover shown while the pointer rests on the icon (ui/conversation_popover.py):
the author, the date and the text, the replies under the message they answer, indented with a line. Here the text is
whole, and the cards scroll when they do not fit. It follows the changes of the document while it is open, and closes
if the conversation is no longer there.

Each card has Reply (greyed out when the PDF does not allow annotating). It opens a card where the reply will go,
the last of the replies to that message: the reader's name, a box of several lines, Cancel and Reply. Enter starts a
new line, Ctrl+Enter replies, Esc cancels; Reply is greyed out while the text is blank. Replying to another message
moves that card there, with what was written.
"""

from collections.abc import Callable
from gettext import gettext as _

from gi.repository import Adw, Gdk, GLib, Gtk, Pango

from penfold.document.annotations import Annotation
from penfold.ui.conversation_popover import Messages, conversation_content

# Narrow, as the popover: a comment alone is what is usual (decided by the user: about 60 % of 540).
CONTENT_WIDTH = 320
MARGIN = 12
# The box where a reply is written: its height at first, and at most, before it scrolls.
REPLY_HEIGHT = 64
REPLY_MAX_HEIGHT = 200


class ReplyCard(Gtk.Box):
    """The card where a reply is written: the reader's name, the box, Cancel and Reply."""

    __gtype_name__ = "PenfoldReplyCard"

    def __init__(self, author: str, on_reply: Callable[[str], None], on_cancel: Callable[[], None]) -> None:
        """Create the card; on_reply gets the text, stripped, and on_cancel is called on Cancel or Esc."""
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add_css_class("card")
        self.add_css_class("message-card")
        self._on_reply = on_reply
        self._on_cancel = on_cancel
        name = Gtk.Label(label=author, xalign=0, ellipsize=Pango.EllipsizeMode.END)
        name.add_css_class("heading")
        self.append(name)
        self.text_view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False)
        self.text_view.add_css_class("comment-text")
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key_pressed)
        self.text_view.add_controller(keys)
        scrolled = Gtk.ScrolledWindow(
            child=self.text_view,
            min_content_height=REPLY_HEIGHT,
            max_content_height=REPLY_MAX_HEIGHT,
            propagate_natural_height=True,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
        )
        scrolled.add_css_class("card")
        self.append(scrolled)
        cancel = Gtk.Button(label=_("_Cancel"), use_underline=True)
        cancel.connect("clicked", lambda _button: on_cancel())
        self.reply_button = Gtk.Button(label=_("_Reply"), use_underline=True, sensitive=False)
        self.reply_button.add_css_class("suggested-action")
        self.reply_button.connect("clicked", lambda _button: self.reply())
        buttons = Gtk.Box(spacing=6, halign=Gtk.Align.END)
        buttons.append(cancel)
        buttons.append(self.reply_button)
        self.append(buttons)
        self.text_view.get_buffer().connect("changed", lambda _buffer: self.reply_button.set_sensitive(bool(self.text)))

    @property
    def text(self) -> str:
        """The text written, without the spaces around it."""
        return self.text_view.get_buffer().props.text.strip()

    def reply(self) -> None:
        """Reply with the text written, if any."""
        if self.text:
            self._on_reply(self.text)

    def _on_key_pressed(
        self, _controller: Gtk.EventControllerKey, keyval: int, _keycode: int, state: Gdk.ModifierType
    ) -> bool:
        """Ctrl+Enter replies and Esc cancels; Enter alone starts a new line, as in any box of several lines."""
        if keyval in {Gdk.KEY_Return, Gdk.KEY_KP_Enter} and state & Gdk.ModifierType.CONTROL_MASK:
            self.reply()
            return True
        if keyval == Gdk.KEY_Escape:
            self._on_cancel()
            return True
        return False


class ConversationDialog(Adw.Dialog):
    """Shows the messages of a conversation and lets the reader reply to any of them."""

    __gtype_name__ = "PenfoldConversationDialog"

    def __init__(
        self, messages: Messages, author: str, can_reply: bool, on_reply: Callable[[Annotation, str], None]
    ) -> None:
        """Create the dialogue with the messages of a conversation, as they are read.

        Author is the name a reply is written with; on_reply gets the message answered and the text of the reply.
        """
        super().__init__(title=_("Conversation"), content_width=CONTENT_WIDTH)
        self._author = author
        self._can_reply = can_reply
        self._on_reply = on_reply
        self._messages: Messages = []
        # The message being answered, and the card where its reply is written.
        self.answering: Annotation | None = None
        self.reply_card: ReplyCard | None = None
        # Its height follows the cards, up to what the window allows; then they scroll.
        self._scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
        toolbar_view = Adw.ToolbarView(content=self._scrolled)
        toolbar_view.add_top_bar(Adw.HeaderBar())
        self.set_child(toolbar_view)
        self.show_messages(messages)

    def show_messages(self, messages: Messages) -> None:
        """Show the cards of the messages where the reader was, with the reply being written if its message is there."""
        self._messages = messages
        if self.answering is not None:
            key = self.answering.key
            self.answering = next((message for message, _depth in messages if message.key == key), None)
            if self.answering is None:
                self.reply_card = None
        self._show()

    def reply_to(self, message: Annotation) -> None:
        """Open the card to write a reply to a message, under its replies, and put the cursor in it."""
        if not self._can_reply:
            return
        self.answering = message
        if self.reply_card is None:
            self.reply_card = ReplyCard(self._author, self._send, self.cancel_reply)
        self._show()
        GLib.idle_add(self._focus_reply)  # Once it is in place, so that the view scrolls to it.

    def cancel_reply(self) -> None:
        """Close the card of the reply being written, losing what was written."""
        self.answering = None
        self.reply_card = None
        self._show()

    def _send(self, text: str) -> None:
        answered = self.answering
        if answered is None:
            return
        self.answering = None
        self.reply_card = None
        self._on_reply(answered, text)  # The document changes, and show_messages shows the reply.
        self.set_focus(None)  # Its card is gone, and the focus with it: not to the first button instead.

    def _focus_reply(self) -> bool:
        """Put the cursor in the box of the reply, and show its whole card, buttons and all."""
        card = self.reply_card
        if card is not None:
            card.text_view.grab_focus()
            viewport = self._scrolled.get_child()
            if isinstance(viewport, Gtk.Viewport):
                viewport.scroll_to(card, None)
        return GLib.SOURCE_REMOVE

    def _show(self) -> None:
        entries: list[tuple[Annotation | Gtk.Widget, int]] = list(self._messages)
        if self.reply_card is not None and self.answering is not None:
            parent = self.reply_card.get_parent()
            if isinstance(parent, Gtk.Box):
                parent.remove(self.reply_card)  # Taken from the cards shown before, to go in the new ones.
            entries.insert(*_reply_place(self._messages, self.answering, self.reply_card))
        content = conversation_content(entries, whole=True, footer=self._footer)
        content.set_margin_top(MARGIN)
        content.set_margin_bottom(MARGIN)
        content.set_margin_start(MARGIN)
        content.set_margin_end(MARGIN)
        adjustment = self._scrolled.get_vadjustment()
        position = adjustment.get_value()
        self._scrolled.set_child(content)
        if position:
            GLib.idle_add(_scroll_back, adjustment, position)  # Once the new cards are measured.

    def _footer(self, message: Annotation) -> Gtk.Widget:
        """Reply, at the right of a card."""
        reply = Gtk.Button(label=_("Reply"), sensitive=self._can_reply)
        reply.add_css_class("flat")
        reply.connect("clicked", lambda _button: self.reply_to(message))
        box = Gtk.Box(halign=Gtk.Align.END)
        box.append(reply)
        return box


def _reply_place(
    messages: Messages, answering: Annotation, card: Gtk.Widget
) -> tuple[int, tuple[Annotation | Gtk.Widget, int]]:
    """Where the card of a reply goes among the messages: after the last of the replies to the one it answers."""
    index, depth = next(
        (place, depth) for place, (message, depth) in enumerate(messages) if message.key == answering.key
    )
    end = next((later for later in range(index + 1, len(messages)) if messages[later][1] <= depth), len(messages))
    return end, (card, depth + 1)


def _scroll_back(adjustment: Gtk.Adjustment, position: float) -> bool:
    adjustment.set_value(position)
    return GLib.SOURCE_REMOVE
