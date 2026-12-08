"""Protection: the passwords and permissions read from a PDF, changed as an edit, unlocked, and written on saving."""

import dataclasses
from pathlib import Path

import pikepdf
import pytest

from penfold.document.commands.protection import ChangeProtectionAndView
from penfold.document.document import OpenDocument
from penfold.document.history import Change
from penfold.document.initial_view import InitialView, Panel
from penfold.document.protection import Allowed, Protection
from penfold.document.saving import save
from tests.sample_pdfs import (
    OWNER_PASSWORD,
    USER_PASSWORD,
    make_pdf,
    make_pdf_with_password,
    make_pdf_with_permissions,
)

OPENING = "abre"
PERMISSIONS = "oficina"
READ_ONLY = Allowed(modify=False, copy=False, annotate=False, fill_forms=False, assemble=False)
PRINT_ONLY = dataclasses.replace(READ_ONLY, print_high_quality=False)


def save_over(document: OpenDocument) -> None:
    plan = document.save_plan()
    save(plan)
    document.mark_saved(plan)


def can_change_protection(document: OpenDocument) -> bool:
    """Asked again after a change (mypy would otherwise take it as the value asserted before)."""
    return document.can_change_protection


def allows_annotating(document: OpenDocument) -> bool:
    return document.permissions.annotate


def protect(document: OpenDocument, protection: Protection) -> None:
    document.execute(ChangeProtectionAndView(document, protection=protection))


def assert_protected(path: Path, opening: str, permissions: str, allowed: Allowed) -> None:
    """The PDF opens with each password, and only with them, and allows what was chosen without the second."""
    if opening:
        with pytest.raises(pikepdf.PasswordError):
            pikepdf.open(path)
    with pikepdf.open(path, password=opening) as pdf:
        assert pdf.is_encrypted
        assert pdf.encryption.R == 6  # AES-256
        assert not pdf.owner_password_matched
        assert Allowed.of(pdf).effective == allowed.effective
    with pikepdf.open(path, password=permissions) as pdf:
        assert pdf.owner_password_matched


@pytest.mark.parametrize(
    ("password", "opening", "permissions"),
    [(USER_PASSWORD, USER_PASSWORD, None), (OWNER_PASSWORD, None, OWNER_PASSWORD)],
)
def test_the_passwords_read_are_those_typed(
    tmp_path: Path, password: str, opening: str | None, permissions: str | None
) -> None:
    path = make_pdf_with_password(tmp_path / "secret.pdf", "print_lowres", "modify_form")
    document = OpenDocument.open(path, password)
    assert document.protection == Protection(opening, permissions, Allowed.of(document.sources.pdf(0)))
    assert document.protection.has_opening_password
    assert document.protection.has_permissions_password
    assert document.can_change_protection == (permissions is not None)
    assert password not in repr(document.protection)  # never shown in a log
    document.close()


def test_a_pdf_without_protection_has_none_to_unlock(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf"))
    assert document.protection == Protection()
    assert not document.protection.has_opening_password
    assert not document.protection.has_permissions_password
    assert document.can_change_protection
    document.close()


def test_what_a_pdf_allows_is_read_as_its_switches() -> None:
    allowed = Allowed(print=False, print_high_quality=True, annotate=True, fill_forms=False)
    assert allowed.effective == Allowed(print=False, print_high_quality=False, annotate=True, fill_forms=True)
    assert allowed.denied == ["print", "print_high_quality"]
    assert allowed.permissions().accessibility  # it cannot be denied (PDF 2.0)
    assert not allowed.permissions().print_highres


def test_protecting_a_pdf_is_an_edit_written_when_saved(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "plain.pdf")
    document = OpenDocument.open(path)
    changes: list[Change] = []
    document.add_listener(changes.append)
    protect(document, Protection(OPENING, PERMISSIONS, READ_ONLY))
    assert changes == [Change.PROTECTION]
    assert document.is_modified
    save_over(document)
    assert_protected(path, OPENING, PERMISSIONS, READ_ONLY)
    # Saving again keeps it: the document still reads the PDF as it was opened.
    save_over(document)
    assert_protected(path, OPENING, PERMISSIONS, READ_ONLY)
    document.undo()
    assert document.protection == Protection()
    save_over(document)
    with pikepdf.open(path) as pdf:
        assert not pdf.is_encrypted
    document.close()


def test_the_protection_and_the_initial_view_are_one_edit(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf"))
    view = InitialView(panel=Panel.THUMBNAILS)
    document.execute(ChangeProtectionAndView(document, protection=Protection(OPENING, ""), view=view))
    document.undo()
    assert (document.protection, document.initial_view) == (Protection(), InitialView())
    document.close()


def test_without_a_permissions_password_the_opening_one_is_both(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "plain.pdf")
    document = OpenDocument.open(path)
    protect(document, Protection(OPENING, "", READ_ONLY))
    save_over(document)
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(path)  # an empty permissions password would have opened it
    with pikepdf.open(path, password=OPENING) as pdf:
        assert pdf.owner_password_matched
        assert Allowed.of(pdf) == Allowed()  # nothing is denied without a permissions password
    document.close()


def test_permissions_alone_open_without_a_password(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "plain.pdf")
    document = OpenDocument.open(path)
    protect(document, Protection("", PERMISSIONS, READ_ONLY))
    save_over(document)
    assert_protected(path, "", PERMISSIONS, READ_ONLY)
    document.close()


def test_the_same_password_for_both_gives_every_permission(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "plain.pdf")
    document = OpenDocument.open(path)
    protect(document, Protection(OPENING, OPENING, READ_ONLY))
    save_over(document)
    with pikepdf.open(path, password=OPENING) as pdf:
        assert pdf.owner_password_matched
    document.close()


def test_the_owner_can_take_the_protection_away(tmp_path: Path) -> None:
    path = make_pdf_with_password(tmp_path / "secret.pdf", "print_lowres")
    document = OpenDocument.open(path, OWNER_PASSWORD)
    protect(document, Protection())
    save_over(document)
    with pikepdf.open(path) as pdf:
        assert not pdf.is_encrypted
    document.close()


def test_an_unknown_opening_password_is_kept_unless_the_protection_changes(tmp_path: Path) -> None:
    path = make_pdf_with_password(tmp_path / "secret.pdf", "print_lowres")
    document = OpenDocument.open(path, OWNER_PASSWORD)
    document.execute(ChangeProtectionAndView(document, view=InitialView(panel=Panel.BOOKMARKS)))
    save_over(document)
    with pikepdf.open(path, password=USER_PASSWORD) as pdf:
        assert not pdf.owner_password_matched
    with pytest.raises(ValueError, match="both passwords"):
        dataclasses.replace(document.protection, allowed=Allowed()).encryption()
    protect(document, dataclasses.replace(document.protection, opening_password="nueva"))
    save_over(document)
    assert_protected(path, "nueva", OWNER_PASSWORD, PRINT_ONLY)
    document.close()


def test_extracting_and_the_flattened_copy_carry_the_protection_chosen(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf"))
    protect(document, Protection(OPENING, PERMISSIONS, READ_ONLY))
    save(document.extract_plan([0], tmp_path / "extracted.pdf"))
    assert_protected(tmp_path / "extracted.pdf", OPENING, PERMISSIONS, READ_ONLY)
    save(document.save_plan(tmp_path / "flat.pdf", flatten=True))
    assert_protected(tmp_path / "flat.pdf", OPENING, PERMISSIONS, READ_ONLY)
    save(document.print_plan(tmp_path / "print.pdf", frozenset()))
    with pikepdf.open(tmp_path / "print.pdf") as pdf:
        assert not pdf.is_encrypted  # printing writes the PDF as it was opened
    document.close()


def test_unlocking_needs_the_permissions_password(tmp_path: Path) -> None:
    path = make_pdf_with_permissions(tmp_path / "locked.pdf", "print_lowres")
    document = OpenDocument.open(path)
    assert not can_change_protection(document)
    assert not allows_annotating(document)
    changes: list[Change] = []
    document.add_listener(changes.append)
    assert not document.unlock_protection("wrong")
    assert not document.unlock_protection("")  # it opens the PDF, but as anyone does
    assert changes == []
    assert document.unlock_protection(OWNER_PASSWORD)
    assert changes == [Change.PERMISSIONS]
    assert can_change_protection(document)
    assert document.protection.permissions_password == OWNER_PASSWORD
    assert allows_annotating(document)  # as if it had been opened with it
    assert not document.is_modified  # learning a password changes nothing in the document
    protect(document, dataclasses.replace(document.protection, opening_password=OPENING))
    save_over(document)
    assert_protected(path, OPENING, OWNER_PASSWORD, PRINT_ONLY)
    document.close()
