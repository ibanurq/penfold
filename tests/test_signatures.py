"""Signed PDFs: what holds a signature, and how Penfold keeps it from breaking."""

from pathlib import Path

import pikepdf
import pytest

from penfold.document.access_permissions import AccessPermissions
from penfold.document.document import OpenDocument
from penfold.document.forms import signed_fields
from penfold.document.saving import save
from penfold.document.sources import SourceFile
from penfold.errors import SaveError
from tests.sample_pdfs import allowing, make_pdf, make_signed_pdf


def test_a_field_holding_a_signature_is_found(tmp_path: Path) -> None:
    with pikepdf.open(make_signed_pdf(tmp_path / "signed.pdf")) as pdf:
        [field] = signed_fields(pdf)
        assert field.T == "Signature1"


def test_an_empty_signature_field_holds_no_signature(tmp_path: Path) -> None:
    with pikepdf.open(make_signed_pdf(tmp_path / "to-sign.pdf", empty=True)) as pdf:
        assert signed_fields(pdf) == []


def test_a_signature_field_takes_its_type_from_its_parent(tmp_path: Path) -> None:
    path = make_signed_pdf(tmp_path / "signed.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        field = pdf.Root.AcroForm.Fields[0]
        del field["/FT"]
        parent = pdf.make_indirect(
            pikepdf.Dictionary(FT=pikepdf.Name.Sig, T=pikepdf.String("Signatures"), Kids=pikepdf.Array([field]))
        )
        field.Parent = parent
        pdf.Root.AcroForm.Fields = pikepdf.Array([parent])
        pdf.save(path)
    with pikepdf.open(path) as pdf:
        assert len(signed_fields(pdf)) == 1


def test_usage_rights_are_not_a_signature(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "form.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        rights = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Sig, Contents=pikepdf.String(bytes(64))))
        pdf.Root.Perms = pikepdf.Dictionary(UR3=rights)
        pdf.save(path)
    with pikepdf.open(path) as pdf:
        assert signed_fields(pdf) == []


def test_a_signed_pdf_is_kept_as_it_was_opened(tmp_path: Path) -> None:
    opened = make_signed_pdf(tmp_path / "signed.pdf")
    source = SourceFile(opened)
    assert source.signed
    assert source.untouched is not None
    assert source.untouched.read_bytes() == opened.read_bytes()
    source.close()
    assert not source.untouched.exists()


def test_a_signed_pdf_written_again_is_kept_as_it_was_opened_too(tmp_path: Path) -> None:
    opened = make_signed_pdf(tmp_path / "signed.pdf", broken_linearization=True)
    source = SourceFile(opened)
    assert not source.pdf.is_linearized  # written again, for Poppler
    assert source.untouched is not None
    assert source.untouched != source.path
    assert source.untouched.read_bytes() == opened.read_bytes()
    assert signed_fields(source.pdf)
    source.close()
    assert not source.untouched.exists()


def test_a_pdf_without_signatures_is_not_kept_twice(tmp_path: Path) -> None:
    source = SourceFile(make_signed_pdf(tmp_path / "to-sign.pdf", empty=True, broken_linearization=True))
    assert not source.signed
    assert source.untouched is None
    assert [path.name for path in source.path.parent.iterdir()] == [source.path.name]
    source.close()


def test_a_document_knows_it_is_signed(tmp_path: Path) -> None:
    signed = OpenDocument.open(make_signed_pdf(tmp_path / "signed.pdf"))
    plain = OpenDocument.open(make_pdf(tmp_path / "plain.pdf"))
    assert signed.signed
    assert not plain.signed
    signed.close()
    plain.close()


def test_nothing_in_a_signed_pdf_may_be_changed_but_its_pages_may_be_extracted(tmp_path: Path) -> None:
    document = OpenDocument.open(make_signed_pdf(tmp_path / "signed.pdf"))
    assert document.permissions == AccessPermissions(fill_forms=False, annotate=False, assemble=False, modify=False)
    assert document.can_extract
    assert not document.denies_anything  # the lock tells the PDF's permissions only
    document.respect_permissions(False)
    assert not document.permissions.annotate
    document.close()


def test_a_signed_pdf_keeps_what_its_permissions_deny(tmp_path: Path) -> None:
    path = make_signed_pdf(tmp_path / "signed.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.save(path, encryption=pikepdf.Encryption(owner="owner", user="", allow=allowing("extract")))
    document = OpenDocument.open(path)
    assert document.permissions == AccessPermissions(
        print=False, fill_forms=False, annotate=False, assemble=False, modify=False
    )
    assert (document.can_extract, document.denies_anything) == (False, True)
    document.respect_permissions(False)
    assert (document.permissions.print, document.can_extract) == (True, True)
    document.close()


def test_extracting_needs_only_what_can_extract_says(tmp_path: Path) -> None:
    document = OpenDocument.open(make_signed_pdf(tmp_path / "signed.pdf"))
    plan = document.extract_plan([1], tmp_path / "page.pdf")
    assert [page.source_index for page in plan.pages] == [1]
    document.close()


def test_a_signed_pdf_is_saved_as_it_was_opened_byte_for_byte(tmp_path: Path) -> None:
    opened = make_signed_pdf(tmp_path / "signed.pdf")
    document = OpenDocument.open(opened)
    plan = document.save_plan(tmp_path / "copy.pdf")
    assert save(plan) == 0
    assert plan.target.read_bytes() == opened.read_bytes()
    document.mark_saved(plan)
    assert document.path == plan.target
    document.close()


def test_a_signed_pdf_written_again_on_opening_is_saved_as_it_was(tmp_path: Path) -> None:
    opened = make_signed_pdf(tmp_path / "signed.pdf", broken_linearization=True)
    document = OpenDocument.open(opened)
    plan = document.save_plan(tmp_path / "copy.pdf")
    save(plan)
    assert plan.target.read_bytes() == opened.read_bytes()
    document.close()


def test_a_signed_pdf_saved_over_another_file_takes_its_place_and_its_permissions(tmp_path: Path) -> None:
    opened = make_signed_pdf(tmp_path / "signed.pdf")
    target = make_pdf(tmp_path / "other.pdf")
    target.chmod(0o600)
    document = OpenDocument.open(opened)
    save(document.save_plan(target))
    assert target.read_bytes() == opened.read_bytes()
    assert target.stat().st_mode & 0o777 == 0o600
    assert sorted(path.name for path in tmp_path.iterdir()) == ["other.pdf", "signed.pdf"]  # nothing left behind
    document.close()


def test_a_signed_pdf_that_cannot_be_copied_leaves_the_target_as_it_was(tmp_path: Path) -> None:
    opened = make_signed_pdf(tmp_path / "signed.pdf")
    document = OpenDocument.open(opened)
    plan = document.save_plan(tmp_path / "missing" / "copy.pdf")
    with pytest.raises(SaveError):
        save(plan)
    document.close()
