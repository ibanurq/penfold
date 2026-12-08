"""Changing the initial view: what the PDF asks a reader to show when it is opened, an edit like any other."""

from penfold.document.document import OpenDocument
from penfold.document.history import Change
from penfold.document.initial_view import InitialView


class ChangeInitialView:
    """Give the document another initial view, written when it is saved."""

    changes = Change.INITIAL_VIEW

    def __init__(self, document: OpenDocument, view: InitialView) -> None:
        """Prepare the change of the document's initial view to this one."""
        self._document = document
        self.view = view
        self._before = document.initial_view

    def apply(self) -> None:
        """Give the document the new initial view."""
        self._document.initial_view = self.view

    def revert(self) -> None:
        """Give the document back the initial view it had."""
        self._document.initial_view = self._before
