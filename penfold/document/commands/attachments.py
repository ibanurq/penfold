"""Edits of the files attached to the document as a whole: adding, renaming and deleting them.

Each is an edit that can be undone like any other; saving writes them (saving.py).
"""

from collections.abc import Iterable
from dataclasses import replace

from penfold.document.attachments import Attachment, in_order, with_free_names
from penfold.document.document import OpenDocument
from penfold.document.history import Change


class AddAttachments:
    """Attach files to the document, as one edit; a name another attachment has is changed: "photo (2).png"."""

    changes = Change.ATTACHMENTS

    def __init__(self, document: OpenDocument, attachments: Iterable[Attachment]) -> None:
        """Prepare attaching files taken with document.take_file.

        Raises:
            ValueError: none is given.
        """
        self._document = document
        self.attachments = with_free_names(attachments, document.attachments)
        if not self.attachments:
            message = "no attachments given"
            raise ValueError(message)
        self._before = list(document.attachments)

    def apply(self) -> None:
        """Add the attachments, in the order of the names."""
        self._document.attachments = in_order([*self._before, *self.attachments])

    def revert(self) -> None:
        """Take them away again."""
        self._document.attachments = list(self._before)


class RenameAttachment:
    """Give an attachment another name, which no other attachment has."""

    changes = Change.ATTACHMENTS

    def __init__(self, document: OpenDocument, attachment: Attachment, name: str) -> None:
        """Prepare renaming an attachment of the document; see name_taken.

        Raises:
            ValueError: the attachment is not in the document, the name is empty or another attachment has it.
        """
        if attachment not in document.attachments:
            message = f"{attachment.name} is not attached to the document"
            raise ValueError(message)
        if not name.strip() or name_taken(document, attachment, name):
            message = f"cannot rename {attachment.name} to {name!r}"
            raise ValueError(message)
        self._document = document
        self._before = list(document.attachments)
        self.attachment = replace(attachment, name=name)
        self._after = in_order([self.attachment if item == attachment else item for item in self._before])

    def apply(self) -> None:
        """Rename it."""
        self._document.attachments = list(self._after)

    def revert(self) -> None:
        """Give it back its name."""
        self._document.attachments = list(self._before)


def name_taken(document: OpenDocument, attachment: Attachment, name: str) -> bool:
    """Whether another attachment of the document has this name (the standard wants each to have its own)."""
    return any(item.name == name and item.key != attachment.key for item in document.attachments)


class DeleteAttachments:
    """Take attachments away from the document, as one edit."""

    changes = Change.ATTACHMENTS

    def __init__(self, document: OpenDocument, attachments: Iterable[Attachment]) -> None:
        """Prepare deleting attachments of the document.

        Raises:
            ValueError: none is given, or one is not in the document.
        """
        self.attachments = list(attachments)
        if not self.attachments:
            message = "no attachments given"
            raise ValueError(message)
        if any(attachment not in document.attachments for attachment in self.attachments):
            message = "an attachment to delete is not in the document"
            raise ValueError(message)
        self._document = document
        self._before = list(document.attachments)

    def apply(self) -> None:
        """Take the attachments away."""
        keys = {attachment.key for attachment in self.attachments}
        self._document.attachments = [item for item in self._before if item.key not in keys]

    def revert(self) -> None:
        """Put them back."""
        self._document.attachments = list(self._before)
