"""Conversations: an annotation and the replies that answer it (/IRT), with theirs, on its page (annotations.py).

A conversation goes as a whole: deleting a message takes away the replies that hang from it; moving a comment moves
the comments of its conversation as far, and giving it a colour gives them that colour, so that other viewers, which
show each message, show them together.
"""

from dataclasses import replace

from penfold.document.annotations import Annotation, Kind, managed_copy
from penfold.document.geometry import Size
from penfold.document.reshaping import moved


def with_replies(annotations: list[Annotation], chosen: list[Annotation]) -> list[Annotation]:
    """The chosen annotations and every reply that hangs from them, in the order of the annotations."""
    keys = {annotation.key for annotation in chosen}
    taken = {id(annotation) for annotation in chosen}
    grown = True
    while grown:
        grown = False
        for annotation in annotations:
            if id(annotation) not in taken and annotation.in_reply_to in keys:
                taken.add(id(annotation))
                keys.add(annotation.key)
                grown = True
    return [annotation for annotation in annotations if id(annotation) in taken]


def conversation(annotations: list[Annotation], message: Annotation) -> list[Annotation]:
    """Every message of the conversation of one: the first, and all that hang from it."""
    by_key = {annotation.key: annotation for annotation in annotations if annotation.page == message.page}
    first, seen = message, {message.key}
    while first.in_reply_to in by_key and first.in_reply_to not in seen:
        first = by_key[first.in_reply_to]
        seen.add(first.key)
    return with_replies(annotations, [first])


def changed_alongside(
    annotations: list[Annotation], before: Annotation, changed: Annotation, page_size: Size
) -> list[tuple[Annotation, Annotation]]:
    """The other comments of a comment's conversation, changed as it was: moved as far, given its new colour.

    Only comments go with it; one of a PDF that only moves keeps its own drawing.
    """
    if before.kind is not Kind.COMMENT:
        return []
    offset = (changed.rectangle[0] - before.rectangle[0], changed.rectangle[1] - before.rectangle[1])
    recolored = changed.color != before.color
    if offset == (0.0, 0.0) and not recolored:
        return []
    alongside = []
    for other in conversation(annotations, before):
        if other is before or other.kind is not Kind.COMMENT:
            continue
        follower = moved(other, offset, page_size) if offset != (0.0, 0.0) else other
        if recolored:
            follower = managed_copy(replace(managed_copy(follower), color=changed.color))
        alongside.append((other, follower))
    return alongside
