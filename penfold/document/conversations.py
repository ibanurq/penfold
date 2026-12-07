"""Conversations: an annotation and the replies that answer it (/IRT), with theirs, on its page (annotations.py).

A conversation goes as a whole: deleting a message takes away the replies that hang from it; moving a comment moves
the comments of its conversation as far, and giving it a colour gives them that colour, so that other viewers, which
show each message, show them together. On the pages, the icon of the first comment alone shows for its conversation.
A reply made in Penfold takes the colour of its conversation and goes a step down the staircase of its icons.

A lock (annotations.py, locked) holds the conversation too: a message is not deleted while it or any reply that hangs
from it is locked, and a comment is not moved or coloured while any comment of its conversation is, as they change with
it. Anyone may still answer a locked message, though: a reply does not change it.
"""

from dataclasses import replace

from penfold.document.annotations import Annotation, Kind, managed_copy, new_annotation
from penfold.document.geometry import Size
from penfold.document.reshaping import moved

# How far a new reply's icon goes from the last of its conversation, right and down, in points: one step of a
# staircase, so that viewers that show each message as an icon show every one.
REPLY_STEP = 5.0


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
    return with_replies(annotations, [_first(_by_key(annotations), message)])


def thread(annotations: list[Annotation], comment: Annotation) -> list[tuple[Annotation, int]]:
    """The messages of a comment's conversation as they are read, each with how deep it answers (0: the first).

    Each message is followed by its replies, oldest first, and theirs. A comment that answers what is not a comment
    stands alone, as its icon does on the page.
    """
    first = _first(_by_key(annotations), comment)
    if first.kind is not Kind.COMMENT:
        return [(comment, 0)]
    replies: dict[str, list[Annotation]] = {}
    for message in conversation(annotations, first):
        if message is not first:
            replies.setdefault(message.in_reply_to, []).append(message)
    read: list[tuple[Annotation, int]] = []
    seen: set[int] = set()
    waiting = [(first, 0)]
    while waiting:
        message, depth = waiting.pop()
        if id(message) in seen:
            continue
        seen.add(id(message))
        read.append((message, depth))
        answers = sorted(replies.get(message.key, []), key=_written)
        waiting.extend((answer, depth + 1) for answer in reversed(answers))
    return read


def new_reply(  # noqa: PLR0913 (what a reply is made of)
    annotations: list[Annotation], message: Annotation, text: str, author: str, page_size: Size, *, subject: str = ""
) -> Annotation:
    """A reply made now to a message: a comment answering it, with the colour of its conversation's first comment.

    The subject is the title other programs show over it (/Subj), the name of a comment.

    Its icon goes a step right and down from the last of the conversation, the one furthest down and right (two
    replies to the same message would otherwise fall on the same place); as far as it stays inside its page.
    """
    messages = [shown for shown, _depth in thread(annotations, message)]
    last = max(
        (shown for shown in messages if shown.kind is Kind.COMMENT),
        key=lambda shown: shown.rectangle[0] + shown.rectangle[1],
        default=message,
    )
    made = new_annotation(
        Kind.COMMENT, message.page, last.rectangle, messages[0].color, author, text=text, subject=subject
    )
    return replace(moved(made, (REPLY_STEP, REPLY_STEP), page_size), in_reply_to=message.key)


def may_change_text(message: Annotation, reader: str) -> bool:
    """Whether a reader may change the text of a message: the one rule of who edits, for the menu and the dialogue.

    Only its author (the same name, without the spaces round it), so that no one is made to say what they did not say;
    a message without an author is everyone's. It does not truly protect (the name of the preferences changes in a
    click): it keeps from changing someone else's words without meaning to.
    """
    author = message.author.strip()
    return not author or author == reader.strip()


def may_delete(annotations: list[Annotation], message: Annotation) -> bool:
    """Whether an annotation may be deleted: neither it nor any reply that would go with it is locked.

    Anyone may take a lock away, but it warns that someone thought it mattered.
    """
    return not any(item.locked for item in with_replies(annotations, [message]))


def may_change(annotations: list[Annotation], annotation: Annotation) -> bool:
    """Whether an annotation may be moved or changed but in its text (its colour, its format…): it is not locked.

    Nor, for a comment, any other comment of its conversation, which is moved and coloured with it.
    """
    if annotation.kind is not Kind.COMMENT:
        return not annotation.locked
    return not annotation.locked and not any(
        item.locked for item in conversation(annotations, annotation) if item.kind is Kind.COMMENT
    )


def _written(message: Annotation) -> tuple[bool, float]:
    """When a message was written, for putting the oldest first; those with no date go after, as they are."""
    return message.created is None, message.created.timestamp() if message.created is not None else 0.0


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


def folded_replies(annotations: list[Annotation]) -> list[Annotation]:
    """The comments that answer a conversation started by a comment: its icon alone shows on the page for all of it.

    A reply to an annotation of another type (a highlight answered in another program) shows as a comment of its own.
    """
    by_key = _by_key(annotations)
    return [
        annotation
        for annotation in annotations
        if annotation.kind is Kind.COMMENT
        and annotation.in_reply_to
        and (first := _first(by_key, annotation)) is not annotation
        and first.kind is Kind.COMMENT
    ]


def _by_key(annotations: list[Annotation]) -> dict[str, Annotation]:
    return {annotation.key: annotation for annotation in annotations}


def _first(by_key: dict[str, Annotation], message: Annotation) -> Annotation:
    """The first message of the conversation of one, following what each answers (never round a ring)."""
    first, seen = message, {message.key}
    while first.in_reply_to in by_key and first.in_reply_to not in seen:
        first = by_key[first.in_reply_to]
        seen.add(first.key)
    return first


def locked_conversations(annotations: list[Annotation]) -> set[str]:
    """The keys of the first comments of conversations with a lock in a reply (it keeps the whole in its place)."""
    by_key = _by_key(annotations)
    return {_first(by_key, reply).key for reply in folded_replies(annotations) if reply.has_lock}


def reply_counts(annotations: list[Annotation]) -> dict[str, int]:
    """How many replies each conversation of comments has, by the key of its first comment (none if it has none)."""
    by_key = _by_key(annotations)
    counts: dict[str, int] = {}
    for reply in folded_replies(annotations):
        first = _first(by_key, reply)
        counts[first.key] = counts.get(first.key, 0) + 1
    return counts
