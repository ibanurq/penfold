"""The questions of saving a preset: its name, and whether to replace the one that already has it."""

from collections.abc import Callable
from gettext import gettext as _

from gi.repository import Adw, Gtk

from penfold.ui.presets import FORBIDDEN_CHARACTERS, NameProblem, is_valid_name, name_problem

RESPONSE_CANCEL = "cancel"
RESPONSE_SAVE = "save"
RESPONSE_REPLACE = "replace"
NO_BREAK_SPACE = "\u00a0"


def save_preset_question(with_passwords: bool, on_answer: Callable[[str], object]) -> Adw.AlertDialog:
    """Return a dialogue that asks for the name of a preset to save; present it to ask.

    With passwords, it warns that they are kept unencrypted. Save is greyed out while the name is empty or not allowed
    (presets.name_problem); while it is not allowed, a line in red says why. on_answer gets the name, without spaces
    around it, once the dialogue is closed: another question can then be asked.
    """
    entry = Gtk.Entry(placeholder_text=_("Name"), activates_default=True)
    problems = problem_lines()
    why_not = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, visible=False, css_classes=["error"])
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    box.append(entry)
    box.append(why_not)
    body = _("Passwords are saved unencrypted: anyone with the file can read them.") if with_passwords else ""
    dialog = Adw.AlertDialog(heading=_("Save Preset"), body=body, extra_child=box)
    dialog.add_response(RESPONSE_CANCEL, _("_Cancel"))
    dialog.add_response(RESPONSE_SAVE, _("_Save"))
    dialog.set_response_appearance(RESPONSE_SAVE, Adw.ResponseAppearance.SUGGESTED)
    dialog.set_response_enabled(RESPONSE_SAVE, False)
    dialog.set_default_response(RESPONSE_SAVE)
    dialog.set_close_response(RESPONSE_CANCEL)

    def on_changed(_entry: Gtk.Entry) -> None:
        text = entry.get_text()
        problem = name_problem(text)
        if problem is not None:
            why_not.set_label(problems[problem])
        why_not.set_visible(problem is not None)
        dialog.set_response_enabled(RESPONSE_SAVE, is_valid_name(text))

    entry.connect("changed", on_changed)
    dialog.connect("map", lambda _dialog: entry.grab_focus())
    _answer_when_closed(dialog, RESPONSE_SAVE, lambda: on_answer(entry.get_text().strip()))
    return dialog


def problem_lines() -> dict[NameProblem, str]:
    """What the line in red says for each reason a name is not allowed (translated when called)."""
    # The characters go together, on one line: a space that does not break between each one.
    characters = NO_BREAK_SPACE.join(FORBIDDEN_CHARACTERS)
    return {
        # Translators: {characters} are the characters a name cannot have, such as / and :.
        NameProblem.CHARACTERS: _("The name cannot contain these characters: {characters}").format(
            characters=characters
        ),
        # Translators: said of a name such as CON or NUL, which Windows keeps for its devices.
        NameProblem.RESERVED: _("Windows does not allow this name"),
        NameProblem.ENDS_IN_PERIOD: _("The name cannot end in a period"),
    }


def replace_preset_question(name: str, on_replace: Callable[[], object]) -> Adw.AlertDialog:
    """Return a dialogue that asks whether to replace the preset with this name; present it to ask.

    on_replace is called once the dialogue is closed with Replace.
    """
    dialog = Adw.AlertDialog(
        heading=_("Replace “{name}”?").format(name=name), body=_("A preset with this name already exists.")
    )
    dialog.add_response(RESPONSE_CANCEL, _("_Cancel"))
    dialog.add_response(RESPONSE_REPLACE, _("_Replace"))
    dialog.set_response_appearance(RESPONSE_REPLACE, Adw.ResponseAppearance.DESTRUCTIVE)
    dialog.set_default_response(RESPONSE_CANCEL)
    dialog.set_close_response(RESPONSE_CANCEL)
    _answer_when_closed(dialog, RESPONSE_REPLACE, on_replace)
    return dialog


def _answer_when_closed(dialog: Adw.AlertDialog, accept: str, on_accept: Callable[[], object]) -> None:
    """Call on_accept once the dialogue is closed, if it was answered with accept (its first answer).

    A button closes the dialogue before it answers; closing it otherwise answers after: either may come first.
    """
    answers: list[str] = []
    closed: list[bool] = []
    accepted: list[bool] = []

    def answer_if_done() -> None:
        if closed and answers[:1] == [accept] and not accepted:
            accepted.append(True)
            on_accept()

    def on_response(_dialog: Adw.AlertDialog, response: str) -> None:
        answers.append(response)
        answer_if_done()

    def on_closed(_dialog: Adw.AlertDialog) -> None:
        closed.append(True)
        answer_if_done()

    dialog.connect("response", on_response)
    dialog.connect("closed", on_closed)
