"""Asking for a short text, such as the title of a bookmark: an alert dialogue with a text box."""

from collections.abc import Callable
from gettext import gettext as _

from gi.repository import Adw, Gtk

RESPONSE_CANCEL = "cancel"
RESPONSE_CONFIRM = "confirm"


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
    entry = Gtk.Entry(text=text, activates_default=True)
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
        if selected_end is not None:
            entry.select_region(0, selected_end)

    entry.connect("changed", on_changed)
    on_changed(entry)
    dialog.connect("response", on_response)
    dialog.connect("map", on_map)
    return dialog
