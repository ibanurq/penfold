"""Changing the protection and the initial view: what "Protection and Initial View" applies, an edit like any other."""

from penfold.document.document import OpenDocument
from penfold.document.history import Change
from penfold.document.initial_view import InitialView
from penfold.document.protection import Protection


class ChangeProtectionAndView:
    """Give the document another protection, another initial view or both, as one edit, written when it is saved."""

    def __init__(
        self, document: OpenDocument, *, protection: Protection | None = None, view: InitialView | None = None
    ) -> None:
        """Prepare the change to this protection and this initial view; None keeps the document's."""
        self._document = document
        self._before = (document.protection, document.initial_view)
        self.protection = document.protection if protection is None else protection
        self.view = document.initial_view if view is None else view
        changed = Change(0)
        if self.protection != document.protection:
            changed |= Change.PROTECTION
        if self.view != document.initial_view:
            changed |= Change.INITIAL_VIEW
        self.changes = changed

    def apply(self) -> None:
        """Give the document the new protection and initial view."""
        self._document.protection = self.protection
        self._document.initial_view = self.view

    def revert(self) -> None:
        """Give the document back the protection and the initial view it had."""
        self._document.protection, self._document.initial_view = self._before
