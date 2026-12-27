"""What a window says of a signed PDF, and what is particular in saving it.

A banner on top says what may be done with it as soon as it opens. "View Signatures" shows them in the side panel and
takes the banner away, and an icon in front of the title goes on saying the same, in its tooltip. Its changes, only in
its annotations, are kept in another file, so that the one that came signed stays as it is, unless Preferences say to
save over it.
"""

import re
from gettext import gettext as _
from pathlib import Path
from typing import TYPE_CHECKING

from gi.repository import Gio

from penfold import config
from penfold.document.document import OpenDocument
from penfold.document.names import free_name
from penfold.ui.preferences_dialog import SAVE_SIGNED_KEY

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

# The number of a name that was taken, at its end: "contract_annotated (2)".
NUMBER = re.compile(r" \(\d+\)\Z")


class SignedNotice:
    """The banner of a window with a signed PDF and, once its signatures are seen, the icon that takes its place."""

    def __init__(self, window: "PenfoldWindow") -> None:
        """Follow "View Signatures", in the banner of the window."""
        self._window = window
        self._seen = False
        window.signatures_banner.connect("button-clicked", self._on_signatures_viewed)

    def show_document(self) -> None:
        """Say it of a document just opened, if it is signed."""
        self._seen = False
        self.update()

    def update(self) -> None:
        """Say what may be done with the document now: Preferences may have changed."""
        document = self._window.document
        signed = document is not None and document.signed
        notice = signed_notice(document) if document is not None and signed else ""
        if signed:  # Without a document, the banner keeps its text while it goes.
            self._window.signatures_banner.set_title(notice)
        self._window.signatures_banner.set_revealed(signed and not self._seen)
        self._window.document_header.show_signed(notice if self._seen else "")

    def _on_signatures_viewed(self, _banner: object) -> None:
        self._seen = True
        self.update()


def signed_notice(document: OpenDocument) -> str:
    """What may be done with a signed PDF, in a sentence."""
    if not document.permissions.annotate:
        return _("Document with digital signatures. Changes are not allowed")
    if document.signing_limit is not None:
        return _("Document with digital signatures. Only annotating is allowed")
    if _saves_signed():
        return _("Document with digital signatures")
    return _("Document with digital signatures. Changes are saved in a copy")


def saves_over(document: OpenDocument) -> bool:
    """Whether Save writes over the file of a document; if not, only Save As saves it.

    That of a signed PDF stays as it came, unless Preferences say otherwise; once saved in a copy, Save writes over the
    copy. If it cannot be changed at all, there is nothing to save.
    """
    if not document.signed:
        return True
    return document.permissions.annotate and (document.saved_in_copy or _saves_signed())


def _saves_signed() -> bool:
    return Gio.Settings(schema_id=config.APP_ID).get_boolean(SAVE_SIGNED_KEY)


def proposed_path(document: OpenDocument) -> Path:
    """The file Save As proposes for a document: its own, or for a signed PDF with changes, one next to it.

    "contract.pdf" gives "contract_annotated.pdf", or "contract_annotated (2).pdf" if it is taken; a copy annotated
    another day, already named so, gives the next number.
    """
    path = document.path
    if not document.signed or document.saved_in_copy or not document.is_modified:
        return path
    # Translators: the name proposed for the copy of a signed PDF with its annotations; {name} is the document's file
    # name without ".pdf".
    pattern = _("{name}_annotated")
    before, after = pattern.split("{name}")
    stem = NUMBER.sub("", path.stem)
    named_so = stem.startswith(before) and stem.endswith(after)
    name = f"{stem if named_so else pattern.format(name=path.stem)}.pdf"
    return path.with_name(free_name(name, _names_beside(path)))


def _names_beside(path: Path) -> set[str]:
    """The names taken in the folder of a file, as far as Penfold can see them."""
    try:
        return {path.name, *(item.name for item in path.parent.iterdir())}
    except OSError:
        return {path.name}
