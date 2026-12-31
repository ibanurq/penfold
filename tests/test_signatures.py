"""Signed PDFs: what holds a signature, and how Penfold keeps it from breaking."""

import sys
from pathlib import Path
from typing import Any

import pikepdf
import pytest

from penfold.document.access_permissions import AccessPermissions
from penfold.document.commands.pages import AddPages
from penfold.document.document import OpenDocument, PdfToMerge
from penfold.document.forms import signature_fields, signed_fields, widget_dictionaries
from penfold.document.saving import save
from penfold.document.sources import SourceFile
from penfold.errors import SaveError
from tests.sample_pdfs import allowing, make_pdf, make_signed_pdf
from tests.sample_signatures import sign_pdf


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


def test_one_without_signatures_is_kept_only_to_know_its_file_by_it(tmp_path: Path) -> None:
    opened = make_signed_pdf(tmp_path / "to-sign.pdf", empty=True, broken_linearization=True)
    source = SourceFile(opened)
    assert not source.signed
    assert source.untouched is None
    assert source.as_read.read_bytes() == opened.read_bytes()
    source.close()
    assert not source.as_read.exists()


def test_a_document_knows_it_is_signed(tmp_path: Path) -> None:
    signed = OpenDocument.open(make_signed_pdf(tmp_path / "signed.pdf"))
    plain = OpenDocument.open(make_pdf(tmp_path / "plain.pdf"))
    assert signed.signed
    assert not plain.signed
    signed.close()
    plain.close()


def test_only_the_annotations_of_a_signed_pdf_may_be_changed_and_its_pages_extracted(tmp_path: Path) -> None:
    document = OpenDocument.open(make_signed_pdf(tmp_path / "signed.pdf"))
    assert document.permissions == AccessPermissions(fill_forms=False, annotate=True, assemble=False, modify=False)
    assert document.can_extract
    assert not document.denies_anything  # the lock tells the PDF's permissions only
    document.respect_permissions(False)
    assert not document.permissions.modify
    document.close()


@pytest.mark.parametrize("limits", [{"certification": 1}, {"certification": 2}, {"lock": 1}, {"lock": 2}])
def test_not_even_them_if_those_who_signed_it_do_not_allow_it(tmp_path: Path, limits: dict[str, Any]) -> None:
    document = OpenDocument.open(sign_pdf(make_pdf(tmp_path / "signed.pdf"), **limits))
    for respected in (True, False):
        document.respect_permissions(respected)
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


def test_a_signed_pdf_saved_over_another_file_takes_its_place(tmp_path: Path) -> None:
    opened = make_signed_pdf(tmp_path / "signed.pdf")
    target = make_pdf(tmp_path / "other.pdf")
    document = OpenDocument.open(opened)
    save(document.save_plan(target))
    assert target.read_bytes() == opened.read_bytes()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["other.pdf", "signed.pdf"]  # nothing left behind
    document.close()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no permission bits: chmod only makes a file read-only")
def test_a_signed_pdf_saved_over_another_file_takes_its_permissions(tmp_path: Path) -> None:
    opened = make_signed_pdf(tmp_path / "signed.pdf")
    target = make_pdf(tmp_path / "other.pdf")
    target.chmod(0o600)
    document = OpenDocument.open(opened)
    save(document.save_plan(target))
    assert target.stat().st_mode & 0o777 == 0o600
    document.close()


def test_a_signed_pdf_that_cannot_be_copied_leaves_the_target_as_it_was(tmp_path: Path) -> None:
    opened = make_signed_pdf(tmp_path / "signed.pdf")
    document = OpenDocument.open(opened)
    plan = document.save_plan(tmp_path / "missing" / "copy.pdf")
    with pytest.raises(SaveError):
        save(plan)
    document.close()


def signatures_in(path: Path) -> tuple[int, int, int]:
    """How many signed fields, signature fields and signature widgets on the pages a PDF has."""
    with pikepdf.open(path) as pdf:
        fields = signature_fields(pdf)
        widgets = {widget.objgen for field in fields for widget in widget_dictionaries(field)}
        on_pages = 0
        for page in pdf.pages:
            annotations = page.obj.get("/Annots")
            if isinstance(annotations, pikepdf.Array):
                on_pages += sum(annotations[index].objgen in widgets for index in range(len(annotations)))
        return len(signed_fields(pdf)), len(fields), on_pages


def test_pages_extracted_from_a_signed_pdf_come_without_its_signatures(tmp_path: Path) -> None:
    path = make_signed_pdf(tmp_path / "signed.pdf", page_count=3)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        [field] = signed_fields(pdf)
        pdf.Root.Perms = pikepdf.Dictionary(DocMDP=field.V)
        pdf.Root.DSS = pikepdf.Dictionary(Certs=pikepdf.Array())
        pdf.save(path)
    document = OpenDocument.open(path)
    target = tmp_path / "extracted.pdf"
    save(document.extract_plan([0, 2], target))
    assert signatures_in(target) == (0, 0, 0)
    with pikepdf.open(target) as pdf:
        assert len(pdf.pages) == 2
        assert "/SigFlags" not in pdf.Root.AcroForm
        assert "/Perms" not in pdf.Root
        assert "/DSS" not in pdf.Root
    assert signatures_in(path) == (1, 1, 1)  # the original stays as it is
    document.close()


def test_pages_are_extracted_from_a_signed_pdf_whose_page_lists_more_than_annotations(tmp_path: Path) -> None:
    """Besides the signature's widget, its first page lists null and a number, as other programs may leave."""
    path = make_signed_pdf(tmp_path / "signed.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0].obj
        page.Annots = pdf.make_indirect(pikepdf.Array([page.Annots[0], None, 42]))
        pdf.save(path)
    document = OpenDocument.open(path)
    target = tmp_path / "extracted.pdf"
    save(document.extract_plan([0], target))
    with pikepdf.open(target) as pdf:
        annots = pdf.pages[0].obj.Annots
        assert [annots[index] for index in range(len(annots))] == [None, 42]
        assert signed_fields(pdf) == []
    document.close()


def test_a_field_left_to_sign_stays_when_the_signatures_go(tmp_path: Path) -> None:
    path = make_signed_pdf(tmp_path / "signed.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        page = pdf.pages[1].obj
        empty = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Annot,
                Subtype=pikepdf.Name.Widget,
                FT=pikepdf.Name.Sig,
                T=pikepdf.String("Signature2"),
                P=page,
                Rect=pikepdf.Array([100, 100, 300, 150]),
            )
        )
        page.Annots = pdf.make_indirect(pikepdf.Array([empty]))
        pdf.Root.AcroForm.Fields.append(empty)
        pdf.save(path)
    document = OpenDocument.open(path)
    target = tmp_path / "extracted.pdf"
    save(document.extract_plan([0, 1], target))
    assert signatures_in(target) == (0, 1, 1)
    with pikepdf.open(target) as pdf:
        assert pdf.Root.AcroForm.SigFlags == 1  # signature fields, but nothing to keep by only adding
    document.close()


def test_merging_a_signed_pdf_leaves_out_its_signatures(tmp_path: Path) -> None:
    files = [PdfToMerge(make_signed_pdf(tmp_path / "signed.pdf")), PdfToMerge(make_pdf(tmp_path / "plain.pdf"))]
    merged = OpenDocument.merge(
        files, tmp_path / "merged.pdf", bookmark_per_file=False, keep_bookmarks=False, respect_permissions=True
    )
    assert not merged.signed
    save(merged.save_plan())
    assert signatures_in(merged.path) == (0, 0, 0)
    with pikepdf.open(merged.path) as pdf:
        assert len(pdf.pages) == 5
    merged.close()


def test_pages_of_a_signed_pdf_added_to_another_come_without_its_signatures(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf"))
    added = document.add_source(make_signed_pdf(tmp_path / "signed.pdf"))
    document.execute(AddPages(document, added, 0))
    save(document.save_plan())
    assert signatures_in(document.path) == (0, 0, 0)
    document.close()


def test_a_signed_pdf_is_printed_with_its_signatures_drawn(tmp_path: Path) -> None:
    document = OpenDocument.open(make_signed_pdf(tmp_path / "signed.pdf"))
    target = tmp_path / "print.pdf"
    save(document.print_plan(target, frozenset()))
    assert signatures_in(target) == (1, 1, 1)
    document.close()
