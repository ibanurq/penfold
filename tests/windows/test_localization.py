"""The language and the region of Windows: the interface in its language, its dates and the names of languages."""

import os
import sys
from pathlib import Path

import pytest
from gi.repository import GLib

from penfold import config
from penfold.system.windows import localization

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"


@pytest.fixture
def no_language_chosen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing says which language to use but Windows; the bindings of the translations are left as they were."""
    for variable in localization.LANGUAGE_VARIABLES:
        monkeypatch.setenv(variable, "")
    monkeypatch.setattr(localization, "_bind_interface_files", lambda _folder: None)
    monkeypatch.setattr(localization.gettext, "bindtextdomain", lambda *_arguments: None)
    monkeypatch.setattr(localization.gettext, "textdomain", lambda *_arguments: None)


@pytest.mark.usefixtures("no_language_chosen")
def test_the_interface_takes_the_languages_of_windows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(localization, "_interface_languages", lambda: ["es_ES", "en_US"])
    localization.set_up_translations(str(tmp_path))
    assert os.environ["LANGUAGE"] == "es_ES:en_US"


@pytest.mark.usefixtures("no_language_chosen")
def test_a_language_chosen_by_hand_is_kept(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LANGUAGE", "fr")
    monkeypatch.setattr(localization, "_interface_languages", lambda: ["es_ES"])
    localization.set_up_translations(str(tmp_path))
    assert os.environ["LANGUAGE"] == "fr"


def test_windows_says_the_languages_of_its_interface_as_gettext_names_them() -> None:
    languages = localization._interface_languages()
    assert languages
    assert all("-" not in language for language in languages)


def test_the_interface_files_are_translated_in_utf8(build_directory: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The library of translations would give them in the code page of Windows, where "…" is another character."""
    monkeypatch.setenv("LANGUAGE", "es")
    localization._bind_interface_files(str(build_directory / "po"))
    assert GLib.dgettext(config.GETTEXT_DOMAIN, "_Open…") == "_Abrir…"


@pytest.mark.parametrize(
    ("pattern", "written"),
    [
        ("dd/MM/yyyy", "%d/%m/%Y"),
        ("d/M/yyyy", "%-d/%-m/%Y"),
        ("M/d/yy", "%-m/%-d/%y"),
        ("yyyy-MM-dd", "%Y-%m-%d"),
        ("dddd, d 'de' MMMM 'de' yyyy", "%A, %-d de %B de %Y"),
        ("ddd d MMM yyyy", "%a %-d %b %Y"),
        ("yyyy'年'M'月'd'日'", "%Y年%-m月%-d日"),
        ("dd/MM/yyyy gg", "%d/%m/%Y "),
        ("dd''MM", "%d'%m"),
        ("d '100%'", "%-d 100%%"),
    ],
)
def test_dates_are_written_as_the_region_writes_them(pattern: str, written: str) -> None:
    assert localization.windows_date_format(pattern) == written


def test_the_region_says_how_it_writes_dates() -> None:
    assert "%" in localization.date_format()


def test_the_list_of_languages_comes_with_the_shared_data() -> None:
    assert localization.language_list().is_file()


def test_the_translations_of_the_names_of_languages_come_with_their_list() -> None:
    translations = localization.language_translations()
    assert localization.language_list().is_relative_to(translations.parent)
    assert (translations / "es" / "LC_MESSAGES" / "iso_639-3.mo").is_file()
