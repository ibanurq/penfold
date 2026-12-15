"""Recognized text: put on top of the pages it was read on, as one edit."""

from collections.abc import Mapping

from penfold.document.document import OpenDocument
from penfold.document.history import Change
from penfold.document.pages import FULL_TURN
from penfold.document.sources import SourceFile, locate


class AddTextLayers:
    """Put the text recognized on some pages on top of them: their sources are read from new versions of their PDFs.

    The versions come from text_layers.new_versions; undoing reads the sources from the versions they had before. A page
    read with a turn of Penfold's has it as its own in the new version: it loses it from Penfold's, and looks the same.
    A page turned upright to be read has that turn as its own too, and keeps it: it shows upright.
    """

    changes = Change.PAGES

    def __init__(
        self,
        document: OpenDocument,
        versions: Mapping[int, SourceFile],
        page_count: int,
        turned: Mapping[int, int] | None = None,
    ) -> None:
        """Prepare reading some sources, by their position, from new versions with the text of page_count pages.

        Turned says how much the pages turned upright are turned in them, by their source index (recognition.Outcome).
        """
        self._document = document
        self._versions = dict(versions)
        self._turned = dict(turned or {})
        self._before: dict[int, SourceFile] = {}
        # How much Penfold's turn of each page goes, by its position, in degrees clockwise: what the page turns more on
        # its own in the new versions, but for turning it upright.
        self._turns: dict[int, int] = {}
        self.page_count = page_count

    def apply(self) -> None:
        """Read the sources from their new versions; a turn a page now has as its own, Penfold no longer gives it.

        Except the turn that turned it upright: that one stays.
        """
        before = self._own_turns()
        self._before = {source: self._document.read_from(source, version) for source, version in self._versions.items()}
        after = self._own_turns()
        pages = self._document.pages
        more = {
            position: (after[position] - turn - self._turned.get(pages[position].source_index, 0)) % FULL_TURN
            for position, turn in before.items()
        }
        self._turns = {position: turn for position, turn in more.items() if turn}
        self._turn(-1)

    def revert(self) -> None:
        """Give the pages back Penfold's turns, and read the sources again from the versions they had."""
        self._turn(1)
        for source, version in self._before.items():
            self._document.read_from(source, version)

    def _own_turns(self) -> dict[int, int]:
        """The turn of their own of the pages of the sources read anew, by their position."""
        spans = self._document.sources.spans
        return {
            position: self._document.own_rotation(page.source_index)
            for position, page in enumerate(self._document.pages)
            if locate(spans, page.source_index)[0] in self._versions
        }

    def _turn(self, sign: int) -> None:
        pages = self._document.pages
        for position, turn in self._turns.items():
            pages[position] = pages[position].rotated(sign * turn)
