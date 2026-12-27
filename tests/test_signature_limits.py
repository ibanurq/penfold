"""What those who signed a PDF let change in it, and that saving never goes beyond it."""

from pathlib import Path
from typing import Any

import pikepdf
import pytest

from penfold.document.annotations import Kind, new_annotation
from penfold.document.commands.annotations import AddAnnotations
from penfold.document.document import OpenDocument
from penfold.document.saving import save
from penfold.document.signature_limits import allows_annotating, signing_limit
from penfold.errors import SaveError
from tests.sample_pdfs import make_pdf
from tests.sample_signatures import sign_pdf

LEVELS = (1, 2, 3)


@pytest.fixture
def plain(tmp_path: Path) -> Path:
    return make_pdf(tmp_path / "contract.pdf", page_count=1)


def limit(path: Path) -> int | None:
    """The limit read from a PDF, which must match whether it may be annotated."""
    with pikepdf.open(path) as pdf:
        found = signing_limit(pdf)
        assert allows_annotating(pdf) == (found in {None, 3})
        return found


def test_a_signature_without_limits_lets_annotate(plain: Path) -> None:
    assert limit(plain) is None
    assert limit(sign_pdf(plain)) is None
    assert limit(sign_pdf(plain, "Second")) is None


@pytest.mark.parametrize("level", LEVELS)
def test_a_certification_says_its_level(plain: Path, level: int) -> None:
    assert limit(sign_pdf(plain, certification=level)) == level


@pytest.mark.parametrize("level", LEVELS)
def test_a_signed_field_says_the_level_of_its_lock(plain: Path, level: int) -> None:
    assert limit(sign_pdf(plain, lock=level)) == level


def test_the_strictest_of_several_stands(plain: Path) -> None:
    sign_pdf(plain, "First", certification=3)
    assert limit(sign_pdf(plain, "Second")) == 3
    assert limit(sign_pdf(plain, "Third", lock=2)) == 2
    assert limit(sign_pdf(plain, "Fourth", lock=3)) == 2
    assert limit(sign_pdf(plain, "Fifth", lock=1)) == 1


def edited(path: Path, code: str) -> Path:
    """A signed PDF with something changed in its signature (as pikepdf writes it again, broken, but read the same)."""
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        field = pdf.Root.AcroForm.Fields[0]
        exec(code, {"pdf": pdf, "field": field, "signature": field.V, "pikepdf": pikepdf})
        pdf.save(path)
    return path


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("del signature.Reference[0].TransformParams.P", 2),
        ("del signature.Reference[0].TransformParams", 2),
        ("signature.Reference[0].TransformParams.P = 7", 2),
        ("signature.Reference[0].TransformParams.P = pikepdf.String('3')", 2),
        ("del signature.Reference", 2),  # The catalog still says that it certifies the document.
        ("del pdf.Root.Perms", 3),  # The signature still says it.
        ("signature.Reference[0].TransformMethod = pikepdf.Name.FieldMDP; del pdf.Root.Perms", None),
        ("signature.Reference = pikepdf.Array([None, 5]); del pdf.Root.Perms", None),
        ("signature.Reference = 5; pdf.Root.Perms = pikepdf.Array()", None),
        ("pdf.Root.Perms = pikepdf.Dictionary(UR3=signature); del signature.Reference", None),
    ],
)
def test_a_limit_that_is_not_as_it_should_be(plain: Path, code: str, expected: int | None) -> None:
    assert limit(edited(sign_pdf(plain, certification=3), code)) == expected


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("del field.Lock.P", None),  # Only about form fields.
        ("field.Lock.P = 9", 2),
        ("field.Lock = 1", None),
        ("del field.V", None),  # A place left to sign: its lock does not stand yet.
    ],
)
def test_a_lock_that_is_not_as_it_should_be(plain: Path, code: str, expected: int | None) -> None:
    assert limit(edited(sign_pdf(plain, lock=1), code)) == expected


@pytest.mark.parametrize("limits", [{"certification": 1}, {"certification": 2}, {"lock": 1}, {"lock": 2}])
def test_nothing_is_saved_against_those_who_signed(plain: Path, tmp_path: Path, limits: dict[str, Any]) -> None:
    """Whatever a tool lets do by mistake; without changes, it is saved as it is."""
    document = OpenDocument.open(sign_pdf(plain, **limits))
    copy = tmp_path / "copy.pdf"
    save(document.save_plan(copy))
    assert copy.read_bytes() == plain.read_bytes()
    document.execute(AddAnnotations(document, [new_annotation(Kind.RECTANGLE, 0, (10, 10, 90, 90), (1, 0, 0), "Alex")]))
    with pytest.raises(SaveError):
        save(document.save_plan(copy))
    assert copy.read_bytes() == plain.read_bytes()
    document.close()


@pytest.mark.parametrize("limits", [{"certification": 3}, {"lock": 3}, {}])
def test_annotations_are_saved_if_those_who_signed_allow_it(
    plain: Path, tmp_path: Path, limits: dict[str, Any]
) -> None:
    document = OpenDocument.open(sign_pdf(plain, **limits))
    document.execute(AddAnnotations(document, [new_annotation(Kind.RECTANGLE, 0, (10, 10, 90, 90), (1, 0, 0), "Alex")]))
    save(document.save_plan(tmp_path / "copy.pdf"))
    document.close()
    with pikepdf.open(tmp_path / "copy.pdf") as pdf:
        assert signing_limit(pdf) == next(iter(limits.values()), None)
        assert len(pdf.pages[0].obj.Annots) == 2
