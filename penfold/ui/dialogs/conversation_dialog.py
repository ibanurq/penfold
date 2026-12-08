"""The "Comment" dialogue: a comment and its replies, a card for each message with its whole text, to reply.

It opens from Open Comment… in a comment's menu (on the page or in the Annotations view) and with a double click
on its icon. The cards are those of the popover shown while the pointer rests on the icon (ui/conversation_popover.py):
the author, the date and the text, the replies under the message they answer, indented with a line. Here the text is
whole, and the cards scroll when they do not fit. It follows the changes of the document while it is open, and closes
if the conversation is no longer there. Ctrl+Z and Ctrl+Shift+Z undo and redo while it is open (while writing in a
box, what was written there).

Each card has Reply and a menu (⋮) with Edit Text and Delete; what cannot be done is greyed out (everything, when the
PDF does not allow annotating; Edit Text, in a message of another author). Reply opens a card where the reply will go,
the last of the replies to that message: the reader's name, a box of several lines, Cancel and Reply. Edit Text
writes over the message's card, with its text: Cancel and Apply. In both, Enter starts a new line, Ctrl+Enter applies,
Esc cancels, and the button is greyed out while the text is blank. One card is written at a time: replying to another
message moves the card of the reply there, with what was written. Delete deletes the message and the replies that hang
from it (the first message: the whole conversation), with a notice to undo it.
"""

from collections.abc import Callable
from dataclasses import dataclass
from gettext import gettext as _

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

from penfold.document.annotations import Annotation
from penfold.ui.conversation_popover import Messages, conversation_content

# Decided by the user: narrower than at first (540), wider than the popover; a comment alone is what is usual.
CONTENT_WIDTH = 380
MARGIN = 12
# The box where a text is written: its height at first, and at most, before it scrolls.
WRITING_HEIGHT = 64
WRITING_MAX_HEIGHT = 200


@dataclass(frozen=True)
class MessageActions:
    """What the dialogue can do with the messages, and who writes.

    Author is the name a reply is written with; allowed, whether the PDF allows annotating; may_change_text, whether
    the reader may change the text of a message (the rule of who edits, and that its text is not locked); may_delete,
    whether a message may be deleted (neither it nor a reply that hangs from it is locked); change_lock puts the lock
    on a message without one, and takes it away from one with it.
    """

    author: str
    allowed: bool
    may_change_text: Callable[[Annotation], bool]
    may_delete: Callable[[Annotation], bool]
    reply: Callable[[Annotation, str], None]
    change_text: Callable[[Annotation, str], None]
    change_lock: Callable[[Annotation], None]
    delete: Callable[[Annotation], None]


class WritingCard(Gtk.Box):
    """A card where a text is written: a name, a box of several lines, Cancel and the button that applies it."""

    __gtype_name__ = "PenfoldWritingCard"

    def __init__(
        self, name: str, text: str, button: str, on_apply: Callable[[str], None], on_cancel: Callable[[], None]
    ) -> None:
        """Create the card with a text, or empty.

        On_apply gets the text, stripped; on_cancel is called on Cancel or Esc.
        """
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add_css_class("card")
        self.add_css_class("message-card")
        self._on_apply = on_apply
        self._on_cancel = on_cancel
        heading = Gtk.Label(label=name, xalign=0, ellipsize=Pango.EllipsizeMode.END)
        heading.add_css_class("heading")
        self.append(heading)
        self.text_view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False)
        self.text_view.add_css_class("comment-text")
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key_pressed)
        self.text_view.add_controller(keys)
        scrolled = Gtk.ScrolledWindow(
            child=self.text_view,
            min_content_height=WRITING_HEIGHT,
            max_content_height=WRITING_MAX_HEIGHT,
            propagate_natural_height=True,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
        )
        scrolled.add_css_class("card")
        self.append(scrolled)
        cancel = Gtk.Button(label=_("_Cancel"), use_underline=True)
        cancel.connect("clicked", lambda _button: on_cancel())
        self.apply_button = Gtk.Button(label=button, use_underline=True, sensitive=False)
        self.apply_button.add_css_class("suggested-action")
        self.apply_button.connect("clicked", lambda _button: self.apply())
        buttons = Gtk.Box(spacing=6, halign=Gtk.Align.END)
        buttons.append(cancel)
        buttons.append(self.apply_button)
        self.append(buttons)
        buffer = self.text_view.get_buffer()
        buffer.connect("changed", lambda _buffer: self.apply_button.set_sensitive(bool(self.text)))
        buffer.set_text(text)

    @property
    def text(self) -> str:
        """The text written, without the spaces around it."""
        return self.text_view.get_buffer().props.text.strip()

    def apply(self) -> None:
        """Apply the text written, if any."""
        if self.text:
            self._on_apply(self.text)

    def _on_key_pressed(
        self, _controller: Gtk.EventControllerKey, keyval: int, _keycode: int, state: Gdk.ModifierType
    ) -> bool:
        """Ctrl+Enter applies and Esc cancels; Enter alone starts a new line, as in any box of several lines."""
        if keyval in {Gdk.KEY_Return, Gdk.KEY_KP_Enter} and state & Gdk.ModifierType.CONTROL_MASK:
            self.apply()
            return True
        if keyval == Gdk.KEY_Escape:
            self._on_cancel()
            return True
        return False


class ConversationDialog(Adw.Dialog):
    """Shows the messages of a conversation, to reply to them, change their text or delete them."""

    __gtype_name__ = "PenfoldConversationDialog"

    def __init__(self, messages: Messages, actions: MessageActions) -> None:
        """Create the dialogue with the messages of a conversation, as they are read."""
        super().__init__(title=_("Comment"), follows_content_size=True)
        self._actions = actions
        self._messages: Messages = []
        # The message being answered or changed, and the card where it is written (one at a time).
        self.answering: Annotation | None = None
        self.editing: Annotation | None = None
        self.writing_card: WritingCard | None = None
        # Its height follows the cards, up to what the window allows; then they scroll.
        self._scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
        # The dialogue's size follows the content (follows_content_size), not only when it opens: a reply being written
        # makes it taller. Its width is then that of the content, so it is set here.
        toolbar_view = Adw.ToolbarView(content=self._scrolled, width_request=CONTENT_WIDTH)
        toolbar_view.add_top_bar(Adw.HeaderBar())
        # Its own notices: those of the window would be under it.
        self.toast_overlay = Adw.ToastOverlay(child=toolbar_view)
        self.set_child(self.toast_overlay)
        self._add_undo_keys()
        self.show_messages(messages)

    def show_messages(self, messages: Messages) -> None:
        """Show the cards of the messages where the reader was, with the card being written if its message is there."""
        self._messages = messages
        keys = {message.key: message for message, _depth in messages}
        self.answering = None if self.answering is None else keys.get(self.answering.key)
        self.editing = None if self.editing is None else keys.get(self.editing.key)
        if self.answering is None and self.editing is None:
            self.writing_card = None
        self._show()

    def reply_to(self, message: Annotation) -> None:
        """Open the card to write a reply to a message, under its replies, and put the cursor in it."""
        if not self._actions.allowed:
            return
        if self.answering is None:
            self.writing_card = WritingCard(self._actions.author, "", _("_Reply"), self._send_reply, self.cancel)
        self.answering, self.editing = message, None
        self._show()
        GLib.idle_add(self._focus_writing)  # Once it is in place, so that the view scrolls to it.

    def edit_text(self, message: Annotation) -> None:
        """Write over a message's card, with its text, to change it."""
        if not (self._actions.allowed and self._actions.may_change_text(message)):
            return
        self.writing_card = WritingCard(message.author, message.text.strip(), _("_Apply"), self._send_text, self.cancel)
        self.answering, self.editing = None, message
        self._show()
        GLib.idle_add(self._focus_writing)

    def cancel(self) -> None:
        """Close the card being written, losing what was written."""
        self.answering = self.editing = None
        self.writing_card = None
        self._show()

    def _send_reply(self, text: str) -> None:
        answered = self.answering
        self.cancel()
        if answered is not None:
            self._actions.reply(answered, text)  # The document changes, and show_messages shows the reply.
        self.set_focus(None)  # The card is gone, and the focus with it: not to the first button instead.

    def _send_text(self, text: str) -> None:
        changed = self.editing
        self.cancel()
        if changed is not None and text != changed.text.strip():
            self._actions.change_text(changed, text)
        self.set_focus(None)

    def _focus_writing(self) -> bool:
        """Put the cursor at the end of the text being written, and show its whole card, buttons and all."""
        card = self.writing_card
        if card is not None:
            card.text_view.grab_focus()
            buffer = card.text_view.get_buffer()
            buffer.place_cursor(buffer.get_end_iter())
            viewport = self._scrolled.get_child()
            if isinstance(viewport, Gtk.Viewport):
                viewport.scroll_to(card, None)
        return GLib.SOURCE_REMOVE

    def _show(self) -> None:
        self._release_focus()
        entries: list[tuple[Annotation | Gtk.Widget, int]] = list(self._messages)
        card = self.writing_card
        if card is not None:
            parent = card.get_parent()
            if isinstance(parent, Gtk.Box):
                parent.remove(card)  # Taken from the cards shown before, to go in the new ones.
            if self.answering is not None:
                entries.insert(*_reply_place(self._messages, self.answering, card))
            elif self.editing is not None:
                index = next(i for i, (message, _depth) in enumerate(self._messages) if message is self.editing)
                entries[index] = (card, self._messages[index][1])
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

    def _release_focus(self) -> None:
        """Take the focus away from the cards about to be replaced, now rather than at GTK's next frame.

        GTK takes the focus away from a widget taken out of the window only at the next frame; putting the cursor in
        the card being written before then left the focus on nothing.
        """
        shown = self._scrolled.get_child()
        focus = self.get_focus()
        if shown is not None and focus is not None and focus.is_ancestor(shown):
            self.set_focus(None)

    def _footer(self, message: Annotation) -> Gtk.Widget:
        """Reply and the message's menu, at the right of its card."""
        allowed = self._actions.allowed
        reply = Gtk.Button(label=_("Reply"), sensitive=allowed)
        reply.add_css_class("flat")
        reply.connect("clicked", lambda _button: self.reply_to(message))
        edit = Gio.SimpleAction.new("edit-text", None)
        edit.set_enabled(allowed and self._actions.may_change_text(message))
        edit.connect("activate", lambda _action, _parameter: self.edit_text(message))
        lock = Gio.SimpleAction.new("lock", None)
        lock.set_enabled(allowed)
        lock.connect("activate", lambda _action, _parameter: self._actions.change_lock(message))
        delete = Gio.SimpleAction.new("delete", None)
        delete.set_enabled(allowed and self._actions.may_delete(message))
        delete.connect("activate", lambda _action, _parameter: self._actions.delete(message))
        group = Gio.SimpleActionGroup()
        for action in (edit, lock, delete):
            group.add_action(action)
        menu = Gtk.MenuButton(
            icon_name="view-more-symbolic", menu_model=_message_menu(message.has_lock), tooltip_text=_("More Options")
        )
        menu.add_css_class("flat")
        box = Gtk.Box(halign=Gtk.Align.END, spacing=6)
        box.insert_action_group("message", group)
        box.append(reply)
        box.append(menu)
        return box

    def _add_undo_keys(self) -> None:
        """Ctrl+Z and Ctrl+Shift+Z: those of the window do not reach it while the dialogue is open."""
        keys = Gtk.ShortcutController(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        for trigger, callback in (("<Control>z", self._undo), ("<Shift><Control>z", self._redo)):
            action = Gtk.CallbackAction.new(callback)
            keys.add_shortcut(Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string(trigger), action))
        self.add_controller(keys)

    def _undo(self, _widget: Gtk.Widget, _args: GLib.Variant | None) -> bool:
        return self._undo_or_redo(redo=False)

    def _redo(self, _widget: Gtk.Widget, _args: GLib.Variant | None) -> bool:
        return self._undo_or_redo(redo=True)

    def _undo_or_redo(self, *, redo: bool) -> bool:
        """Undo or redo what was written in the box being written, if the cursor is in it; else, the last edit."""
        focus = self.get_focus()
        name = "redo" if redo else "undo"
        if isinstance(focus, Gtk.TextView):
            return focus.activate_action(f"text.{name}", None)
        return self.activate_action(f"win.{name}", None)


def _message_menu(locked: bool) -> Gio.Menu:
    """The menu of a message: Edit Text, Lock (Unlock if it has a lock), and Delete in a section of its own."""
    menu = Gio.Menu()
    changing = Gio.Menu()
    changing.append(_("_Edit Text"), "message.edit-text")
    changing.append(_("_Unlock") if locked else _("_Lock"), "message.lock")
    menu.append_section(None, changing)
    deleting = Gio.Menu()
    deleting.append(_("_Delete"), "message.delete")
    menu.append_section(None, deleting)
    return menu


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
