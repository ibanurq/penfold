"""What Penfold tells when a PDF could not be saved, and why if it knows."""

from gettext import gettext as _

from penfold.errors import FileInUseError, SaveError


def save_failure(name: str, error: SaveError) -> tuple[str, str]:
    """The heading and the body of the message that tells a file could not be saved; the body, empty without a cause.

    A cause is told only if the user can remedy it: another program has the file open (on Windows).
    """
    heading = _("Could not save “{name}”").format(name=name)
    if isinstance(error, FileInUseError):
        return heading, _("Another program has it open. Close it in that program and save again.")
    return heading, ""
