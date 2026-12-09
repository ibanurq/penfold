"""Asking for a short text, such as the title of a bookmark: an alert dialogue with a text box."""

from collections.abc import Callable
from gettext import gettext as _

from gi.repository import Adw, GLib, Gtk

RESPONSE_CANCEL = "cancel"
RESPONSE_CONFIRM = "confirm"


class _StartSelected(Gtk.Entry):
    """A text box that selects only the start of its text when it gets the focus (a name without its extension).

    A box selects all its text whenever the focus is put on it (also the dialogue, once its window is active), and
    its text part may do it again when the focus arrives: the start is selected then, and once more right after. Not
    once the user has clicked or typed in it: a click puts the cursor where it is.
    """

    __gtype_name__ = "PenfoldStartSelectedEntry"

    def __init__(self, text: str, end: int) -> None:
        super().__init__(text=text, activates_default=True)
        self._end = end
        self._touched = False
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda _focus: self._select_start())
        self.add_controller(focus)
        click = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", lambda *_arguments: self._touch())
        self.add_controller(click)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda *_arguments: self._touch())
        self.add_controller(keys)

    def do_grab_focus(self) -> bool:
        if self._touched:
            return Gtk.Entry.do_grab_focus(self)
        grabbed = self.grab_focus_without_selecting()
        self._select_start()
        return grabbed

    def _touch(self) -> bool:
        self._touched = True
        return False  # the click or key goes on

    def _select_start(self) -> None:
        if not self._touched:
            self.select_region(0, self._end)
            GLib.idle_add(self._select_start_again)

    def _select_start_again(self) -> bool:
        if not self._touched:
            self.select_region(0, self._end)
        return GLib.SOURCE_REMOVE


def text_question(  # noqa: PLR0913 (the optional check and selection go by name)
    heading: str,
    text: str,
    confirm_label: str,
    on_answer: Callable[[str], object],
    *,
    refusal: Callable[[str], str | None] | None = None,
    selected_end: int | None = None,
) -> Adw.AlertDialog:
    """Return a dialogue that asks for a text, starting with this one selected; present it to ask.

    Enter confirms and Esc cancels. on_answer gets the text, stripped, when it is confirmed; the confirm button is
    greyed out while the text is blank, or while refusal gives a reason not to take it, shown in red under the text.
    With selected_end, only the start of the text up to there is selected (a file's name without its extension).
    """
    entry = Gtk.Entry(text=text, activates_default=True) if selected_end is None else _StartSelected(text, selected_end)
    reason = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, visible=False, css_classes=["error"])
    # With a check, the reason it gives goes under the text.
    extra: Gtk.Widget = entry
    if refusal is not None:
        extra = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        extra.append(entry)
        extra.append(reason)
    dialog = Adw.AlertDialog(heading=heading, extra_child=extra)
    dialog.add_response(RESPONSE_CANCEL, _("_Cancel"))
    dialog.add_response(RESPONSE_CONFIRM, confirm_label)
    dialog.set_response_appearance(RESPONSE_CONFIRM, Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response(RESPONSE_CONFIRM)
    dialog.set_close_response(RESPONSE_CANCEL)

    def on_changed(_entry: Gtk.Entry) -> None:
        answer = entry.get_text().strip()
        refused = refusal(answer) if refusal is not None and answer else None
        reason.set_label(refused or "")
        reason.set_visible(refused is not None)
        dialog.set_response_enabled(RESPONSE_CONFIRM, bool(answer) and refused is None)

    def on_response(_dialog: Adw.AlertDialog, response: str) -> None:
        # Closing the dialogue answers again, with the close response: only the first counts.
        dialog.disconnect_by_func(on_response)
        if response == RESPONSE_CONFIRM:
            on_answer(entry.get_text().strip())

    def on_map(_dialog: Adw.AlertDialog) -> None:
        entry.grab_focus()

    entry.connect("changed", on_changed)
    on_changed(entry)
    dialog.connect("response", on_response)
    dialog.connect("map", on_map)
    return dialog
