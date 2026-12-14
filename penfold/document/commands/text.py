"""Recognized text: put on top of the pages it was read on, as one edit."""

from collections.abc import Mapping

from penfold.document.document import OpenDocument
from penfold.document.history import Change
from penfold.document.sources import SourceFile


class AddTextLayers:
    """Put the text recognized on some pages on top of them: their sources are read from new versions of their PDFs.

    The versions come from text_layers.new_versions; undoing reads the sources from the versions they had before.
    """

    changes = Change.PAGES

    def __init__(self, document: OpenDocument, versions: Mapping[int, SourceFile], page_count: int) -> None:
        """Prepare reading some sources, by their position, from new versions with the text of page_count pages."""
        self._document = document
        self._versions = dict(versions)
        self._before: dict[int, SourceFile] = {}
        self.page_count = page_count

    def apply(self) -> None:
        """Read the sources from their new versions."""
        self._before = {source: self._document.read_from(source, version) for source, version in self._versions.items()}

    def revert(self) -> None:
        """Read them again from the versions they had."""
        for source, version in self._before.items():
            self._document.read_from(source, version)
