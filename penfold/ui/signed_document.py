"""What a window says of a PDF that came signed or declares itself as PDF/A, and what is particular in saving it.

A banner on top says that it is signed as soon as it opens, and an icon in front of the title says what may be done with
it, in its tooltip. "View Signatures" shows them in the side panel and takes the banner away; the icon stays. Its
changes, only in its annotations and its bookmarks, are saved over it, as the file signed can be got back from it: only
if it cannot are they kept in another file, so that the one that came signed stays as it is. The copy made by signing is
named here too.

"View Signed File", in the window of a signature, shows the file in which it was made, in another window and only to be
read: its banner says whose signature it is, and Save As saves it as it was, byte for byte.

The changes of a PDF/A are always kept in another file, that no longer declares itself as such (document/pdf_a.py). A
banner says so until it is dismissed, but not if it is signed too: only what is said of a signed PDF is said then.
"""

import re
import threading
from collections.abc import Callable
from gettext import gettext as _
from gettext import ngettext
from pathlib import Path
from typing import TYPE_CHECKING

from gi.repository import GLib

from penfold.document.document import OpenDocument
from penfold.document.names import free_name
from penfold.document.signature_limits import AllowedChanges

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
        """Say what may be done with the document now: Preferences may let more, or less."""
        document = self._window.document
        signed = document is not None and document.signed
        is_version = document is not None and document.signed_version is not None
        banner = self._window.signatures_banner
        if document is not None and signed:  # Without a document, the banner keeps its text while it goes.
            banner.set_title(signed_notice(document))
            banner.set_button_label(None if is_version else _("View Signatures"))
        # That of a signed version stays: whoever reads it has to know what it is.
        banner.set_revealed(signed and (is_version or not self._seen))
        described = describe_signed(document) if document is not None and signed else ""
        self._window.document_header.show_signed(described)

    def _on_signatures_viewed(self, _banner: object) -> None:
        self._seen = True
        self.update()


class PdfANotice:
    """The banner of a window with a document that declares itself as PDF/A, until it is dismissed."""

    def __init__(self, window: "PenfoldWindow") -> None:
        """Follow "Got It", in the banner of the window."""
        self._window = window
        self._dismissed = False
        window.pdf_a_banner.connect("button-clicked", self._on_dismissed)

    def show_document(self) -> None:
        """Say it of a document just opened, if it declares it."""
        self._dismissed = False
        self.update()

    def update(self) -> None:
        """Say it while it is so: saved with changes, the document is a copy that no longer declares it."""
        document = self._window.document
        declares = document is not None and document.pdf_a is not None and not document.signed
        self._window.pdf_a_banner.set_revealed(declares and not self._dismissed)

    def _on_dismissed(self, _banner: object) -> None:
        self._dismissed = True
        self.update()


def signed_notice(document: OpenDocument) -> str:
    """What the banner says of a signed PDF; of a signed version of one, whose signature it is."""
    if document.signed_version is not None:
        name = document.signed_version.name
        if not name:
            return _("Signed version, not verified. Read-only")
        return _("Version signed by {name}, not verified. Read-only").format(name=name)
    return _("Digitally signed document")


def describe_signed(document: OpenDocument) -> str:
    """What may be done with a signed PDF (the tooltip of its icon): what its signatures allow, and what Preferences do.

    Of its passwords and permissions it says nothing: the lock next to it does.
    """
    if document.signed_version is not None:
        return signed_notice(document)
    if not document.can_be_changed:
        return _("The document cannot be changed because of its internal structure.")
    count = len(document.signatures)
    allowed = [name for name, is_allowed in signed_changes(document.allowed_by_signers) if is_allowed]
    ending = _what_preferences_let(document, count)
    if not allowed:
        nothing = ngettext(
            "The signature does not allow changing the document.",
            "The signatures do not allow changing the document.",
            count,
        )
        return f"{nothing}\n\n{ending}"
    heading = ngettext("The signature allows these changes:", "The signatures allow these changes:", count)
    # An empty line on each side of the list, as in the tooltip of the lock.
    return "\n".join([heading, "", *(f"• {name}" for name in allowed), "", ending])


def signed_changes(allowed: AllowedChanges) -> list[tuple[str, bool]]:
    """The name of each change that a signature may allow, and whether it does."""
    return [
        (_("Annotate"), allowed.annotate),
        (_("Fill In Forms"), allowed.fill_forms),
        # Translators: one of the changes that a digital signature may allow: adding another signature.
        (_("Sign"), allowed.sign),
    ]


def _what_preferences_let(document: OpenDocument, count: int) -> str:
    """What can be done despite the signatures of a PDF, as many as count, or could be if Preferences let."""
    if not document.can_invalidate_signatures:
        if document.allowed_by_signers.annotate:
            return _("In Preferences, you can allow adding bookmarks.")
        return _("In Preferences, you can allow adding annotations and/or bookmarks.")
    if document.allowed_by_signers.annotate:
        return ngettext(
            "As set in Preferences, you can add bookmarks, but the signature will be invalidated.",
            "As set in Preferences, you can add bookmarks, but the signatures will be invalidated.",
            count,
        )
    return ngettext(
        "As set in Preferences, you can add annotations and/or bookmarks, but the signature will be invalidated.",
        "As set in Preferences, you can add annotations and/or bookmarks, but the signatures will be invalidated.",
        count,
    )


def shown_file_name(document: OpenDocument) -> str:
    """The file name a window shows for a document: that of a signed version says that it is one."""
    if document.signed_version is None:
        return document.file_name
    return _signed_version_name(document.file_name)


def _signed_version_name(name: str) -> str:
    # Translators: the file in which a signature of a PDF was made, in the title of its window ("contract.pdf (signed
    # version)") and in the name proposed to save it apart ("contract (signed version).pdf").
    return _("{file_name} (signed version)").format(file_name=name)


class SignedFileLook:
    """Whether the file signed can be got back from the document shown, found out in the background as it opens.

    Reading all of a large file would hold the window for a moment. Until it is known, it is taken for one that can, as
    nearly all can.
    """

    def __init__(self, document: OpenDocument, on_known: Callable[[], object]) -> None:
        """Start looking; on_known is told, in the main thread, once it is known (unless it is no longer wanted)."""
        self._found = True
        self._on_known: Callable[[], object] | None = on_known

        def look() -> None:
            self._found = document.keeps_signed_file
            GLib.idle_add(self._tell)

        self._thread = threading.Thread(target=look, name="penfold-signed-file", daemon=True)
        self._thread.start()

    @property
    def seems_kept(self) -> bool:
        """Whether it can, as far as it is known now."""
        return self._found

    @property
    def is_kept(self) -> bool:
        """Whether it can, waiting until it is known."""
        self._thread.join()
        return self._found

    def leave(self) -> None:
        """Wait until it no longer reads the document, which is about to be closed, and tell nothing."""
        self._on_known = None
        self._thread.join()

    def _tell(self) -> bool:
        if self._on_known is not None:
            self._on_known()
        return GLib.SOURCE_REMOVE


def saves_over(document: OpenDocument, *, keeps_signed_file: bool) -> bool:
    """Whether Save writes over the file of a document; if not, only Save As saves it.

    That of a signed PDF, if the file signed can be got back from it afterwards (or it is already a copy of it). If it
    cannot be changed at all, there is nothing to save. That of a PDF/A that is not signed stays as it came: its copy,
    saved with changes, is a PDF as any other.
    """
    if not document.signed:
        return document.pdf_a is None
    # What was done while Preferences let it is saved too once they no longer do.
    could_change = document.permissions.annotate or document.can_edit_bookmarks or document.could_invalidate_signatures
    return document.can_be_changed and could_change and (document.saved_in_copy or keeps_signed_file)


def proposed_path(document: OpenDocument, *, apart: bool = False) -> Path:
    """The file Save As proposes for a document: its own, or for a signed PDF or a PDF/A with changes, one next to it.

    "contract.pdf" gives "contract_annotated.pdf" if it is signed, or else "contract_modified.pdf"; with a number,
    "contract_annotated (2).pdf", if it is taken; a copy annotated another day, already named so, gives the next number.
    For a signed version, "contract (signed version).pdf". With apart, never its own: "contract (2).pdf".
    """
    path = document.path
    proposed = _proposed_by_kind(document)
    if apart and proposed == path:
        return path.with_name(free_name(path.name, _names_beside(path)))
    return proposed


def _proposed_by_kind(document: OpenDocument) -> Path:
    path = document.path
    if document.signed_version is not None:
        return path.with_name(free_name(f"{_signed_version_name(path.stem)}.pdf", _names_beside(path)))
    if document.saved_in_copy or not document.is_modified:
        return path
    if document.signed:
        # Translators: the name proposed for the copy of a signed PDF with its annotations; {name} is the document's
        # file name without ".pdf".
        return _marked_path(path, _("{name}_annotated"))
    if document.pdf_a is not None:
        # Translators: the name proposed for the copy with changes of a document that declares itself as PDF/A; {name}
        # is the document's file name without ".pdf".
        return _marked_path(path, _("{name}_modified"))
    return path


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
