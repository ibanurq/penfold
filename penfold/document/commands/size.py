"""Reducing the size of the document, as one edit."""

from penfold.document.annotations import Annotation
from penfold.document.document import OpenDocument
from penfold.document.history import Change
from penfold.document.size_reduction import ReducedDocument
from penfold.document.sources import SourceFile


class ReduceSize:
    """Put a reduced document in place (size_reduction.reduce_size).

    Its sources are read from their new versions, with smaller images, the annotations whose drawing is smaller take the
    place of theirs, and it is saved compactly if that takes less. Undoing gives it back what it had.
    """

    changes = Change.PAGES | Change.ANNOTATIONS

    def __init__(self, document: OpenDocument, reduced: ReducedDocument) -> None:
        """Prepare putting in place what reducing the document, as it is now, made."""
        self._document = document
        self._reduced = reduced
        self._before: dict[int, SourceFile] = {}
        self._saved_compact = document.saves_compact

    def apply(self) -> None:
        """Read the sources from their new versions, and put the smaller drawings of the annotations."""
        self._before = {
            source: self._document.read_from(source, version) for source, version in self._reduced.versions.items()
        }
        self._put({id(before): after for before, after in self._reduced.annotations})
        self._document.saves_compact = self._reduced.compact

    def revert(self) -> None:
        """Read the sources again from the versions they had, and put back the drawings."""
        self._document.saves_compact = self._saved_compact
        self._put({id(after): before for before, after in self._reduced.annotations})
        for source, version in self._before.items():
            self._document.read_from(source, version)

    def _put(self, replaced: dict[int, Annotation]) -> None:
        """Put some annotations in the place of others, known by themselves: some may have been added since."""
        self._document.annotations = [replaced.get(id(item), item) for item in self._document.annotations]
