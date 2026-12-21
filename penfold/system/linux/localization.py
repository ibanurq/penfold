"""The language and the region of the system: the translations, how dates are written and the names of languages."""

import gettext
import locale
import logging
import sys
from pathlib import Path

from penfold import config

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"

logger = logging.getLogger(__name__)

# The languages (ISO 639-3), with their codes and their English names, as iso-codes lists them.
LANGUAGE_LIST = Path("/usr/share/iso-codes/json/iso_639-3.json")


def set_up_translations(localedir: str) -> None:
    """Use the system language for the texts of Python code and of the interface files."""
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        logger.warning("The system locale is not available; the interface will be in English")
    # The C library (GtkBuilder) and Python's gettext keep separate catalogs.
    locale.bindtextdomain(config.GETTEXT_DOMAIN, localedir)
    locale.textdomain(config.GETTEXT_DOMAIN)
    gettext.bindtextdomain(config.GETTEXT_DOMAIN, localedir)
    gettext.textdomain(config.GETTEXT_DOMAIN)


def date_format() -> str:
    """How the region writes a date, as strftime's format ("%d/%m/%y"); empty if it does not say."""
    return locale.nl_langinfo(locale.D_FMT)


def language_list() -> Path:
    """The file of iso-codes that lists the languages, with their codes and their English names."""
    return LANGUAGE_LIST
