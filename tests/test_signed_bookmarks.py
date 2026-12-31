"""Bookmarks in signed PDFs: no signature allows them, and Preferences may ("Allow Changes That Invalidate…")."""

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

import gi
import pikepdf
import pytest

gi.require_version("Poppler", "0.18")
from gi.repository import Poppler  # noqa: E402

from penfold.document import saving  # noqa: E402
from penfold.document.bookmarks import Bookmark, is_same_outline  # noqa: E402
from penfold.document.commands.annotations import AddAnnotations  # noqa: E402
from penfold.document.commands.bookmarks import (  # noqa: E402
    AddBookmark,
    DeleteBookmarks,
    FormatBookmarks,
    MoveBookmarks,
    Placement,
    PointBookmark,
    RenameBookmark,
)
from penfold.document.document import OpenDocument  # noqa: E402
from penfold.document.encryption import AesCbc  # noqa: E402
from penfold.document.pdf_values import written_without  # noqa: E402
from penfold.errors import SaveError  # noqa: E402
from tests.sample_pdfs import (  # noqa: E402
    USER_PASSWORD,
    make_pdf,
    make_pdf_with_encrypted_attachment,
)
from tests.sample_signatures import sign_pdf  # noqa: E402
from tests.test_appending import KINDS  # noqa: E402
from tests.test_encryption import ENCRYPTIONS, MODES, aes, make_encrypted_pdf  # noqa: E402
from tests.test_signed_saving import Opener, a_note, opened, saved  # noqa: E402

__all__ = ["aes", "opened"]

LIMITS: list[dict[str, Any]] = [{}, {"certification": 1}, {"certification": 2}, {"certification": 3}, {"lock": 1}]


def with_bookmarks(path: Path) -> Path:
    """Give a PDF three bookmarks of its own: two, one of them folded with another under it."""
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        with pdf.open_outline() as outline:
            first = pikepdf.OutlineItem("First", 0)
            first.children.append(pikepdf.OutlineItem("Under the first", 0))
            first.is_closed = True
            outline.root += [first, pikepdf.OutlineItem("Second", 0)]
        pdf.save(path)
    return path


def titles(bookmarks: list[Bookmark]) -> list[Any]:
    """The titles of an outline, those under each after it."""
    return [
        part for each in bookmarks for part in ([each.title, titles(each.children)] if each.children else [each.title])
    ]


def poppler_titles(path: Path, password: str | None = None) -> list[Any]:
    """The same, as Poppler reads them."""

    def read(level: Poppler.IndexIter | None) -> list[Any]:
        found: list[Any] = []
        while level is not None:
            action = level.get_action()  # Kept while its title is read, as the document below: Poppler frees them.
            found.append(action.any.title)
            under = level.get_child()
            if under is not None:
                found.append(read(under))
            if not level.next():
                break
        return found

    document = Poppler.Document.new_from_file(path.as_uri(), password)
    return read(Poppler.IndexIter.new(document))


@pytest.fixture
def simple(tmp_path: Path) -> Path:
    """A PDF of two pages with bookmarks, signed once without limits."""
    return sign_pdf(with_bookmarks(make_pdf(tmp_path / "contract.pdf", page_count=2)))


def test_no_signature_allows_them_and_preferences_do(tmp_path: Path, opened: Opener) -> None:
    for limits in LIMITS:
        document = opened(sign_pdf(make_pdf(tmp_path / "contract.pdf"), **limits))
        annotating = document.permissions.annotate
        assert annotating == (limits in ({}, {"certification": 3}))
        told: list[object] = []
        document.add_listener(told.append)
        assert not document.can_edit_bookmarks
        for let in (True, False):
            document.let_invalidate_signatures(let)
            document.let_invalidate_signatures(let)
            assert document.can_edit_bookmarks == let
            assert document.permissions.annotate == (let or annotating)
            assert not any(getattr(document.permissions, other) for other in ("assemble", "modify", "fill_forms"))
        assert len(told) == 2


def test_signing_goes_on_as_those_who_signed_say(tmp_path: Path, opened: Opener) -> None:
    for limits in LIMITS:
        document = opened(sign_pdf(make_pdf(tmp_path / "contract.pdf"), **limits))
        can_be_signed = document.can_be_signed
        document.let_invalidate_signatures(True)
        assert document.can_be_signed == can_be_signed == (limits not in ({"certification": 1}, {"lock": 1}))


def test_a_pdf_without_signatures_does_not_change(tmp_path: Path, opened: Opener) -> None:
    document = opened(make_pdf(tmp_path / "plain.pdf"))
    before = document.permissions
    for let in (True, False):
        document.let_invalidate_signatures(let)
        assert (document.permissions, document.can_edit_bookmarks) == (before, True)


@pytest.mark.parametrize("limits", LIMITS, ids=str)
@pytest.mark.parametrize("kind", KINDS)
def test_they_are_written_behind_what_was_signed(
    kind: str, limits: dict[str, Any], tmp_path: Path, opened: Opener
) -> None:
    """With an annotation or alone, and changed again after being saved; the file signed is still in it."""
    path = sign_pdf(sign_pdf(KINDS[kind](tmp_path), "First", **limits), "Second")
    signed = path.read_bytes()
    document = opened(path)
    document.let_invalidate_signatures(True)
    document.execute(AddBookmark(document, "Señora", 0))
    first = saved(document, tmp_path / "1.pdf")
    assert titles(opened(first).bookmarks) == poppler_titles(first) == ["Señora"]
    document.execute(AddAnnotations(document, [a_note()]))
    second = saved(document, tmp_path / "2.pdf")
    document = opened(second)
    assert (titles(document.bookmarks), [item.text for item in document.annotations]) == (["Señora"], ["A note"])
    document.let_invalidate_signatures(True)
    document.execute(RenameBookmark(document, document.bookmarks[0], "Another"))
    third = saved(document, tmp_path / "3.pdf")
    document = opened(third)
    assert titles(document.bookmarks) == poppler_titles(third) == ["Another"]
    assert document.keeps_signed_file
    version = document.open_signed_file(document.signatures[-1])
    assert version.sources.spans[0].path.read_bytes() == signed
    version.close()


def test_those_it_had_are_changed_moved_and_deleted(simple: Path, tmp_path: Path, opened: Opener) -> None:
    document = opened(simple)
    document.let_invalidate_signatures(True)
    first, second = document.bookmarks
    document.execute(PointBookmark(document, second, 1))
    document.execute(FormatBookmarks(document, [document.bookmarks[1]], bold=True, color=(1.0, 0.0, 0.0)))
    document.execute(MoveBookmarks(document, [document.bookmarks[1]], document.bookmarks[0], Placement.BEFORE))
    target = saved(document, tmp_path / "changed.pdf")
    document = opened(target)
    assert titles(document.bookmarks) == ["Second", "First", ["Under the first"]]
    assert document.bookmarks[0] == dataclasses.replace(
        second, page=1, bold=True, color=(1.0, 0.0, 0.0), origin=(0,), top=None
    )
    document.let_invalidate_signatures(True)
    document.execute(DeleteBookmarks(document, document.bookmarks))
    target = saved(document, tmp_path / "without.pdf")
    assert opened(target).bookmarks == []
    with pikepdf.open(target) as pdf:
        assert "/Outlines" not in pdf.Root
    assert titles([first]) == ["First", ["Under the first"]]


def test_only_the_bookmarks_of_the_catalog_change(simple: Path, tmp_path: Path, opened: Opener) -> None:
    document = opened(simple)
    document.let_invalidate_signatures(True)
    document.execute(AddBookmark(document, "New", 1))
    target = saved(document, tmp_path / "changed.pdf")
    with pikepdf.open(simple) as before, pikepdf.open(target) as after:
        assert written_without(before.Root, {"/Outlines"}) == written_without(after.Root, {"/Outlines"})
        assert before.Root.Outlines.objgen != after.Root.Outlines.objgen
        assert [page.obj.unparse(resolved=True) for page in before.pages] == [
            page.obj.unparse(resolved=True) for page in after.pages
        ]


def test_folding_them_is_not_a_change(simple: Path, tmp_path: Path, opened: Opener) -> None:
    """The panel notes which are unfolded in the bookmarks themselves; writing it would invalidate the signature."""
    document = opened(simple)
    document.let_invalidate_signatures(True)
    document.bookmarks[0].is_open = not document.bookmarks[0].is_open
    assert not document.save_plan(tmp_path / "same.pdf").changes_bookmarks
    document.execute(AddAnnotations(document, [a_note()]))
    target = saved(document, tmp_path / "noted.pdf")
    with pikepdf.open(simple) as before, pikepdf.open(target) as after:
        assert before.Root.unparse(resolved=True) == after.Root.unparse(resolved=True)


def test_what_makes_two_outlines_the_same() -> None:
    def outline(**changes: Any) -> list[Bookmark]:
        return [
            Bookmark("First", 0, children=[dataclasses.replace(Bookmark("Under", 1), **changes)]),
            Bookmark("Last", 2),
        ]

    assert is_same_outline(outline(), outline())
    assert is_same_outline(outline(), outline(is_open=True))
    for changes in ({"title": "Other"}, {"page": 3}, {"bold": True}, {"origin": (0, 0)}, {"children": outline()}):
        assert not is_same_outline(outline(), outline(**changes))
    assert not is_same_outline(outline(), outline()[:1])


def test_undone_it_is_saved_as_it_was(simple: Path, tmp_path: Path, opened: Opener) -> None:
    document = opened(simple)
    document.let_invalidate_signatures(True)
    document.execute(AddBookmark(document, "New", 1))
    saved(document, tmp_path / "changed.pdf")
    document.undo()
    target = saved(document, tmp_path / "undone.pdf")
    assert target.read_bytes() == simple.read_bytes()


def test_what_was_done_is_saved_once_they_are_not_let_any_more(tmp_path: Path, opened: Opener) -> None:
    document = opened(sign_pdf(make_pdf(tmp_path / "contract.pdf"), certification=1))
    document.let_invalidate_signatures(True)
    document.execute(AddBookmark(document, "New", 0))
    document.execute(AddAnnotations(document, [a_note()]))
    document.let_invalidate_signatures(False)
    document = opened(saved(document, tmp_path / "changed.pdf"))
    assert (titles(document.bookmarks), len(document.annotations)) == (["New"], 1)


@pytest.mark.parametrize("limits", LIMITS, ids=str)
def test_they_are_never_saved_without_being_let(limits: dict[str, Any], tmp_path: Path, opened: Opener) -> None:
    """Whatever a tool lets do by mistake."""
    document = opened(sign_pdf(make_pdf(tmp_path / "contract.pdf"), **limits))
    document.execute(AddBookmark(document, "New", 0))
    with pytest.raises(SaveError):
        save_to(document, tmp_path / "changed.pdf")
    assert not (tmp_path / "changed.pdf").exists()


def save_to(document: OpenDocument, target: Path, aes: AesCbc | None = None) -> None:
    saving.save(document.save_plan(target), aes)


@pytest.mark.parametrize("entry", ["PageMode", "Outlined"])
def test_nothing_else_of_the_catalog_is_saved_with_them(
    entry: str, simple: Path, tmp_path: Path, opened: Opener, monkeypatch: pytest.MonkeyPatch
) -> None:
    write: Callable[..., None] = saving._write_outline

    def write_more(pdf: pikepdf.Pdf, *others: Any) -> None:
        write(pdf, *others)
        pdf.Root[f"/{entry}"] = pikepdf.Name.UseOutlines

    monkeypatch.setattr(saving, "_write_outline", write_more)
    document = opened(simple)
    document.let_invalidate_signatures(True)
    document.execute(AddBookmark(document, "New", 1))
    with pytest.raises(SaveError, match="catalog"):
        save_to(document, tmp_path / "changed.pdf")
    assert not (tmp_path / "changed.pdf").exists()


@pytest.fixture
def in_part(tmp_path: Path) -> Path:
    """A PDF that only encrypts the files attached to it: its texts and the rest of its streams are not (/Identity)."""
    return make_pdf_with_encrypted_attachment(tmp_path / "files.pdf", "notes.txt", b"Hello", USER_PASSWORD)


@pytest.mark.parametrize(("kind", "mode"), [(kind, mode) for kind in ENCRYPTIONS for mode in MODES])
@pytest.mark.filterwarnings("ignore:Encryption R=5 is deprecated")
def test_they_are_encrypted_as_the_rest(kind: str, mode: str, tmp_path: Path, opened: Opener, aes: AesCbc) -> None:
    path = make_encrypted_pdf(tmp_path / "contract.pdf", kind, mode)
    size = len(sign_pdf(path, password=USER_PASSWORD, aes=aes).read_bytes())
    document = opened(path, USER_PASSWORD)
    document.let_invalidate_signatures(True)
    document.execute(AddBookmark(document, "A secret", 0))
    target = saved(document, tmp_path / "changed.pdf", aes)
    assert b"A secret" not in target.read_bytes()[size:]
    assert titles(opened(target, USER_PASSWORD).bookmarks) == poppler_titles(target, USER_PASSWORD) == ["A secret"]


def test_they_are_not_encrypted_where_texts_are_not(in_part: Path, tmp_path: Path, opened: Opener, aes: AesCbc) -> None:
    sign_pdf(in_part, password=USER_PASSWORD, aes=aes)
    document = opened(in_part, USER_PASSWORD)
    document.let_invalidate_signatures(True)
    document.execute(AddBookmark(document, "Not a secret", 0))
    target = saved(document, tmp_path / "changed.pdf", aes)
    assert b"(Not a secret)" in target.read_bytes()
    assert titles(opened(target, USER_PASSWORD).bookmarks) == poppler_titles(target, USER_PASSWORD) == ["Not a secret"]
