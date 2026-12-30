"""What Penfold tells when a file could not be opened: why, as far as it knows, in a heading without the file's name."""

import pytest

from penfold.errors import (
    DamagedPdfError,
    DocumentOpenError,
    EmptyFileError,
    MissingFileError,
    NotPdfError,
    ReadNotAllowedError,
)
from penfold.ui.open_failure import file_reason, open_failure

FAILURES = [
    (NotPdfError, ("This file is not a PDF", ""), "it is neither a PDF nor an image that Penfold can read"),
    (EmptyFileError, ("This file is empty", ""), "it is empty"),
    (DamagedPdfError, ("This PDF is damaged", ""), "it is damaged"),
    (
        MissingFileError,
        ("Could not read the file", "It no longer exists or has been moved."),
        "it no longer exists or has been moved",
    ),
    (
        ReadNotAllowedError,
        ("Could not read the file", "You do not have permission to read it."),
        "you do not have permission to read it",
    ),
    (DocumentOpenError, ("Could not read the file", ""), "it could not be read"),
]


@pytest.mark.parametrize(("kind", "message", "_reason"), FAILURES)
def test_a_file_that_cannot_be_opened_is_told_with_why(
    kind: type[DocumentOpenError], message: tuple[str, str], _reason: str
) -> None:
    """The heading, short enough for one line (a heading in two makes GTK warn), and why in it or under it."""
    assert open_failure(kind("/home/alex/Documents/a name long enough to need two lines.pdf")) == message


@pytest.mark.parametrize(("kind", "_message", "reason"), FAILURES)
def test_among_several_each_file_is_told_by_its_name_with_why(
    kind: type[DocumentOpenError], _message: tuple[str, str], reason: str
) -> None:
    assert file_reason("notes.pdf", kind("/home/alex/notes.pdf")) == f"“notes.pdf”: {reason}"
