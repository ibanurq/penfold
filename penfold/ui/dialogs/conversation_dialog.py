"""The "Conversation" dialogue: a comment's conversation, a card for each message with its whole text.

It opens from Open Conversation… in a comment's menu (on the page or in the Annotations view) and with a double click
on its icon. The cards are those of the popover shown while the pointer rests on the icon (ui/conversation_popover.py):
the author, the date and the text, the replies under the message they answer, indented with a line. Here the text is
whole, and the cards scroll when they do not fit. It follows the changes of the document while it is open, and closes
if the conversation is no longer there.
"""

from gettext import gettext as _

from gi.repository import Adw, GLib, Gtk

from penfold.ui.conversation_popover import Messages, conversation_content

# Wider than the popover's cards: there is room, and long messages read better.
CONTENT_WIDTH = 540
MARGIN = 12


class ConversationDialog(Adw.Dialog):
    """Shows the messages of a conversation; show_messages shows them again as they are now."""

    __gtype_name__ = "PenfoldConversationDialog"

    def __init__(self, messages: Messages) -> None:
        """Create the dialogue with the messages of a conversation, as they are read."""
        super().__init__(title=_("Conversation"), content_width=CONTENT_WIDTH)
        # Its height follows the cards, up to what the window allows; then they scroll.
        self._scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
        toolbar_view = Adw.ToolbarView(content=self._scrolled)
        toolbar_view.add_top_bar(Adw.HeaderBar())
        self.set_child(toolbar_view)
        self.show_messages(messages)

    def show_messages(self, messages: Messages) -> None:
        """Show the cards of the messages, keeping where the reader was."""
        content = conversation_content(messages, whole=True)
        content.set_margin_top(MARGIN)
        content.set_margin_bottom(MARGIN)
        content.set_margin_start(MARGIN)
        content.set_margin_end(MARGIN)
        adjustment = self._scrolled.get_vadjustment()
        position = adjustment.get_value()
        self._scrolled.set_child(content)
        if position:
            GLib.idle_add(_scroll_back, adjustment, position)  # Once the new cards are measured.


def _scroll_back(adjustment: Gtk.Adjustment, position: float) -> bool:
    adjustment.set_value(position)
    return GLib.SOURCE_REMOVE
