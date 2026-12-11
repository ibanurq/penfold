"""Changing the document information: what Properties applies when it is closed, an edit like any other."""

from penfold.document.document import OpenDocument
from penfold.document.history import Change
from penfold.document.properties import EditableInformation


class ChangeInformation:
    """Give the document another title, author, subject and keywords, as one edit, written when it is saved."""

    changes = Change.INFORMATION

    def __init__(self, document: OpenDocument, information: EditableInformation) -> None:
        """Prepare the change to this information."""
        self._document = document
        self._before = document.information.editable
        self.information = information

    def apply(self) -> None:
        """Give the document the new information."""
        self._document.information = self._document.information.with_editable(self.information)

    def revert(self) -> None:
        """Give the document back the information it had; the date it was saved stays, as it is in its file."""
        self._document.information = self._document.information.with_editable(self._before)
