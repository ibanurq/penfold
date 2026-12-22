"""Languages: their names in the language of the interface, and their codes.

A PDF says its language with a tag ("es-ES") that starts with a two-letter code (ISO 639-1) or a three-letter one
(ISO 639-3); Tesseract names the languages it reads with three letters ("spa", "eng"), and their variants with more
("chi_sim"). The names are Penfold's own for the languages it recognizes, and those of iso-codes for the others.
"""

import functools
import gettext
import json
from pathlib import Path
from typing import NamedTuple

from penfold import config
from penfold.system.localization import language_list, language_translations
from penfold.ui.language_names import recognized_language_names

LANGUAGE_DOMAIN = "iso_639-3"
# The language of the interface without a translation: its own texts.
ENGLISH = "en"


class _Languages(NamedTuple):
    """What iso-codes says of the languages: their English names by their codes, and their three-letter codes."""

    names: dict[str, str]
    three_letters: dict[str, str]


def language_name(tag: str) -> str:
    """The name of the language of a language tag ("es-ES": "Spanish"), in the interface's language; else the tag."""
    own = recognized_language_names().get(three_letter_code(tag) or "")
    if own is not None:
        return own
    name = _languages().names.get(_code(tag))
    if name is None:
        return tag
    return gettext.dgettext(LANGUAGE_DOMAIN, name)


def recognized_language_name(code: str) -> str:
    """The name of a language Penfold recognizes, by its Tesseract code ("chi_sim": "Chinese (Simplified)")."""
    return recognized_language_names().get(code) or language_name(code)


def three_letter_code(tag: str) -> str | None:
    """The three-letter code of the language of a language tag ("es-ES": "spa"); None if it is not a language known."""
    return _languages().three_letters.get(_code(tag))


def interface_language() -> str:
    """The code of the language the interface is shown in ("es"): that of the translation in use, if any; else "en"."""
    found = gettext.find(config.GETTEXT_DOMAIN, gettext.bindtextdomain(config.GETTEXT_DOMAIN))
    if found is None:
        return ENGLISH
    # The catalogue is in <folder>/<language>/LC_MESSAGES/penfold.mo; the language may come with a region ("es_ES").
    return _code(Path(found).parent.parent.name)


def _code(tag: str) -> str:
    """The language code a tag starts with, in lower case: "es" for "es-ES" or "es_ES"."""
    return tag.replace("_", "-").split("-")[0].lower()


@functools.cache
def _languages() -> _Languages:
    """What iso-codes says of the languages; nothing if it is missing.

    Its translations of their names are looked for where the system has them, only of use once its names are read.
    """
    gettext.bindtextdomain(LANGUAGE_DOMAIN, str(language_translations()))
    try:
        listed = json.loads(language_list().read_text(encoding="utf-8"))["639-3"]
    except (OSError, ValueError, KeyError):
        return _Languages({}, {})
    names: dict[str, str] = {}
    three_letters: dict[str, str] = {}
    for language in listed:
        for key in ("alpha_3", "alpha_2"):
            if key in language:
                names[language[key]] = language["name"]
                three_letters[language[key]] = language["alpha_3"]
    return _Languages(names, three_letters)
