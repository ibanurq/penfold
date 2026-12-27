"""Editing annotations from their menu: a right click, or a long press, on an annotation of a page.

The menu has the six colours at the top (the annotation's own with a ring; greyed out for images, which have none, and
stamps, whose colour goes with the stamp) and, below, what can be done with that type of annotation. A click on a colour
changes it and closes the menu; Open Comment… (comments) opens the comment's conversation in its dialogue, as a
double click on its icon does, where the text of each message is changed; Edit Text… edits that of a text box on the
page; Format… opens its Format panel beside it, whose changes show at once and are undone as one edit; Move and Resize
(Move and Reshape for polylines, polygons and callouts, whose handles change their shape) shows its handles on the page,
and the change is one edit too; Rotate Left and Rotate Right turn an image a quarter around its centre, as one edit;
Change Stamp gives a stamp another of Penfold's eight, keeping its centre and its height, as one edit; Delete deletes it
without asking, with a toast to undo it (which says how many replies went with it, if any). While the menu is open, the
annotation is outlined. Annotations of types Penfold does not make only have Delete; a stamp of a PDF without its
drawing is only moved (Format… greyed out). A PDF that does not allow annotating shows the menu with everything greyed
out.

An annotation of a PDF is changed without asking, even if Penfold cannot draw all of its look (its foreign look): it
takes Penfold's look, and Undo gives it back. One with what Penfold does not make at all (a rectangle or a circle with
a cloudy border, a measure) is only moved or deleted: the rest of its menu is greyed out.

A conversation goes as a whole (document/conversations.py): deleting a message deletes the replies that hang from it;
moving a comment or changing its colour moves or colours the other comments of its conversation in the same edit.

A locked annotation (document/conversations.py) has everything greyed out but Open Comment…: it is not coloured,
moved, formatted, turned, given another stamp or deleted, nor its text changed; a comment is not coloured or moved while
any message of its conversation is locked, nor deleted while a reply that hangs from it is. One whose text alone is
locked (LockedContents) only has Edit Text… greyed out. Delete with some annotations selected in the panel deletes those
that may be, and its notice says how many locked ones were not.

Lock, above Delete (Unlock for an annotation with a lock), puts both flags of the lock, or takes both away, as one
edit without a notice, as the dialogue's Lock does for each message; one of a PDF keeps the drawing its program made.

A file attached to a page has Open, Download… and Rename… under its colours (ui/attachment_editing.py does them), and
Move: no Format…, as a comment. Open and Download… are greyed out only when the file cannot be (a program is not
opened; a file outside the PDF is neither), also while it is locked or the PDF does not allow annotating.
"""

from collections.abc import Callable
from dataclasses import replace
from gettext import gettext as _
from gettext import ngettext
from typing import TYPE_CHECKING

from gi.repository import Adw, Gio, GLib, Gtk

from penfold.document.annotations import (
    DEFAULT_AUTHOR,
    FILE_KINDS,
    FOREIGN_KINDS,
    TEXT_BOXES,
    TEXT_MARKUPS,
    Annotation,
    Kind,
    managed_copy,
    with_lock,
)
from penfold.document.attachments import Attachment
from penfold.document.callouts import framing_alone
from penfold.document.commands.annotations import AddAnnotations, ChangeAnnotation, DeleteAnnotations
from penfold.document.conversations import (
    changed_alongside,
    may_change,
    may_change_text,
    may_delete,
    new_reply,
    thread,
    with_replies,
)
from penfold.document.document import OpenDocument
from penfold.document.geometry import Size
from penfold.document.history import Command
from penfold.document.reshaping import can_move, can_resize, turned
from penfold.document.stamps import STAMPS
from penfold.rendering.stamp_look import restamped
from penfold.rendering.text_box import redrawn, with_text, written_frame
from penfold.ui.annotation_icons import comment_subject, only_downloaded, shown_file, stamp_menu, stamp_name
from penfold.ui.context_menu import COLORS, SEPARATOR, color_row, context_menu, custom_item, separator
from penfold.ui.dialogs.conversation_dialog import ConversationDialog, MessageActions
from penfold.ui.document_view import DocumentView
from penfold.ui.format_popover import UNCOLORED, FormatPopover, has_format
from penfold.ui.kept_notices import (
    annotations_kept_notice,
    count_kept,
    keeps_text,
    replies_kept_notice,
    text_kept_notice,
)
from penfold.ui.palette import ANNOTATION_COLORS, color_to_hex, hex_to_color
from penfold.ui.sidebar.attachments_view import why_not_downloaded
from penfold.ui.view_pointer import AnnotationClick

if TYPE_CHECKING:
    from penfold.ui.attachment_editing import AttachmentEditing

# No colour circle is ringed for a colour that is not one of the palette's.
NO_COLOR = ""
# Types whose handles move their vertices (or a callout's tip and knee), changing their shape: Move and Reshape.
RESHAPED = frozenset({Kind.POLYLINE, Kind.POLYGON, Kind.CALLOUT})
# Types that turn a quarter at a time.
TURNABLE = frozenset({Kind.IMAGE})
# The separators between the groups of stamps in Change Stamp (widgets of the menu's own, as its other separator).
STAMP_SEPARATORS = ("stamp-separator-1", "stamp-separator-2")


class AnnotationEditing:
    """The menu of the annotations of the pages, and the window's actions it uses."""

    def __init__(  # noqa: PLR0913 (the window, what it shows and what it is told)
        self,
        window: Gtk.ApplicationWindow,
        document_view: DocumentView,
        document: Callable[[], OpenDocument | None],
        show_toast: Callable[[str, Command | None, Adw.ToastOverlay | None], None],
        author: Callable[[], str],
        *,
        keep_toast: Callable[[Adw.ToastOverlay], None],
        files: "AttachmentEditing",
    ) -> None:
        """Add the menu's actions to the window: its colour, Open Comment…, Edit Text…, Format… and Delete.

        Show_toast shows a notice, with Undo if it is about an edit, in the window or in the overlay given (that of the
        conversation open); author gives the name of the preferences, which replies are written with; keep_toast goes
        on showing in the window the notice of the overlay of a conversation that has closed; files opens, downloads and
        renames the file of a file attachment.
        """
        self._window = window
        self._files = files
        self._author = author
        self._document_view = document_view
        self._document = document
        self._show_toast = show_toast
        self._keep_toast = keep_toast
        # The annotation whose menu is open.
        self.annotation: Annotation | None = None
        self.menu: Gtk.PopoverMenu | None = None
        self.format_popover: FormatPopover | None = None
        # The conversation open, and the key of its first message, by which it is found again after each change.
        self.conversation: ConversationDialog | None = None
        self._conversation_key = ""
        # The change the Format panel open has made, retouched by each later change of the panel (one edit).
        self._format_change: ChangeAnnotation | None = None
        # What to do once the menu has closed and given the focus back (editing a text, which takes the focus).
        self._after_menu: Callable[[], None] | None = None
        self._color = Gio.SimpleAction.new_stateful(
            "annotation-menu-color", GLib.VariantType.new("s"), GLib.Variant.new_string(NO_COLOR)
        )
        self._color.connect("activate", self._on_color_chosen)
        self._open_conversation = Gio.SimpleAction.new("open-conversation", None)
        self._open_conversation.connect("activate", lambda _action, _parameter: self.open_conversation())
        self._edit_text = Gio.SimpleAction.new("edit-annotation-text", None)
        self._edit_text.connect("activate", lambda _action, _parameter: self.edit_text())
        self._format = Gio.SimpleAction.new("format-annotation", None)
        self._format.connect("activate", lambda _action, _parameter: self.format())
        self._reshape = Gio.SimpleAction.new("reshape-annotation", None)
        self._reshape.connect("activate", lambda _action, _parameter: self.reshape())
        self._turn_left = Gio.SimpleAction.new("rotate-annotation-left", None)
        self._turn_left.connect("activate", lambda _action, _parameter: self.turn(clockwise=False))
        self._turn_right = Gio.SimpleAction.new("rotate-annotation-right", None)
        self._turn_right.connect("activate", lambda _action, _parameter: self.turn(clockwise=True))
        # The stamp's name, or none if it is not one of Penfold's: the one marked in Change Stamp.
        self._stamp = Gio.SimpleAction.new_stateful(
            "change-stamp", GLib.VariantType.new("s"), GLib.Variant.new_string("")
        )
        self._stamp.connect("activate", lambda _action, name: self.change_stamp(name.get_string()))
        self._open_file = Gio.SimpleAction.new("open-annotation-file", None)
        self._open_file.connect("activate", lambda _action, _parameter: self._on_file(files.open))
        self._download_file = Gio.SimpleAction.new("download-annotation-file", None)
        self._download_file.connect("activate", lambda _action, _parameter: self._on_file(files.download))
        self._rename_file = Gio.SimpleAction.new("rename-annotation-file", None)
        self._rename_file.connect("activate", lambda _action, _parameter: self.rename_file())
        self._lock = Gio.SimpleAction.new("lock-annotation", None)
        self._lock.connect("activate", lambda _action, _parameter: self.change_lock())
        self._delete = Gio.SimpleAction.new("delete-annotation", None)
        self._delete.connect("activate", lambda _action, _parameter: self.delete())
        actions = (self._color, self._edit_text, self._format, self._reshape, self._turn_left, self._turn_right)
        file_actions = (self._open_file, self._download_file, self._rename_file)
        for action in (*actions, *file_actions, self._open_conversation, self._stamp, self._lock, self._delete):
            window.add_action(action)
        document_view.connect("annotation-menu-requested", self._on_menu_requested)
        document_view.connect("conversation-requested", lambda _view, comment: self.show_conversation(comment))

    def _on_menu_requested(self, _view: DocumentView, click: AnnotationClick) -> None:
        self.open_menu(click.annotation, click.x, click.y)

    def open_menu(self, annotation: Annotation, x: float, y: float, parent: Gtk.Widget | None = None) -> None:
        """Show the menu of an annotation at a point of a widget (the document view), outlining the annotation."""
        document = self._document()
        if document is None:
            return
        if self.menu is not None:
            self.menu.popdown()
        allowed = document.permissions.annotate
        unlocked = allowed and may_change(document.annotations, annotation)
        changed = unlocked and not annotation.only_moved  # A cloudy rectangle or a measure is only moved or deleted.
        colored = annotation.kind not in FOREIGN_KINDS
        self.annotation = annotation
        color = color_to_hex(annotation.color) if annotation.color else NO_COLOR
        self._color.set_state(GLib.Variant.new_string(color if color in ANNOTATION_COLORS else NO_COLOR))
        self._color.set_enabled(changed and colored and annotation.kind not in UNCOLORED)
        self._edit_text.set_enabled(allowed and not annotation.only_moved and not annotation.text_locked)
        self._format.set_enabled(changed and annotation.drawable)
        self._reshape.set_enabled(unlocked and self._can_reshape(annotation))
        for turn in (self._turn_left, self._turn_right):
            turn.set_enabled(unlocked)
        self._stamp.set_state(GLib.Variant.new_string(annotation.stamp if annotation.stamp in STAMPS else ""))
        self._stamp.set_enabled(unlocked)
        self._lock.set_enabled(allowed)
        self._delete.set_enabled(allowed and may_delete(document.annotations, annotation))
        file = shown_file(annotation) if annotation.kind in FILE_KINDS else None
        self._open_file.set_enabled(
            file is not None and not only_downloaded(annotation) and self._files.why_not_opened(file) is None
        )
        self._download_file.set_enabled(file is not None and why_not_downloaded(file) is None)
        self._rename_file.set_enabled(file is not None and self._files.may_change_on_page(annotation))
        model = _menu_model(
            colored=colored,
            file=file is not None,
            rename=annotation.kind is Kind.FILE_ATTACHMENT,
            conversation=annotation.kind is Kind.COMMENT,
            with_text=annotation.kind in TEXT_BOXES,
            with_format=has_format(annotation.kind),
            reshape=_reshape_label(annotation),
            turnable=annotation.kind in TURNABLE,
            stamp=annotation.kind is Kind.STAMP,
            locked=annotation.has_lock,
        )
        separators = (SEPARATOR, *STAMP_SEPARATORS) if annotation.kind is Kind.STAMP else (SEPARATOR,)
        custom = {name: separator() for name in separators}
        if colored:
            custom[COLORS] = color_row(ANNOTATION_COLORS, "win.annotation-menu-color")
        # From the pointer to its right, it covers less of the annotation.
        menu = context_menu(model, parent or self._document_view, x, y, custom)
        menu.connect("closed", self._on_menu_closed)
        self.menu = menu
        self._document_view.set_marked(annotation)
        menu.popup()

    def _on_menu_closed(self, menu: Gtk.PopoverMenu) -> None:
        # After any action of the menu has run, and outside the popover's own signal (it is taken away).
        GLib.idle_add(self._forget_menu, menu)

    def _forget_menu(self, menu: Gtk.PopoverMenu) -> bool:
        menu.unparent()
        if self.menu is menu:
            self.menu = None
            self.annotation = None
            self._document_view.set_marked(None)
        after, self._after_menu = self._after_menu, None
        if after is not None:
            after()
        return GLib.SOURCE_REMOVE

    def _on_color_chosen(self, _action: Gio.SimpleAction, parameter: GLib.Variant | None) -> None:
        if parameter is not None:
            self.change_color(parameter.get_string())

    def change_color(self, value: str) -> None:
        """Give the annotation of the menu another colour (#rrggbb), and close the menu."""
        annotation = self.annotation
        if self.menu is not None:
            self.menu.popdown()
        if annotation is not None and self._may_change(annotation):
            self._change(annotation, lambda copy: replace(copy, color=hex_to_color(value)))

    def _on_file(self, act: Callable[[Attachment], None]) -> None:
        """Open or download the file of the file attachment or multimedia of the menu (the menu closes by itself)."""
        annotation = self.annotation
        file = None if annotation is None else shown_file(annotation)
        if file is not None:
            act(file)

    def rename_file(self) -> None:
        """Ask for a new name for the file of the file attachment of the menu, once the menu has closed."""
        annotation = self.annotation
        if annotation is None or annotation.file is None:
            return

        def rename() -> None:
            self._files.rename_on_page(annotation)

        self._when_menu_closed(rename)

    def turn(self, *, clockwise: bool) -> None:
        """Turn the image of the menu a quarter around its centre, clockwise (Rotate Right) or not (Rotate Left)."""
        annotation = self.annotation
        page = None if annotation is None else self._document_view.shown_page(annotation.page)
        if self.menu is not None:
            self.menu.popdown()
        if annotation is not None and page is not None and annotation.kind in TURNABLE and self._may_change(annotation):
            self._change(annotation, lambda copy: turned(copy, clockwise, page.source_size))

    def change_stamp(self, name: str) -> None:
        """Give the stamp of the menu another of Penfold's stamps, by its name, keeping its centre and its height."""
        annotation, document = self.annotation, self._document()
        page = None if annotation is None else self._document_view.shown_page(annotation.page)
        if self.menu is not None:
            self.menu.popdown()
        stamp = STAMPS.get(name)
        if annotation is None or document is None or page is None or stamp is None or annotation.kind is not Kind.STAMP:
            return
        if not may_change(document.annotations, annotation):
            return
        if annotation.managed and annotation.stamp == name:
            return  # It is that stamp already.
        rotation = document.own_rotation(page.source)
        self._change(annotation, lambda copy: restamped(copy, stamp, stamp_name(name), page, rotation))

    def open_conversation(self) -> None:
        """Open the conversation of the comment of the menu, once the menu has closed."""
        annotation = self.annotation
        if annotation is None or annotation.kind is not Kind.COMMENT:
            return
        self._when_menu_closed(lambda: self.show_conversation(annotation))

    def show_conversation(self, comment: Annotation) -> None:
        """Open the dialogue of a comment's conversation; to read it, also in a PDF that does not allow annotating."""
        document = self._document()
        if document is None:
            return
        if self.conversation is not None:
            self.conversation.close()
        messages = thread(document.annotations, comment)
        reader = self._reader()
        actions = MessageActions(
            author=reader,
            allowed=document.permissions.annotate,
            may_change_text=lambda message: may_change_text(message, reader) and not message.text_locked,
            may_delete=lambda message: may_delete(document.annotations, message),
            reply=self._reply,
            change_text=self._change_text,
            change_lock=self._change_lock,
            delete=lambda message: self.delete([message], from_dialog=True),
        )
        dialog = ConversationDialog(messages, actions)
        dialog.connect("closed", self._on_conversation_closed)
        self.conversation = dialog
        self._conversation_key = messages[0][0].key
        dialog.present(self._window)

    def annotations_changed(self) -> None:
        """Show the conversation open as it is now, or close it if it is no longer there."""
        if self.conversation is None:
            return
        document = self._document()
        annotations = document.annotations if document is not None else []
        first = next((item for item in annotations if item.key == self._conversation_key), None)
        if first is None:
            closed, self.conversation = self.conversation, None  # Notices go to the window from now on.
            closed.close()
            return
        self.conversation.show_messages(thread(annotations, first))

    def _reader(self) -> str:
        """The name of the reader: that of the preferences, or Penfold's if none (as annotations made are signed)."""
        return self._author().strip() or DEFAULT_AUTHOR

    def _reply(self, message: Annotation, text: str) -> None:
        """Answer a message with a reply, as one edit (undone with Undo, as any annotation made)."""
        document = self._document()
        page_size = self._page_size(message)
        if document is None or page_size is None or not document.permissions.annotate:
            return
        reply = new_reply(document.annotations, message, text, self._author(), page_size, subject=comment_subject())
        document.execute(AddAnnotations(document, [reply]))

    def change_lock(self) -> None:
        """Put the lock on the annotation of the menu, or take it away if it has one, and close the menu."""
        annotation = self.annotation
        if self.menu is not None:
            self.menu.popdown()
        if annotation is not None:
            self._change_lock(annotation)

    def _change_lock(self, annotation: Annotation) -> None:
        """Put the lock on an annotation without one, or take it away (both flags), as one edit."""
        document = self._document()
        if document is None or not document.permissions.annotate:
            return
        if any(item is annotation for item in document.annotations):
            document.execute(
                ChangeAnnotation(document, annotation, with_lock(annotation, locked=not annotation.has_lock))
            )

    def _change_text(self, message: Annotation, text: str) -> None:
        """Give a message of the conversation another text, as one edit, if its text is not locked."""
        if not message.text_locked:
            self._write_text(message, lambda copy: replace(copy, text=text))

    def _may_change(self, annotation: Annotation) -> bool:
        """Whether an annotation may be moved or changed but in its text (none, without a document)."""
        document = self._document()
        return document is not None and may_change(document.annotations, annotation)

    def _page_size(self, annotation: Annotation) -> Size | None:
        """The size of the page of an annotation, inside which it stays."""
        document, renderer = self._document(), self._document_view.renderer
        position = None if document is None else document.page_position(annotation.page)
        return None if renderer is None or position is None else renderer.layout[position].source_size

    def _on_conversation_closed(self, dialog: ConversationDialog) -> None:
        if self.conversation is dialog:
            self.conversation = None
            self._conversation_key = ""
        self._keep_toast(dialog.toast_overlay)

    def edit_text(self) -> None:
        """Edit the text of the text box or callout of the menu, on the page (a comment's, in its conversation)."""
        annotation = self.annotation
        if annotation is None or annotation.kind not in TEXT_BOXES or annotation.text_locked:
            return
        self._when_menu_closed(lambda: self._edit_text_box(annotation))

    def _when_menu_closed(self, then: Callable[[], None]) -> None:
        """Do something once the menu has closed.

        Closing it gives the focus back to the page, which would end an editing begun before.
        """
        if self.menu is None:
            then()
            return
        self._after_menu = then
        self.menu.popdown()

    def format(self) -> None:
        """Open the Format panel of the annotation of the menu beside it."""
        annotation = self.annotation
        if annotation is None or not has_format(annotation.kind) or annotation.only_moved:
            return
        if self._may_change(annotation):
            self._when_menu_closed(lambda: self._open_format(annotation))

    def reshape(self) -> None:
        """Show the handles of the annotation of the menu on its page, to move it or change its size."""
        annotation = self.annotation
        if annotation is not None and self._can_reshape(annotation) and self._may_change(annotation):
            self._when_menu_closed(lambda: self._edit_shape(annotation))

    def _can_reshape(self, annotation: Annotation) -> bool:
        """Whether Move and Resize can be used on an annotation now.

        A mark on text needs text under it, and to be drawn again by Penfold: it changes the text it covers. Any other
        that moves can be moved: one of a PDF keeps its own drawing.
        """
        if annotation.kind in TEXT_MARKUPS:
            return _can_resize(annotation) and self._document_view.has_text_under(annotation)
        return can_move(annotation)

    def _edit_shape(self, annotation: Annotation) -> None:
        """Move an annotation, or resize it with handles, shown as it changes (Poppler leaves out one of the PDF).

        One of a PDF is moved as it is, and only has handles if Penfold can draw it again as it is; a highlighter that
        Penfold can draw again is drawn again, even if only moved.
        """
        view, document = self._document_view, self._document()
        renderer = view.renderer
        if document is None or renderer is None or not any(item is annotation for item in document.annotations):
            return
        if not annotation.managed:
            renderer.hide_annotations([*document.left_out_by_poppler, annotation])

        def done(changed: Annotation | None) -> None:
            if changed is not None and document.permissions.annotate:
                drawn = redrawn(changed) if changed.kind in TEXT_BOXES and changed.managed else changed
                self._execute_change(document, annotation, drawn)
            elif not annotation.managed:
                renderer.hide_annotations(document.left_out_by_poppler)

        # A mark shows as Penfold draws it from the start: it will be drawn again, and Poppler's own drawing of it
        # multiplies its colour with the page under it, which it cannot do painted apart. So does a highlighter's, if
        # Penfold can draw it again as it is: it is drawn again even if only moved.
        drawn_again = annotation.kind in TEXT_MARKUPS or (annotation.highlighter and _can_resize(annotation))
        shown = managed_copy(annotation) if drawn_again else None
        view.edit_handles(annotation, done, resizable=_can_resize(annotation), shown=shown)

    def _open_format(self, annotation: Annotation) -> None:
        document, place = self._document(), self._document_view.view_rectangle(annotation)
        if document is None or place is None or not any(item is annotation for item in document.annotations):
            return
        self._format_change = None
        popover = FormatPopover(managed_copy(annotation), lambda changed: self._retouch(annotation, changed))
        popover.set_parent(self._document_view)
        popover.set_pointing_to(place)
        popover.connect("closed", self._on_format_closed)
        self.format_popover = popover
        popover.popup()

    def _retouch(self, annotation: Annotation, changed: Annotation) -> None:
        """Show a change of the Format panel: the first makes an edit, the next ones change it (one edit to undo)."""
        document = self._document()
        if document is None or not document.permissions.annotate:
            return
        if changed.kind in TEXT_BOXES:
            changed = self._text_box_as_formatted(changed)
        change = self._format_change
        if change is not None and document.amend(change, lambda: change.retouch(changed)):
            return
        # The first change; or the last edit is another one (saved meanwhile): a new edit from the panel's last.
        current = annotation if change is None else change.changed
        if any(item is current for item in document.annotations):
            self._format_change = ChangeAnnotation(document, current, changed)
            document.execute(self._format_change)

    def _text_box_as_formatted(self, box: Annotation) -> Annotation:
        """A text box with its new format drawn again, as tall as its text needs with its letter size."""
        renderer = self._document_view.renderer
        document = self._document()
        position = None if renderer is None or document is None else document.page_position(box.page)
        if renderer is None or position is None:
            return redrawn(box)
        return redrawn(with_text(box, box.text, renderer.layout[position].source_size))

    def _on_format_closed(self, popover: Gtk.Popover) -> None:
        if self.format_popover is popover:
            self.format_popover = None
            self._format_change = None
        GLib.idle_add(popover.unparent)  # Once it has finished closing.

    def _edit_text_box(self, annotation: Annotation) -> None:
        """Write over the text box, upright as it was written, with its format and text; it is hidden meanwhile.

        What goes round its box shows meanwhile (a callout's line, a cloudy border), and follows the box as it grows.
        """
        view, document = self._document_view, self._document()
        renderer = view.renderer
        position = None if document is None or renderer is None else document.page_position(annotation.page)
        if document is None or renderer is None or position is None:
            return
        source_size = renderer.layout[position].source_size
        box = managed_copy(annotation)  # Where Penfold will draw it (a typewriter's grows round its text).
        corner, width = written_frame(box, source_size)
        page = renderer.layout[position]
        if page.rotation != annotation.text_turn:
            # Turned since it was written: the box is written upright where it shows, as wide as its text.
            left, top, _right, _bottom = page.from_source(box.rectangle)
            corner = (left, top)
        color = annotation.color or (0.0, 0.0, 0.0)
        view.set_hidden(annotation)
        if not annotation.managed:
            renderer.hide_annotations([*document.left_out_by_poppler, annotation])
        editor = view.write_text_box(position, corner, width, color, style=annotation.style, text=annotation.text)
        buffer = editor.text_view.get_buffer()
        framed = annotation.kind is Kind.CALLOUT or annotation.style.cloudy

        def show_framing() -> None:
            view.set_preview(framing_alone(with_text(box, buffer.props.text, source_size)))

        if framed:
            show_framing()
        changed = buffer.connect("changed", lambda _buffer: show_framing()) if framed else None
        done = editor.on_done

        def write(text: str | None) -> None:
            if changed is not None:
                buffer.disconnect(changed)
            done(text)
            view.set_hidden(None)
            if framed:
                view.set_preview(None)
            renderer.hide_annotations(document.left_out_by_poppler)
            if text and text != annotation.text:
                self._write_text(annotation, lambda copy: with_text(copy, text, source_size))

        editor.on_done = write

    def delete(self, annotations: list[Annotation] | None = None, *, from_dialog: bool = False) -> None:
        """Delete some annotations (by default, that of the menu), with a toast to undo it.

        Those locked, or with a locked reply hanging from them, stay: the toast says how many. From a comment's
        dialogue (one message), the toast says whether a reply or the comment went.
        """
        document = self._document()
        chosen = annotations if annotations is not None else [self.annotation] if self.annotation else []
        if self.menu is not None:
            self.menu.popdown()
        if document is None or not chosen or not document.permissions.annotate:
            return
        kept = [item for item in chosen if not may_delete(document.annotations, item)]
        chosen = [item for item in chosen if not any(item is locked for locked in kept)]
        if not chosen:
            self._show_toast(locked_notice(len(kept)), None, None)
            return
        deleted = with_replies(document.annotations, chosen)
        command = DeleteAnnotations(document, deleted)
        document.execute(command)
        replies = len(deleted) - len(chosen)
        is_reply = from_dialog and chosen[0].key != self._conversation_key
        in_file = count_kept(document, deleted)
        if in_file and is_reply:
            notice = replies_kept_notice(len(deleted), in_file)
        elif in_file:
            notice = annotations_kept_notice(len(chosen), replies, in_file, len(kept))
        elif from_dialog:
            notice = message_deleted_notice(is_reply, replies)
        else:
            notice = deleted_notice(len(chosen), replies, len(kept))
        self._show_toast(notice, command, self._notice_overlay())

    def _notice_overlay(self) -> Adw.ToastOverlay | None:
        """Where notices go: that of the conversation, if one is open (the window's is under it), or the window's."""
        return None if self.conversation is None else self.conversation.toast_overlay

    def _write_text(self, annotation: Annotation, change: Callable[[Annotation], Annotation]) -> None:
        """Give an annotation another text; in a signed PDF, say that the one it had when it was opened is kept."""
        document = self._document()
        kept = document is not None and keeps_text(document, annotation)
        command = self._change(annotation, change)
        if kept and command is not None:
            self._show_toast(text_kept_notice(), command, self._notice_overlay())

    def _change(self, annotation: Annotation, change: Callable[[Annotation], Annotation]) -> Command | None:
        """Change an annotation as a managed copy: one of a PDF takes Penfold's look (unless it is only moved).

        Return the edit made, if any.
        """
        document = self._document()
        if document is None or not document.permissions.annotate or annotation.only_moved:
            return None
        changed = managed_copy(change(managed_copy(annotation) if annotation.drawable else annotation))
        if changed.kind is Kind.CALLOUT:
            changed = self._text_box_as_formatted(changed)  # As tall as its text needs, as Penfold's.
        elif changed.kind is Kind.TEXT_BOX:
            changed = redrawn(changed)
        return None if changed == annotation else self._execute_change(document, annotation, changed)

    def _execute_change(self, document: OpenDocument, annotation: Annotation, changed: Annotation) -> Command:
        """Change an annotation, and the other comments of its conversation with it, as one edit."""
        page_size = self._page_size(annotation)
        alongside = [] if page_size is None else changed_alongside(document.annotations, annotation, changed, page_size)
        command = ChangeAnnotation(document, annotation, changed, alongside)
        document.execute(command)
        return command


def deleted_notice(count: int, replies: int, kept: int = 0) -> str:
    """The notice of a deletion: how many annotations were deleted and, if any, how many replies went with them.

    Kept is how many of those chosen were locked and stay.
    """
    deleted = _with_replies(
        ngettext("Annotation deleted", "{count} annotations deleted", count).format(count=count), replies
    )
    if not kept:
        return deleted
    # Translators: what follows the annotations deleted, as in "2 annotations deleted; 1 locked one was not".
    return ngettext("{deleted}; {count} locked one was not", "{deleted}; {count} locked ones were not", kept).format(
        deleted=deleted, count=kept
    )


def message_deleted_notice(reply: bool, replies: int) -> str:
    """The notice of Delete in a comment's dialogue: a reply or the comment deleted, and the replies under it."""
    return _with_replies(_("Reply deleted") if reply else _("Comment deleted"), replies)


def _with_replies(deleted: str, replies: int) -> str:
    """What was deleted and, if any, how many replies went with it."""
    if not replies:
        return deleted
    return ngettext("{deleted}, with {count} reply", "{deleted}, with {count} replies", replies).format(
        deleted=deleted, count=replies
    )


def locked_notice(count: int) -> str:
    """The notice of Delete when all the annotations chosen are locked: none was deleted."""
    return ngettext("Locked annotation: not deleted", "{count} locked annotations: not deleted", count).format(
        count=count
    )


def _can_resize(annotation: Annotation) -> bool:
    """Whether an annotation is resized with handles: of a type that has them, and not one only moved.

    Any that moves is moved, though: one of a PDF keeps its own drawing until it is resized.
    """
    return can_resize(annotation) and not annotation.only_moved


def _reshape_label(annotation: Annotation) -> str | None:
    """The menu item that shows the handles, or None for a type without them.

    Move and Resize; Move and Reshape for polylines, polygons, clouds and callouts, whose handles move their vertices (a
    callout's tip and knee); Move for one of a fixed size (a comment) or only moved (a cloudy rectangle, a measure);
    Adjust Ends for the marks on text, which follow the text instead of moving.
    """
    if _can_resize(annotation):
        if annotation.kind in TEXT_MARKUPS:
            return _("_Adjust Ends")
        return _("_Move and Reshape") if annotation.kind in RESHAPED else _("_Move and Resize")
    return _("_Move") if can_move(annotation) else None


def _menu_model(  # noqa: PLR0913 (what each type has)
    *,
    colored: bool,
    file: bool = False,
    rename: bool = False,
    with_text: bool,
    conversation: bool = False,
    with_format: bool,
    reshape: str | None,
    turnable: bool = False,
    stamp: bool = False,
    locked: bool = False,
) -> Gio.Menu:
    """The menu of an annotation: its colours, what can be done with its type, Lock (or Unlock) and Delete.

    Open and Download… (a file attachment, multimedia), Rename… (a file attachment), Open Comment…, Edit Text…, Format…,
    Change Stamp, the handles' item and the turns, each only if it has it.

    It is one section, with separators of its own between the groups (as every context menu, ui/context_menu.py).
    """
    items = Gio.Menu()
    if colored:
        items.append_item(custom_item(COLORS))
    if file:
        items.append(_("_Open"), "win.open-annotation-file")
        items.append(_("_Download…"), "win.download-annotation-file")
    if file and rename:
        items.append(_("_Rename…"), "win.rename-annotation-file")
    if conversation:
        items.append(_("_Open Comment…"), "win.open-conversation")
    if with_text:
        items.append(_("_Edit Text…"), "win.edit-annotation-text")
    if with_format:
        items.append(_("_Format…"), "win.format-annotation")
    if stamp:
        items.append_submenu(_("Change _Stamp"), stamp_menu("win.change-stamp", STAMP_SEPARATORS))
    if reshape:
        items.append(reshape, "win.reshape-annotation")
    if turnable:
        items.append(_("Rotate _Left"), "win.rotate-annotation-left")
        items.append(_("Rotate _Right"), "win.rotate-annotation-right")
    items.append(_("_Unlock") if locked else _("_Lock"), "win.lock-annotation")
    items.append_item(custom_item(SEPARATOR))
    items.append(_("_Delete"), "win.delete-annotation")
    menu = Gio.Menu()
    menu.append_section(None, items)
    return menu
