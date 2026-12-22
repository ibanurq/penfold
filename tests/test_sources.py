"""Source PDFs: private copies, and every page of every source numbered by its source index."""

import tempfile
from pathlib import Path
from typing import Any

import pikepdf
import pytest

from penfold.document.sources import (
    SourceFile,
    Sources,
    SourceSpan,
    count_pages,
    has_broken_linearization,
    locate,
    needs_password,
    opens_with,
    read_error,
)
from penfold.errors import (
    AssemblyNotAllowedError,
    DamagedPdfError,
    DocumentOpenError,
    EmptyFileError,
    MissingFileError,
    NotPdfError,
    PasswordRequiredError,
    ReadNotAllowedError,
)
from tests.sample_pdfs import (
    OWNER_PASSWORD,
    USER_PASSWORD,
    make_linearized_pdf,
    make_pdf,
    make_pdf_with_password,
    make_pdf_with_permissions,
)

SPANS = (SourceSpan(Path("a.pdf"), 0, 3), SourceSpan(Path("b.pdf"), 3, 2), SourceSpan(Path("c.pdf"), 5, 1))


@pytest.mark.parametrize(
    ("source_index", "expected"), [(0, (0, 0)), (2, (0, 2)), (3, (1, 0)), (4, (1, 1)), (5, (2, 0))]
)
def test_a_source_index_tells_the_pdf_and_its_page(source_index: int, expected: tuple[int, int]) -> None:
    assert locate(SPANS, source_index) == expected


@pytest.mark.parametrize("source_index", [-1, 6])
def test_a_page_of_no_source_is_refused(source_index: int) -> None:
    with pytest.raises(IndexError):
        locate(SPANS, source_index)


def test_added_pdfs_are_copied_and_numbered_after_the_others(tmp_path: Path) -> None:
    opened = make_pdf(tmp_path / "opened.pdf", page_count=3)
    sources = Sources(SourceFile(opened))
    first = sources.add(SourceFile(make_pdf(tmp_path / "first.pdf", page_count=2)))
    second = sources.add(SourceFile(make_pdf(tmp_path / "second.pdf", page_count=4)))
    assert [(span.start, span.page_count) for span in sources.spans] == [(0, 3), (3, 2), (5, 4)]
    assert sources.spans[1:] == (first, second)
    assert first.path.parent != tmp_path  # a private copy
    assert len(sources.pdf(2).pages) == 4
    sources.close()
    assert not first.path.exists()
    assert not sources.spans[0].path.exists()


def test_a_pdf_with_broken_linearization_is_copied_without_it(tmp_path: Path) -> None:
    opened = make_linearized_pdf(tmp_path / "broken.pdf", page_count=4, broken=True)
    before = opened.read_bytes()
    with pikepdf.open(opened) as pdf:
        assert has_broken_linearization(pdf)
    source = SourceFile(opened)
    assert not source.pdf.is_linearized
    assert len(source.pdf.pages) == 4
    assert opened.read_bytes() == before  # the file itself is never changed
    source.close()


def test_a_pdf_with_sound_linearization_is_copied_as_it_is(tmp_path: Path) -> None:
    opened = make_linearized_pdf(tmp_path / "sound.pdf")
    source = SourceFile(opened)
    assert not has_broken_linearization(source.pdf)
    assert source.path.read_bytes() == opened.read_bytes()
    source.close()


def test_a_pdf_written_again_keeps_its_password(tmp_path: Path) -> None:
    opened = make_linearized_pdf(tmp_path / "protected.pdf", broken=True, password=USER_PASSWORD)
    source = SourceFile(opened, USER_PASSWORD)
    assert not source.pdf.is_linearized
    assert needs_password(source.path)
    assert opens_with(source.path, USER_PASSWORD)
    source.close()


def test_pages_are_counted_before_merging(tmp_path: Path) -> None:
    assert count_pages(make_pdf(tmp_path / "four.pdf", page_count=4), respect_permissions=True) == 4
    with pytest.raises(MissingFileError):
        count_pages(tmp_path / "missing.pdf", respect_permissions=True)


@pytest.mark.parametrize(
    ("content", "kind"),
    [
        (b"", EmptyFileError),
        (b"Notes, saved with the name of a PDF", NotPdfError),
        (b"<html><body>Not found</body></html>", NotPdfError),
        (b"%PDF-1.7\nnothing else", DamagedPdfError),
        (b"Something before\n%PDF-1.7\nnothing else", DamagedPdfError),
    ],
)
def test_a_file_that_cannot_be_opened_says_why_by_how_it_starts(
    tmp_path: Path, content: bytes, kind: type[DocumentOpenError]
) -> None:
    """The library fails in the same way on all: a PDF has its header in its first kilobyte, not always first."""
    path = tmp_path / "file.pdf"
    path.write_bytes(content)
    with pytest.raises(kind):
        SourceFile(path)
    with pytest.raises(kind):
        count_pages(path, respect_permissions=True)


def test_a_file_that_is_not_there_or_cannot_be_read_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(MissingFileError):
        SourceFile(tmp_path / "missing.pdf")

    def not_allowed(*_arguments: object) -> None:
        raise PermissionError

    monkeypatch.setattr("penfold.document.sources.shutil.copyfile", not_allowed)
    with pytest.raises(ReadNotAllowedError):
        SourceFile(make_pdf(tmp_path / "plain.pdf"))


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (FileNotFoundError(), MissingFileError),
        (PermissionError(), ReadNotAllowedError),
        (IsADirectoryError(), DocumentOpenError),
        (OSError(5, "Input/output error"), DocumentOpenError),
    ],
)
def test_a_file_that_cannot_be_read_says_why_only_if_the_user_can_see_to_it(
    error: OSError, kind: type[DocumentOpenError]
) -> None:
    assert type(read_error(Path("file.pdf"), error)) is kind


def test_pdfs_that_deny_assembling_are_counted_only_with_permissions_ignored(tmp_path: Path) -> None:
    locked = make_pdf(tmp_path / "locked.pdf", page_count=3, passwords=("owner", ""))
    with pytest.raises(AssemblyNotAllowedError):
        count_pages(locked, respect_permissions=True)
    assert count_pages(locked, respect_permissions=False) == 3
    allowed = make_pdf_with_permissions(tmp_path / "allowed.pdf", "modify_assembly")
    assert count_pages(allowed, respect_permissions=True) == 3


def test_pdfs_that_need_a_password_are_counted_with_it(tmp_path: Path) -> None:
    protected = make_pdf_with_password(tmp_path / "protected.pdf", "modify_assembly")
    assert needs_password(protected)
    assert not needs_password(make_pdf(tmp_path / "plain.pdf"))
    assert (opens_with(protected, "wrong"), opens_with(protected, USER_PASSWORD)) == (False, True)
    with pytest.raises(PasswordRequiredError):
        count_pages(protected, respect_permissions=True)
    assert count_pages(protected, respect_permissions=True, password=USER_PASSWORD) == 3


def test_the_owner_password_lets_any_pdf_be_merged(tmp_path: Path) -> None:
    locked = make_pdf_with_password(tmp_path / "locked.pdf")  # allows nothing
    with pytest.raises(AssemblyNotAllowedError):
        count_pages(locked, respect_permissions=True, password=USER_PASSWORD)
    assert count_pages(locked, respect_permissions=True, password=OWNER_PASSWORD) == 3


def record_private_copies(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """The folders of the private copies made from now on (SourceFile), to see that they are removed."""
    folders: list[Path] = []
    make_folder = tempfile.mkdtemp

    def recorded(*arguments: Any, **keywords: Any) -> str:
        folder: str = make_folder(*arguments, **keywords)
        folders.append(Path(folder))
        return folder

    monkeypatch.setattr("penfold.document.sources.tempfile.mkdtemp", recorded)
    return folders


def failing_with(error: Exception) -> object:
    """A function that raises an error, to stand for a step that goes wrong for a reason not foreseen."""

    def fail(*_arguments: object, **_keywords: object) -> None:
        raise error

    return fail


def test_anything_unexpected_while_reading_a_copy_is_a_pdf_that_cannot_be_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copies = record_private_copies(monkeypatch)
    error = RuntimeError("unexpected")
    monkeypatch.setattr("penfold.document.sources.signed_fields", failing_with(error))
    with pytest.raises(DamagedPdfError) as raised:
        SourceFile(make_pdf(tmp_path / "plain.pdf"))
    assert raised.value.__cause__ is error
    assert copies
    assert not any(folder.exists() for folder in copies)


def test_a_broken_linearization_that_cannot_be_written_again_is_a_pdf_that_cannot_be_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Writing it again fails: pikepdf raises a RuntimeError for a page tree that counts more pages than it has."""
    web = make_linearized_pdf(tmp_path / "web.pdf", broken=True)
    copies = record_private_copies(monkeypatch)
    error = RuntimeError("/Count is wrong after flattening pages tree")
    monkeypatch.setattr(pikepdf.Pdf, "save", failing_with(error))
    with pytest.raises(DamagedPdfError) as raised:
        SourceFile(web)
    assert raised.value.__cause__ is error
    assert copies
    assert not any(folder.exists() for folder in copies)


def test_anything_unexpected_while_counting_pages_is_a_pdf_that_cannot_be_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    error = RuntimeError("unexpected")
    monkeypatch.setattr("penfold.document.sources.check_assembly", failing_with(error))
    with pytest.raises(DamagedPdfError) as raised:
        count_pages(make_pdf(tmp_path / "plain.pdf"), respect_permissions=True)
    assert raised.value.__cause__ is error
