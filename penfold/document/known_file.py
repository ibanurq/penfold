"""What the file of a document has, as far as Penfold knows, so that saving never erases what another program did to it.

A document is read from a private copy of its file (sources.py), and may stay open for hours. If another program changes
the file meanwhile (somebody else signs it, say), writing over it would lose that. So a file is only replaced
(saving.py) if it has what it had when Penfold read it, or what Penfold itself left in it the last time it saved it.

It is told by its size and its hash, and not by its date, which a program that makes copies or keeps a folder in step
with others may change without touching what is in it.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from penfold.errors import FileChangedError
from penfold.system import files


@dataclass(frozen=True)
class Content:
    """What tells the content of a file from any other: its size and its hash."""

    size: int
    digest: bytes

    @classmethod
    def of(cls, path: Path) -> Self:
        """Read it from a file.

        Raises:
            FileInUseError: another program has the file open, and does not let it be read (Windows).
            OSError: it cannot be read.
        """
        with files.open_to_read(path) as file:
            digest = hashlib.file_digest(file, "sha256").digest()
            return cls(file.tell(), digest)


class KnownFile:
    """A file as it was read, by the private copy made of it, or as Penfold wrote it."""

    def __init__(self, copy: Path | None = None) -> None:
        """Know a file by the copy made of it as it was read; without one, once it is written (learn).

        The copy is not read until it is needed, so as not to make opening a large PDF any longer.
        """
        self._copy = copy
        self._content: Content | None = None

    def learn(self, written: Path) -> None:
        """Know it by what was just written, on its way to being put in its place."""
        self._content = Content.of(written)

    def check(self, path: Path) -> None:
        """Make sure that a file has what is known of it, just before replacing it (in any thread).

        If it is no longer there, it may be written again. Its size and its date are looked at again at the end: reading
        all of a large file takes a while, and another program may write in it meanwhile.

        Raises:
            FileChangedError: another program changed it.
            FileInUseError: another program has it open, and does not let it be read (Windows).
            OSError: it cannot be read.
        """
        if self._content is None:
            if self._copy is None:
                return
            self._content = Content.of(self._copy)
        try:
            seen = _seen(path)
            unchanged = seen[0] == self._content.size and Content.of(path) == self._content and _seen(path) == seen
        except FileNotFoundError:
            return
        if not unchanged:
            raise FileChangedError(str(path))


def _seen(path: Path) -> tuple[int, int]:
    """The size of a file and when it was last written, in nanoseconds: what is seen of it without reading it."""
    status = path.stat()
    return status.st_size, status.st_mtime_ns
