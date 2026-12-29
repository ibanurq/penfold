"""What a window says of a signed PDF, and what is particular in saving it.

A banner on top says what may be done with it as soon as it opens, and an icon in front of the title says the same, in
its tooltip. "View Signatures" shows them in the side panel and takes the banner away; the icon stays. Its changes, only
in its annotations, are kept in another file, so that the one that came signed stays as it is, unless Preferences say to
save over it. The copy made by signing is named here too.

"View Signed File", in the window of a signature, shows the file in which it was made, in another window and only to be
read: its banner says whose signature it is, and Save As saves it as it was, byte for byte.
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
    """The banner of a window with a signed PDF, until its signatures are seen, and the icon in front of its title."""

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
        is_version = document is not None and document.signed_version is not None
        banner = self._window.signatures_banner
        if signed:  # Without a document, the banner keeps its text while it goes.
            banner.set_title(notice)
            banner.set_button_label(None if is_version else _("View Signatures"))
        # That of a signed version stays: whoever reads it has to know what it is.
        banner.set_revealed(signed and (is_version or not self._seen))
        self._window.document_header.show_signed(notice)

    def _on_signatures_viewed(self, _banner: object) -> None:
        self._seen = True
        self.update()


def signed_notice(document: OpenDocument) -> str:
    """What may be done with a signed PDF, in a sentence; of a signed version of one, whose signature it is."""
    if document.signed_version is not None:
        name = document.signed_version.name
        if not name:
            return _("Signed version, not verified. Read-only")
        return _("Version signed by {name}, not verified. Read-only").format(name=name)
    can_be_annotated = document.permissions.annotate
    if not can_be_annotated or document.signing_limit is not None:
        return _limited_notice(can_be_annotated=can_be_annotated, can_be_signed=document.can_be_signed)
    if _saves_signed():
        return _("Document with digital signatures")
    return _("Document with digital signatures. Changes are saved in a copy")


def _limited_notice(*, can_be_annotated: bool, can_be_signed: bool) -> str:
    """What may be done with a signed PDF to which not everything that Penfold can do is allowed."""
    if can_be_annotated and can_be_signed:
        return _("Document with digital signatures. Annotating and signing are allowed")
    if can_be_annotated:
        return _("Document with digital signatures. Only annotating is allowed")
    if can_be_signed:
        return _("Document with digital signatures. Signing is allowed")
    return _("Document with digital signatures. Changes are not allowed")


def shown_file_name(document: OpenDocument) -> str:
    """The file name a window shows for a document: that of a signed version says that it is one."""
    if document.signed_version is None:
        return document.file_name
    return _signed_version_name(document.file_name)


def _signed_version_name(name: str) -> str:
    # Translators: the file in which a signature of a PDF was made, in the title of its window ("contract.pdf (signed
    # version)") and in the name proposed to save it apart ("contract (signed version).pdf").
    return _("{file_name} (signed version)").format(file_name=name)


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
    another day, already named so, gives the next number. For a signed version, "contract (signed version).pdf".
    """
    path = document.path
    if document.signed_version is not None:
        return path.with_name(free_name(f"{_signed_version_name(path.stem)}.pdf", _names_beside(path)))
    if not document.signed or document.saved_in_copy or not document.is_modified:
        return path
    # Translators: the name proposed for the copy of a signed PDF with its annotations; {name} is the document's file
    # name without ".pdf".
    return _marked_path(path, _("{name}_annotated"))


def signed_path(document: OpenDocument) -> Path:
    """The file proposed for the signed copy of a document, next to its own: "contract_signed.pdf".

    Signed again, or with that name taken, "contract_signed (2).pdf".
    """
    # Translators: the name proposed for the signed copy of a document; {name} is its file name without ".pdf".
    return _marked_path(document.path, _("{name}_signed"))


def _marked_path(path: Path, pattern: str) -> Path:
    """A file not taken next to another, its name marked with a pattern; one marked so already gets the next number."""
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
