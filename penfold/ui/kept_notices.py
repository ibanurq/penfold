"""What is told when something deleted from a signed PDF, or a text changed in it, stays in its file.

What was signed is never written again: what changes is added behind it (document/appending.py). So what a page had when
the PDF was opened is no longer shown once deleted, but anyone may still get it out of the file, and whoever deletes a
private note before sending the PDF has to know. What was made since then leaves the file: of it, the usual is told.
"""

from collections.abc import Iterable
from gettext import gettext as _
from gettext import ngettext

from penfold.document.annotations import Annotation
from penfold.document.document import OpenDocument


def count_kept(document: OpenDocument, deleted: Iterable[Annotation]) -> int:
    """How many of the annotations deleted stay in the file."""
    return sum(document.kept_in_file(annotation) is not None for annotation in deleted)


def keeps_text(document: OpenDocument, annotation: Annotation) -> bool:
    """Whether the text of an annotation, about to be changed, stays in the file: it has the one it was read with."""
    read = document.kept_in_file(annotation)
    return read is not None and bool(annotation.text) and read.text == annotation.text


def text_kept_notice() -> str:
    """The notice of a text changed that stays in the file."""
    return _("The previous text is no longer shown, but it is still in the file")


def annotations_kept_notice(count: int, replies: int, kept: int, locked: int = 0) -> str:
    """The notice of deleting some annotations and the replies that go with them, of which some are kept in the file.

    Locked is how many of those chosen were locked, and stay as they were.
    """
    if kept < count + replies:
        notice = _some_kept(count + replies, kept)
    elif replies:
        chosen = ngettext("The annotation", "{count} annotations", count).format(count=count)
        # Translators: {annotations} is "The annotation" or "2 annotations".
        notice = ngettext(
            "{annotations} and {count} reply are no longer shown, but they are still in the file",
            "{annotations} and {count} replies are no longer shown, but they are still in the file",
            replies,
        ).format(annotations=chosen, count=replies)
    else:
        notice = ngettext(
            "The annotation is no longer shown, but it is still in the file",
            "{count} annotations are no longer shown, but they are still in the file",
            count,
        ).format(count=count)
    if not locked:
        return notice
    # Translators: what follows the annotations deleted, as in "2 annotations are no longer shown, but they are still in
    # the file; 1 locked one is still shown".
    return ngettext(
        "{deleted}; {count} locked one is still shown", "{deleted}; {count} locked ones are still shown", locked
    ).format(deleted=notice, count=locked)


def replies_kept_notice(count: int, kept: int) -> str:
    """The notice of deleting a reply and those under it (in a comment's dialogue), some of them kept in the file."""
    if kept < count:
        return _some_kept(count, kept)
    return ngettext(
        "The reply is no longer shown, but it is still in the file",
        "{count} replies are no longer shown, but they are still in the file",
        count,
    ).format(count=count)


def _some_kept(count: int, kept: int) -> str:
    return ngettext(
        "{count} annotations are no longer shown, but {kept} is still in the file",
        "{count} annotations are no longer shown, but {kept} are still in the file",
        kept,
    ).format(count=count, kept=kept)


def attachments_kept_notice(count: int, kept: int, locked: int = 0) -> str:
    """The notice of deleting files attached to pages, of which some are kept in the document's file.

    Locked is how many of those chosen were locked, and stay as they were.
    """
    if kept < count:
        notice = ngettext(
            "{count} attachments are no longer shown, but {kept} is still in the document",
            "{count} attachments are no longer shown, but {kept} are still in the document",
            kept,
        ).format(count=count, kept=kept)
    else:
        notice = ngettext(
            "The attachment is no longer shown, but it is still in the document",
            "{count} attachments are no longer shown, but they are still in the document",
            count,
        ).format(count=count)
    if not locked:
        return notice
    # Translators: what follows the attachments deleted, as in "2 attachments are no longer shown, but they are still in
    # the document; 1 locked attachment is still shown".
    return ngettext(
        "{deleted}; {count} locked attachment is still shown",
        "{deleted}; {count} locked attachments are still shown",
        locked,
    ).format(deleted=notice, count=locked)
