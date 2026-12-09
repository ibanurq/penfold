"""Names of things the user names: files, presets.

Finding a name not taken yet, and putting names in an order that is the same on every computer.
"""

import unicodedata
from collections.abc import Iterable


def free_name(name: str, taken: Iterable[str]) -> str:
    """A name not taken, like the given one: "extracted.pdf", or else "extracted (2).pdf", and so on.

    The number goes before the extension, if the name has one: "photo (2).png", "README (2)".
    """
    used = set(taken)
    dot = name.rfind(".")
    stem, extension = (name[:dot], name[dot:]) if dot > 0 else (name, "")
    candidate, number = name, 2
    while candidate in used:
        candidate = f"{stem} ({number}){extension}"
        number += 1
    return candidate


def plain(name: str) -> str:
    """A name without capitals or accents, to put names in order the same way on every computer."""
    letters = unicodedata.normalize("NFKD", name.casefold())
    return "".join(letter for letter in letters if not unicodedata.combining(letter))
