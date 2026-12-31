"""Saving over the file of a document only if no other program changed it since it was read or last saved."""

import os
import shutil
from collections.abc import Callable
from io import BufferedReader, BytesIO
from pathlib import Path

import pytest

from penfold.document.annotations import Kind, new_annotation
from penfold.document.commands.annotations import AddAnnotations
from penfold.document.commands.pages import RotatePages
from penfold.document.document import OpenDocument
from penfold.document.known_file import KnownFile
from penfold.document.saving import save
from penfold.errors import FileChangedError, SaveError
from penfold.system import files
from tests.sample_pdfs import declare_pdf_a, make_linearized_pdf, make_pdf
from tests.sample_signatures import sign_pdf


def signed(path: Path) -> Path:
    return sign_pdf(make_pdf(path))


def pdf_a(path: Path) -> Path:
    return declare_pdf_a(make_pdf(path))


def linearized_wrong(path: Path) -> Path:
    """One that Penfold writes again to read it: what counts is the file as it was."""
    return make_linearized_pdf(path, broken=True)


KINDS: dict[str, Callable[[Path], Path]] = {
    "plain": make_pdf,
    "signed": signed,
    "PDF/A": pdf_a,
    "linearized wrong": linearized_wrong,
}


@pytest.fixture(params=KINDS)
def path(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    return KINDS[request.param](tmp_path / "contract.pdf")


def annotate(document: OpenDocument) -> None:
    note = new_annotation(Kind.COMMENT, 0, (50, 60, 70, 80), (1.0, 0.9, 0.2), "Alex", text="A note")
    document.execute(AddAnnotations(document, [note]))


def save_over(document: OpenDocument) -> None:
    plan = document.save_plan()
    save(plan)
    document.mark_saved(plan)


def is_left_alone(document: OpenDocument) -> bool:
    """Whether saving over the file does not touch it, nor leaves anything beside it."""
    before = document.path.read_bytes()
    beside = sorted(document.path.parent.iterdir())
    with pytest.raises(FileChangedError):
        save(document.save_plan())
    return document.path.read_bytes() == before and sorted(document.path.parent.iterdir()) == beside


@pytest.mark.parametrize("changes", [True, False], ids=["with changes", "without changes"])
def test_a_file_another_program_changed_is_not_saved_over(path: Path, changes: bool) -> None:
    """Not even without changes of one's own: somebody signed it meanwhile, say."""
    document = OpenDocument.open(path)
    if changes:
        annotate(document)
    sign_pdf(path, "Second")
    assert is_left_alone(document)
    assert is_left_alone(document)  # Tried again, the same.
    document.close()


def test_once_saved_the_file_is_the_one_penfold_left(path: Path) -> None:
    document = OpenDocument.open(path)
    for _time in range(3):
        annotate(document)
        save_over(document)
    sign_pdf(path, "Second")
    annotate(document)
    assert is_left_alone(document)
    document.close()


def test_a_file_changed_keeping_its_size_is_told_from_the_one_read(path: Path) -> None:
    document = OpenDocument.open(path)
    data = path.read_bytes()
    path.write_bytes(data[:-1] + b" ")
    assert is_left_alone(document)
    document.close()


def test_only_its_date_or_being_written_again_the_same_is_not_a_change(path: Path, tmp_path: Path) -> None:
    """As programs that make copies or keep folders in step do."""
    document = OpenDocument.open(path)
    os.utime(path, (1_000_000_000, 1_000_000_000))
    save_over(document)
    shutil.copyfile(path, tmp_path / "again.pdf")
    (tmp_path / "again.pdf").replace(path)
    annotate(document)
    save_over(document)
    document.close()


def test_a_file_no_longer_there_is_written_again(path: Path) -> None:
    document = OpenDocument.open(path)
    annotate(document)
    path.unlink()
    save_over(document)
    assert path.exists()
    document.close()


def test_a_file_chosen_by_the_user_is_replaced_whatever_it_has(path: Path) -> None:
    """The system's dialogue already asked; the document then belongs to it, as Penfold left it."""
    document = OpenDocument.open(path)
    annotate(document)
    path.write_bytes(b"another program wrote this")
    plan = document.save_plan(path)
    save(plan)
    document.mark_saved(plan)
    annotate(document)
    save_over(document)
    sign_pdf(path, "Second")
    assert is_left_alone(document)
    document.close()


def test_after_reading_a_new_version_of_its_pages_the_file_is_still_the_one_read(tmp_path: Path) -> None:
    """Reducing its size or recognizing its text changes what Penfold reads, not the file."""
    from penfold.document.sources import new_version

    path = make_pdf(tmp_path / "contract.pdf")
    document = OpenDocument.open(path)
    document.sources.replace(0, new_version(lambda written: shutil.copyfile(path, written), ""))
    document.execute(RotatePages(document, [0], 90))
    save_over(document)
    document.close()


def test_a_change_while_the_file_is_being_looked_at_is_seen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reading a large file takes a while."""
    path = tmp_path / "contract.pdf"
    path.write_bytes(b"as it was")
    known = KnownFile()
    known.learn(path)

    def slowly(read: Path) -> BufferedReader:
        content = read.read_bytes()
        path.write_bytes(content + b", and more")  # Once it was read.
        return BufferedReader(BytesIO(content))

    monkeypatch.setattr(files, "open_to_read", slowly)
    with pytest.raises(FileChangedError):
        known.check(path)


def test_a_file_that_cannot_be_read_is_not_replaced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = make_pdf(tmp_path / "contract.pdf")
    document = OpenDocument.open(path)
    before = path.read_bytes()

    def failing(_path: Path) -> object:
        raise OSError

    monkeypatch.setattr(files, "open_to_read", failing)
    with pytest.raises(SaveError):
        save(document.save_plan())
    assert path.read_bytes() == before
    document.close()
