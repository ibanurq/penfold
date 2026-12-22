"""What Penfold tells when a PDF could not be saved, and why if it knows."""

from gettext import gettext as _

from penfold.errors import FileInUseError, SaveError


def save_failure(error: SaveError) -> tuple[str, str]:
    """The heading and the body of the message that tells a file could not be saved; the body, empty without a cause.

    The heading does not name the file, which the user has just chosen: libadwaita fits it in a line (a heading in two
    makes GTK warn).
    """
    return _("Could not save the file"), save_cause(error)


def save_cause(error: SaveError) -> str:
    """Why a file could not be saved, only if the user can remedy it: another program has it open (on Windows)."""
    if isinstance(error, FileInUseError):
        return _("Another program has it open. Close it in that program and save again.")
    return ""
