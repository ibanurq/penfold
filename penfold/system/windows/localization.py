"""The language and the region of Windows: the translations, how dates are written and the names of languages."""

import ctypes
import gettext
import locale
import logging
import os
import re
import sys
from pathlib import Path

from gi.repository import GLib

from penfold import config

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"

logger = logging.getLogger(__name__)

# What GLib and gettext read to choose the language of the interface, in this order (the first one set wins).
LANGUAGE_VARIABLES = ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG")
# GetUserPreferredUILanguages: the languages by their names ("es-ES").
MUI_LANGUAGE_NAME = 0x8
# GetLocaleInfoEx: how the user's region writes a short date ("dd/MM/yyyy").
LOCALE_SSHORTDATE = 0x1F
# The library of translations that GTK uses for the interface files.
LIBINTL = "libintl-8.dll"
# The parts of a date as Windows writes them, and as GLib.DateTime.format does; text in quotes is written as it is.
DATE_PARTS = {
    "dddd": "%A",
    "ddd": "%a",
    "dd": "%d",
    "d": "%-d",
    "MMMM": "%B",
    "MMM": "%b",
    "MM": "%m",
    "M": "%-m",
    "yyyyy": "%Y",
    "yyyy": "%Y",
    "yy": "%y",
    "y": "%y",
    "gg": "",
    "g": "",
}
DATE_PART = re.compile(r"'[^']*'|d{1,4}|M{1,4}|y{1,5}|g{1,2}|%")
# The languages (ISO 639-3), with their codes and their English names, as iso-codes lists them.
LANGUAGE_LIST = Path("iso-codes") / "json" / "iso_639-3.json"


def set_up_translations(localedir: str) -> None:
    """Use the language of Windows for the texts of Python code and of the interface files."""
    languages = _interface_languages()
    if languages and not any(os.environ.get(variable) for variable in LANGUAGE_VARIABLES):
        # Python's gettext and the library of translations only look at these; Windows says it otherwise.
        os.environ["LANGUAGE"] = ":".join(languages)
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        logger.warning("The system locale is not available")
    _bind_interface_files(localedir)
    gettext.bindtextdomain(config.GETTEXT_DOMAIN, localedir)
    gettext.textdomain(config.GETTEXT_DOMAIN)


def date_format() -> str:
    """How the region writes a date, as GLib.DateTime.format's format ("%d/%m/%Y"); empty if it does not say."""
    buffer = ctypes.create_unicode_buffer(100)
    if not ctypes.windll.kernel32.GetLocaleInfoEx(None, LOCALE_SSHORTDATE, buffer, len(buffer)):
        return ""
    return windows_date_format(buffer.value)


def windows_date_format(pattern: str) -> str:
    """A date as Windows writes it ("dd/MM/yyyy"), as GLib.DateTime.format's format ("%d/%m/%Y")."""

    def part(found: re.Match[str]) -> str:
        text = found.group()
        if text.startswith("'"):
            return text[1:-1].replace("%", "%%") or "'"
        return "%%" if text == "%" else DATE_PARTS[text]

    return DATE_PART.sub(part, pattern)


def language_list() -> Path:
    """The file of iso-codes that lists the languages, among the shared data that comes with Penfold (GLib knows where).

    If it is not there, the path alone, which cannot be read either: as if iso-codes were missing.
    """
    places = (Path(folder) / LANGUAGE_LIST for folder in GLib.get_system_data_dirs())
    return next((place for place in places if place.is_file()), LANGUAGE_LIST)


def language_translations() -> Path:
    """The folder with iso-codes' translations of the names of languages, in the shared data its list is in.

    Where they come with Penfold, not where Python would look by itself (its own shared data), which may be elsewhere.
    If iso-codes is missing, a folder that does not have them either.
    """
    return language_list().parents[len(LANGUAGE_LIST.parts) - 1] / "locale"


def _interface_languages() -> list[str]:
    """The languages chosen in Windows for its interface, in order, as gettext names them ("es_ES")."""
    count = ctypes.c_ulong()
    size = ctypes.c_ulong()
    get_languages = ctypes.windll.kernel32.GetUserPreferredUILanguages
    if not get_languages(MUI_LANGUAGE_NAME, ctypes.byref(count), None, ctypes.byref(size)):
        return []
    buffer = ctypes.create_unicode_buffer(size.value)
    if not get_languages(MUI_LANGUAGE_NAME, ctypes.byref(count), buffer, ctypes.byref(size)):
        return []
    # One name after another, each ending with a null character, and the list with another.
    return [name.replace("-", "_") for name in ctypes.wstring_at(buffer, size.value).split("\0") if name]


def _bind_interface_files(localedir: str) -> None:
    """Tell the library of translations that GTK uses where Penfold's are, and to give them in UTF-8."""
    try:
        libintl = ctypes.CDLL(LIBINTL)
        # The folder as wide characters: the user's name, in its path, may have any letter.
        bind_folder = libintl.libintl_wbindtextdomain
        bind_codeset = libintl.libintl_bind_textdomain_codeset
        set_domain = libintl.libintl_textdomain
    except (OSError, AttributeError):
        logger.warning("Could not use %s: the interface files will be in English", LIBINTL, exc_info=True)
        return
    bind_folder.argtypes = (ctypes.c_char_p, ctypes.c_wchar_p)
    bind_folder.restype = ctypes.c_wchar_p
    bind_codeset.argtypes = (ctypes.c_char_p, ctypes.c_char_p)
    bind_codeset.restype = ctypes.c_char_p
    set_domain.argtypes = (ctypes.c_char_p,)
    set_domain.restype = ctypes.c_char_p
    domain = config.GETTEXT_DOMAIN.encode()
    bind_folder(domain, localedir)
    bind_codeset(domain, b"UTF-8")
    set_domain(domain)
