"""The languages Penfold reads and their files: the list of what can be downloaded, and those Penfold has."""

import os
import re
import time
from pathlib import Path

import pytest

from penfold.recognition.models import BUILT_IN, LEFTOVER_AGE, Accuracy, Models, languages, model_file

FINGERPRINT = re.compile(r"[0-9a-f]{40}")


def test_the_list_has_the_languages_of_tesseract_and_nothing_else() -> None:
    listed = languages()
    assert len(listed) == 123
    assert set(BUILT_IN) <= set(listed)
    assert {"cat", "eus", "glg", "chi_sim", "srp_latn", "spa_old"} <= set(listed)
    assert not {"osd", "equ", "frk"} & set(listed)  # not languages to choose


@pytest.mark.parametrize("accuracy", list(Accuracy))
def test_each_language_has_a_file_at_a_fixed_commit_of_tesseracts_repositories(accuracy: Accuracy) -> None:
    repository = {Accuracy.NORMAL: "tessdata_fast", Accuracy.HIGH: "tessdata_best"}[accuracy]
    for language in languages():
        file = model_file(language, accuracy)
        assert re.fullmatch(
            rf"https://raw\.githubusercontent\.com/tesseract-ocr/{repository}/[0-9a-f]{{40}}/{language}\.traineddata",
            file.url,
        )
        assert file.size > 0
        assert FINGERPRINT.fullmatch(file.fingerprint)


def test_the_sizes_are_those_measured() -> None:
    assert model_file("cat", Accuracy.NORMAL).size == 1_146_012
    assert model_file("spa", Accuracy.HIGH).size == 13_570_187


def place(models_folder: Path, language: str, accuracy: Accuracy, content: bytes = b"model") -> Path:
    path = models_folder / accuracy.value / f"{language}.traineddata"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_penfold_has_english_and_spanish_and_reads_those_downloaded(models_folder: Path) -> None:
    models = Models()
    assert models.readable() == ["eng", "spa"]
    place(models_folder, "cat", Accuracy.NORMAL)
    place(models_folder, "eus", Accuracy.HIGH)  # high accuracy alone is not enough to choose it
    assert models.readable() == ["cat", "eng", "spa"]
    assert models.has("eus", Accuracy.HIGH)
    assert not models.has("spa", Accuracy.HIGH)


def test_tesseract_reads_those_included_from_its_folder_and_the_others_from_penfolds(models_folder: Path) -> None:
    models = Models()
    assert models.data_folder("spa", Accuracy.NORMAL) is None
    assert models.data_folder("spa", Accuracy.HIGH) == models_folder / "best"
    assert models.data_folder("cat", Accuracy.NORMAL) == models_folder / "fast"


def test_what_a_language_takes_is_both_files(models_folder: Path) -> None:
    models = Models()
    assert models.downloaded("cat") == 0
    place(models_folder, "cat", Accuracy.NORMAL, b"12345")
    place(models_folder, "cat", Accuracy.HIGH, b"1234567890")
    assert models.downloaded("cat") == 15


def test_removing_a_language_deletes_both_files_or_one(models_folder: Path) -> None:
    models = Models()
    fast, best = place(models_folder, "cat", Accuracy.NORMAL), place(models_folder, "cat", Accuracy.HIGH)
    spanish_best = place(models_folder, "spa", Accuracy.HIGH)

    models.remove("spa", Accuracy.HIGH)
    assert not spanish_best.exists()
    assert models.readable() == ["cat", "eng", "spa"]  # Spanish stays: Penfold has it

    models.remove("cat")
    assert not fast.exists()
    assert not best.exists()
    models.remove("cat")  # nothing left: nothing happens


def test_only_what_is_left_of_downloads_stopped_long_ago_is_cleared(models_folder: Path) -> None:
    models = Models()
    kept = place(models_folder, "cat", Accuracy.NORMAL)
    old, recent = models_folder / "fast" / ".download-old", models_folder / "fast" / ".download-recent"
    old.write_bytes(b"part")
    recent.write_bytes(b"part")  # maybe another window's, still downloading
    long_ago = time.time() - LEFTOVER_AGE - 60
    os.utime(old, (long_ago, long_ago))

    models.clear_leftovers()

    assert kept.exists()
    assert recent.exists()
    assert not old.exists()


def test_clearing_leftovers_without_any_folder_does_nothing(tmp_path: Path) -> None:
    Models(tmp_path / "nowhere").clear_leftovers()
