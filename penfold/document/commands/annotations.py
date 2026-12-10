"""Annotation edits: making, changing and deleting them.

Each is an edit that can be undone like any other.
"""

from collections.abc import Iterable, Sequence
from dataclasses import replace

from penfold.document.annotations import Annotation
from penfold.document.document import OpenDocument
from penfold.document.history import Change


class AddAnnotations:
    """Add annotations made in Penfold to pages of the document, as one edit (a highlight over several pages)."""

    changes = Change.ANNOTATIONS

    def __init__(self, document: OpenDocument, annotations: Iterable[Annotation]) -> None:
        """Prepare the addition of new annotations.

        Raises:
            ValueError: none is given, one is not managed by Penfold, or its page is not in the document.
        """
        self.annotations = list(annotations)
        if not self.annotations:
            message = "no annotations given"
            raise ValueError(message)
        for annotation in self.annotations:
            if not annotation.managed:
                message = "only annotations made in Penfold can be added"
                raise ValueError(message)
            if document.page_position(annotation.page) is None:
                message = f"page {annotation.page} is not in the document"
                raise ValueError(message)
        self._document = document

    def apply(self) -> None:
        """Put the annotations on their pages."""
        self._document.annotations = [*self._document.annotations, *self.annotations]

    def revert(self) -> None:
        """Take them away again."""
        added = {id(annotation) for annotation in self.annotations}
        self._document.annotations = [item for item in self._document.annotations if id(item) not in added]


class DeleteAnnotations:
    """Delete annotations of the document, those made in Penfold or read from the PDF, as one edit."""

    changes = Change.ANNOTATIONS

    def __init__(self, document: OpenDocument, annotations: Iterable[Annotation]) -> None:
        """Prepare the deletion of annotations of the document.

        Raises:
            ValueError: none is given, or one is not in the document.
        """
        chosen = {id(annotation) for annotation in annotations}
        if not chosen:
            message = "no annotations given"
            raise ValueError(message)
        # Where each one is, to put it back in its place.
        self._places = [
            (place, annotation) for place, annotation in enumerate(document.annotations) if id(annotation) in chosen
        ]
        if len(self._places) != len(chosen):
            message = "an annotation to delete is not in the document"
            raise ValueError(message)
        self._document = document

    @property
    def annotations(self) -> list[Annotation]:
        """The annotations deleted, in the order of the document."""
        return [annotation for _place, annotation in self._places]

    def apply(self) -> None:
        """Take the annotations away."""
        deleted = {id(annotation) for annotation in self.annotations}
        self._document.annotations = [item for item in self._document.annotations if id(item) not in deleted]

    def revert(self) -> None:
        """Put them back where they were."""
        annotations = list(self._document.annotations)
        for place, annotation in self._places:
            annotations.insert(place, annotation)
        self._document.annotations = annotations


class ChangeAnnotation:
    """Put a changed copy of an annotation in its place: another colour, format, text, place or size.

    The copy is managed: Penfold draws it and writes it when the document is saved. One read from a PDF keeps its
    origin, so that saving takes the original out of its page; or else it was only moved, locked, unlocked or renamed
    (a file attachment's file), keeping its drawing, and saving changes it in its page. Others may change alongside it
    in the same edit (the other comments of its conversation: conversations.py).
    """

    changes = Change.ANNOTATIONS

    def __init__(
        self,
        document: OpenDocument,
        annotation: Annotation,
        changed: Annotation,
        alongside: Sequence[tuple[Annotation, Annotation]] = (),
    ) -> None:
        """Prepare the change of an annotation of the document, and of others alongside it.

        Raises:
            ValueError: an annotation is not in the document, or its copy is not a managed copy of it.
        """
        for before in (annotation, *(other for other, _changed in alongside)):
            if not any(item is before for item in document.annotations):
                message = "the annotation to change is not in the document"
                raise ValueError(message)
        self._document = document
        self.annotation = annotation
        self.changed = _checked(annotation, changed)
        self.alongside = [(other, _checked(other, follower)) for other, follower in alongside]

    def apply(self) -> None:
        """Put the changed copies in the annotations' places."""
        self._swap(self.annotation, self.changed)
        for other, follower in self.alongside:
            self._swap(other, follower)

    def revert(self) -> None:
        """Put the annotations back as they were."""
        self._swap(self.changed, self.annotation)
        for other, follower in self.alongside:
            self._swap(follower, other)

    def retouch(self, changed: Annotation) -> None:
        """Change the copy again while it is being edited (Format…); use it through OpenDocument.amend.

        Raises:
            ValueError: the copy is not a managed copy of the annotation.
        """
        current, self.changed = self.changed, _checked(self.annotation, changed)
        self._swap(current, self.changed)

    def _swap(self, old: Annotation, new: Annotation) -> None:
        self._document.annotations = [new if item is old else item for item in self._document.annotations]


def _checked(before: Annotation, changed: Annotation) -> Annotation:
    """A changed copy of an annotation, if it is one.

    Raises:
        ValueError: it is not drawn and written by Penfold, nor only moved, locked, unlocked or renamed, or it is on
            another page, of another kind or from another place of the PDF.
    """
    # Unlocked or renamed back as it was read, one of a PDF is no longer changed: only its flags or its file's name
    # tell it from the one before.
    as_read = replace(changed, flags=before.flags, file=before.file) == before
    if not changed.managed and not changed.changed_as_is and not as_read:
        message = "a changed annotation is drawn and written by Penfold, unless only moved, (un)locked or renamed"
        raise ValueError(message)
    if (changed.page, changed.kind, changed.origin) != (before.page, before.kind, before.origin):
        message = "a changed annotation keeps its page, kind and origin"
        raise ValueError(message)
    return changed
