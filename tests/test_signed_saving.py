"""Saving the annotations of a signed PDF: written behind what was signed, which stays byte for byte."""

import dataclasses
import re
import shutil
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path

import gi
import pikepdf
import pytest

gi.require_foreign("cairo")

from penfold.document import saving  # noqa: E402
from penfold.document.annotations import (  # noqa: E402
    FOREIGN_KINDS,
    Annotation,
    Kind,
    managed_copy,
    new_annotation,
    with_lock,
)
from penfold.document.commands.annotations import (  # noqa: E402
    AddAnnotations,
    ChangeAnnotation,
    DeleteAnnotations,
)
from penfold.document.conversations import with_replies  # noqa: E402
from penfold.document.document import OpenDocument  # noqa: E402
from penfold.document.encryption import AesCbc  # noqa: E402
from penfold.document.forms import signed_fields  # noqa: E402
from penfold.document.image_files import image_from_file  # noqa: E402
from penfold.document.reshaping import moved  # noqa: E402
from penfold.document.saving import save  # noqa: E402
from penfold.errors import PasswordRequiredError, SaveError  # noqa: E402
from penfold.rendering.stamp_look import stamp_drawing  # noqa: E402
from penfold.rendering.text_box import redrawn, text_box_pdf  # noqa: E402
from tests.sample_pdfs import (  # noqa: E402
    OWNER_PASSWORD,
    USER_PASSWORD,
    make_pdf,
    make_pdf_with_odd_annotations,
    syntax_problems,
    write_by_hand,
)
from tests.sample_signatures import sign_pdf  # noqa: E402
from tests.test_appending import KINDS  # noqa: E402
from tests.test_encryption import ENCRYPTIONS, MODES, aes, make_encrypted_pdf  # noqa: E402
from tests.test_image_files import picture, written  # noqa: E402

__all__ = ["aes"]

YELLOW, RED = (1.0, 0.9, 0.2), (0.8, 0.0, 0.0)
A4_SIZE = (595.0, 842.0)
BOX = (100.0, 100.0, 300.0, 160.0)


@pytest.fixture(params=KINDS)
def signed(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    """A PDF signed twice, one signature drawn on its first page, of each kind by how it says where its objects are."""
    path = KINDS[request.param](tmp_path)
    return sign_pdf(sign_pdf(path, "First", rect=(50, 50, 150, 100)), "Second")


@pytest.fixture
def simple(tmp_path: Path) -> Path:
    """A PDF of two pages, signed once."""
    return sign_pdf(make_pdf(tmp_path / "contract.pdf", page_count=2))


@pytest.fixture
def opened() -> Iterator[Callable[..., OpenDocument]]:
    """What opens documents, with their password if they have one, closed when the test ends."""
    documents: list[OpenDocument] = []

    def open_document(path: Path, password: str = "") -> OpenDocument:
        documents.append(OpenDocument.open(path, password))
        return documents[-1]

    yield open_document
    for document in documents:
        document.close()


Opener = Callable[..., OpenDocument]


def saved(document: OpenDocument, target: Path, aes: AesCbc | None = None) -> Path:
    """Save a document to a file, whose signatures must all be there, as they were, and nothing must be wrong in it."""
    save(document.save_plan(target), aes)
    original, password = document.sources.spans[0].path, document.sources.spans[0].password
    assert target.read_bytes().startswith(original.read_bytes())
    with pikepdf.open(original, password=password) as before, pikepdf.open(target, password=password) as after:
        _ = list(after.objects)
        assert after.get_warnings() == []
        assert syntax_problems(after) == []
        assert signatures_of(after) == signatures_of(before)
        assert after.docinfo.get("/ModDate") == before.docinfo.get("/ModDate")
    return target


def signatures_of(pdf: pikepdf.Pdf) -> list[bytes]:
    """The signature fields that hold a signature, as they are written, each with its signature."""
    return [part.unparse(resolved=True) for field in signed_fields(pdf) for part in (field, field.V)]


def a_note(text: str = "A note", page: int = 0) -> Annotation:
    return new_annotation(Kind.COMMENT, page, (50, 60, 70, 80), YELLOW, "Alex", text=text)


def a_box() -> Annotation:
    return new_annotation(Kind.RECTANGLE, 0, (50, 60, 170, 180), RED, "Alex")


def one_of_each(document: OpenDocument, folder: Path) -> list[Annotation]:
    """An annotation of each type Penfold makes, on the first page."""
    file = written(folder, picture(), "picture.png")
    image, _size = image_from_file(file, 0, 0)
    stamp, _size = stamp_drawing("Approved", RED, 0, 0)
    box = text_box_pdf("Some text", (200, 60), RED)
    corners = ((100.0, 100.0), (300.0, 100.0), (200.0, 160.0))
    more: dict[Kind, dict[str, object]] = {
        Kind.HIGHLIGHT: {"quads": (BOX,)},
        Kind.UNDERLINE: {"quads": (BOX,)},
        Kind.SQUIGGLY: {"quads": (BOX,)},
        Kind.STRIKE_OUT: {"quads": (BOX,)},
        Kind.COMMENT: {"text": "A note"},
        Kind.TEXT_BOX: {"text": "Some text", "drawing": box},
        Kind.CALLOUT: {"text": "Some text", "drawing": box, "callout": ((50.0, 200.0), (88.0, 130.0), (100.0, 130.0))},
        Kind.RECTANGLE: {},
        Kind.CIRCLE: {},
        Kind.POLYGON: {"vertices": corners},
        Kind.ARROW: {"line": BOX},
        Kind.POLYLINE: {"vertices": corners},
        Kind.FREEHAND: {"strokes": (corners,)},
        Kind.IMAGE: {"drawing": image},
        Kind.STAMP: {"drawing": stamp, "stamp": "Approved"},
        Kind.FILE_ATTACHMENT: {"file": document.take_file(file)},
    }
    assert more.keys() == set(Kind) - FOREIGN_KINDS - {Kind.CLOUD}
    return [new_annotation(kind, 0, BOX, RED, "Alex", **entries) for kind, entries in more.items()]  # type: ignore[arg-type]


def kinds(annotations: list[Annotation]) -> list[Kind]:
    """The types of some annotations, in a fixed order."""
    return sorted((annotation.kind for annotation in annotations), key=list(Kind).index)


def test_every_type_of_annotation_is_added_changed_and_deleted(signed: Path, tmp_path: Path, opened: Opener) -> None:
    document = opened(signed)
    made = one_of_each(document, tmp_path)
    document.execute(AddAnnotations(document, made))
    document = opened(saved(document, tmp_path / "added.pdf"))
    assert kinds(document.annotations) == kinds(made)
    for annotation in list(document.annotations):
        changed = dataclasses.replace(managed_copy(annotation), author="Someone else")
        if changed.kind in {Kind.TEXT_BOX, Kind.CALLOUT}:
            changed = redrawn(changed)
        document.execute(ChangeAnnotation(document, annotation, changed))
    document = opened(saved(document, tmp_path / "changed.pdf"))
    assert kinds(document.annotations) == kinds(made)
    assert {annotation.author for annotation in document.annotations} == {"Someone else"}
    document.execute(DeleteAnnotations(document, document.annotations))
    document = opened(saved(document, tmp_path / "deleted.pdf"))
    assert document.annotations == []
    assert len(document.signatures) == 2


def test_an_annotation_is_moved_and_locked_keeping_its_drawing(signed: Path, tmp_path: Path, opened: Opener) -> None:
    document = opened(signed)
    rectangle = new_annotation(Kind.RECTANGLE, 0, BOX, RED, "Alex")
    document.execute(AddAnnotations(document, [rectangle, a_note()]))
    document = opened(saved(document, tmp_path / "added.pdf"))
    for annotation in list(document.annotations):
        changed = with_lock(moved(annotation, (20.0, 30.0), A4_SIZE), locked=True)
        document.execute(ChangeAnnotation(document, annotation, changed))
    assert document.save_plan().as_is
    document = opened(saved(document, tmp_path / "moved.pdf"))
    assert [annotation.locked for annotation in document.annotations] == [True, True]
    [rectangle] = [annotation for annotation in document.annotations if annotation.kind is Kind.RECTANGLE]
    assert rectangle.rectangle == pytest.approx((120, 130, 320, 190), abs=0.6)


def test_a_conversation_grows_changes_and_goes(signed: Path, tmp_path: Path, opened: Opener) -> None:
    document = opened(signed)
    document.execute(AddAnnotations(document, [a_note("Is it right?")]))
    document = opened(saved(document, tmp_path / "1.pdf"))
    reply = dataclasses.replace(a_note("It is"), in_reply_to=document.annotations[0].key)
    document.execute(AddAnnotations(document, [reply]))
    document = opened(saved(document, tmp_path / "2.pdf"))
    first = next(annotation for annotation in document.annotations if not annotation.in_reply_to)
    document.execute(ChangeAnnotation(document, first, dataclasses.replace(managed_copy(first), text="Is this right?")))
    document = opened(saved(document, tmp_path / "3.pdf"))
    first = next(annotation for annotation in document.annotations if not annotation.in_reply_to)
    assert first.text == "Is this right?"
    assert [item.text for item in with_replies(document.annotations, [first])] == ["It is", "Is this right?"]
    document.execute(DeleteAnnotations(document, with_replies(document.annotations, [first])))
    document = opened(saved(document, tmp_path / "4.pdf"))
    assert document.annotations == []


def test_saving_again_starts_from_the_pdf_as_it_was_opened(simple: Path, tmp_path: Path, opened: Opener) -> None:
    """What was added and deleted without closing the document is not left in the file."""
    document = opened(simple)
    target = tmp_path / "copy.pdf"
    note = a_note("A secret")
    document.execute(AddAnnotations(document, [note]))
    document.mark_saved(document.save_plan(saved(document, target)))
    document.execute(DeleteAnnotations(document, [note]))
    document.execute(AddAnnotations(document, [a_note("Nothing to hide", page=1)]))
    saved(document, target)
    assert b"A secret" not in target.read_bytes()
    assert [annotation.text for annotation in opened(target).annotations] == ["Nothing to hide"]


def test_undoing_everything_saves_the_pdf_as_it_was(simple: Path, tmp_path: Path, opened: Opener) -> None:
    document = opened(simple)
    document.execute(AddAnnotations(document, [a_note()]))
    document.undo()
    assert saved(document, tmp_path / "copy.pdf").read_bytes() == simple.read_bytes()


def test_a_signed_pdf_written_again_on_opening_is_annotated_as_it_was(tmp_path: Path, opened: Opener) -> None:
    """One whose linearization is broken: Penfold reads another copy of it, but saves the one that was signed."""
    from tests.sample_pdfs import make_signed_pdf

    path = make_signed_pdf(tmp_path / "signed.pdf", broken_linearization=True)
    document = opened(path)
    assert document.sources.spans[0].path.read_bytes() != path.read_bytes()
    document.execute(AddAnnotations(document, [a_note()]))
    target = tmp_path / "copy.pdf"
    save(document.save_plan(target))
    assert target.read_bytes().startswith(path.read_bytes())
    assert [annotation.text for annotation in opened(target).annotations] == ["A note"]


@pytest.mark.parametrize("make", [a_note, a_box], ids=["note", "box"])
def test_a_page_that_inherits_its_size_and_turn_only_gets_its_annotations(
    make: Callable[[], Annotation], tmp_path: Path, opened: Opener
) -> None:
    """Many programs write them once, for all the pages: they are not copied to the page."""
    path = tmp_path / "inherits.pdf"
    inherited = "/MediaBox [0 0 400 300] /CropBox [10 10 390 290] /Rotate 90 /Resources << /Font << >> >>"
    pages = [f"<< /Type /Page /Parent 2 0 R /Contents {number} 0 R >>" for number in (5, 5)]
    tree = f"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 {inherited} >>"
    content = "<< /Length 0 >>\nstream\n\nendstream"
    write_by_hand(path, ["<< /Type /Catalog /Pages 2 0 R >>", tree, *pages, content])
    document = opened(sign_pdf(path))
    document.execute(AddAnnotations(document, [make()]))
    target = saved(document, tmp_path / "copy.pdf")
    with pikepdf.open(target, inherit_page_attributes=False) as pdf:
        assert set(pdf.pages[0].obj.keys()) == {"/Type", "/Parent", "/Contents", "/Annots"}
        assert "/MediaBox" in pdf.Root.Pages
    [written] = opened(target).annotations
    assert written.rectangle == pytest.approx(make().rectangle, abs=1.0)


def test_what_a_page_lists_besides_its_annotations_stays(tmp_path: Path, opened: Opener) -> None:
    """Null, numbers and a reference to an object that does not exist, as other programs leave."""
    path = make_pdf_with_odd_annotations(tmp_path / "odd.pdf")
    document = opened(sign_pdf(path))
    [first, _reply] = document.annotations
    document.execute(AddAnnotations(document, [a_note(), a_note("Another", page=1)]))
    document.execute(DeleteAnnotations(document, with_replies(document.annotations, [first])))
    target = saved(document, tmp_path / "copy.pdf")
    with pikepdf.open(target) as pdf:
        listed = [pdf.pages[index].obj.Annots for index in range(2)]
        others = [
            [annots[index] for index in range(len(annots)) if not isinstance(annots[index], pikepdf.Object)]
            for annots in listed
        ]
    assert others == [[None, None, 42], [None, None]]


@pytest.mark.parametrize("wrong", ["content", "widget", "widget taken out", "catalog"])
def test_nothing_is_put_in_place_if_more_than_annotations_changed(
    wrong: str, simple: Path, tmp_path: Path, opened: Opener, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If some mistake made saving change what was signed, it is seen before the file is put in place."""
    change = saving._change_annotations

    def mistaken(pdf: pikepdf.Pdf, plan: saving.SavePlan, placed: dict[int, pikepdf.Page]) -> None:
        change(pdf, plan, placed)
        page = placed[0].obj
        if wrong == "content":
            page.Contents = pdf.make_stream(b"")
        elif wrong == "widget":
            page.Annots[0].Rect = pikepdf.Array([0, 0, 100, 100])
        elif wrong == "widget taken out":
            page.Annots = pikepdf.Array([page.Annots[1]])
        else:
            pdf.Root.Lang = pikepdf.String("es")

    monkeypatch.setattr(saving, "_change_annotations", mistaken)
    document = opened(simple)
    document.execute(AddAnnotations(document, [a_note()]))
    target = tmp_path / "copy.pdf"
    target.write_bytes(b"what was there")
    with pytest.raises(SaveError):
        save(document.save_plan(target))
    assert target.read_bytes() == b"what was there"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["contract.pdf", "copy.pdf"]


@pytest.mark.parametrize("password", [USER_PASSWORD, OWNER_PASSWORD])
@pytest.mark.parametrize(("kind", "mode"), [(kind, mode) for kind in ENCRYPTIONS for mode in MODES])
@pytest.mark.filterwarnings("ignore:Encryption R=5 is deprecated")
def test_one_with_a_password_is_annotated_too(  # noqa: PLR0913 (what it is, and what opens and encrypts it)
    kind: str, mode: str, password: str, *, tmp_path: Path, opened: Opener, aes: AesCbc
) -> None:
    """What is added goes encrypted as the rest: each type of annotation, those changed and those left."""
    path = make_encrypted_pdf(tmp_path / "contract.pdf", kind, mode)
    signed = sign_pdf(path, rect=(50, 50, 150, 100), password=password, aes=aes).read_bytes()

    document = opened(path, password)
    assert document.permissions.annotate
    added = [*one_of_each(document, tmp_path), a_note("Señora, a secret")]
    document.execute(AddAnnotations(document, added))
    first = saved(document, tmp_path / "1.pdf", aes)
    for text in ("a secret", "Some text", "Alex", "picture.png"):
        assert text.encode() not in first.read_bytes()[len(signed) :]
    document = opened(first, password)
    assert kinds(document.annotations) == kinds(added)
    note = next(item for item in document.annotations if item.text == "Señora, a secret")
    document.execute(ChangeAnnotation(document, note, dataclasses.replace(managed_copy(note), text="Another")))
    document.execute(DeleteAnnotations(document, [item for item in document.annotations if item.kind is Kind.STAMP]))
    second = saved(document, tmp_path / "2.pdf", aes)
    for each in (USER_PASSWORD, OWNER_PASSWORD):
        document = opened(second, each)
        assert kinds(document.annotations) == [kind for kind in kinds(added) if kind is not Kind.STAMP]
        assert {"Another", "A note"} <= {item.text for item in document.annotations}
        [attached] = [item.file for item in document.annotations if item.file is not None]
        assert document.attachment_data(attached) == (tmp_path / "picture.png").read_bytes()
        assert document.keeps_signed_file
        version = document.open_signed_file(document.signatures[0])
        assert version.sources.spans[0].path.read_bytes() == signed
        version.close()
    with pytest.raises(PasswordRequiredError):
        OpenDocument.open(second)


def run(*command: str | Path) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(command, capture_output=True, check=False)


def signature_by_openssl(folder: Path) -> Callable[[bytes], bytes]:
    """What signs for real, with a certificate made up now."""
    key, certificate, content = folder / "key.pem", folder / "certificate.pem", folder / "covered"
    subject = ("-days", "30", "-subj", "/CN=Made up", "-addext", "keyUsage=critical,digitalSignature,nonRepudiation")
    files = ("-keyout", key, "-out", certificate)
    assert run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", *files, *subject).returncode == 0

    def sign(covered: bytes) -> bytes:
        content.write_bytes(covered)
        signer = ("-signer", certificate, "-inkey", key, "-md", "sha256")
        done = run("openssl", "cms", "-sign", "-binary", "-in", content, *signer, "-outform", "DER")
        assert done.returncode == 0
        return done.stdout

    return sign


@pytest.mark.skipif(
    not all(shutil.which(program) for program in ("openssl", "pdfsig", "qpdf")),
    reason="openssl, pdfsig (Poppler) or qpdf is not installed",
)
@pytest.mark.parametrize("kind", KINDS)
def test_other_programs_say_the_signatures_are_still_valid(kind: str, tmp_path: Path, opened: Opener) -> None:
    """Signed for real, twice, and annotated: what matters most, told by who does check signatures."""
    signature = signature_by_openssl(tmp_path)
    path = KINDS[kind](tmp_path)
    sign_pdf(sign_pdf(path, "First", rect=(50, 50, 150, 100), signature=signature), "Second", signature=signature)
    document = opened(path)
    document.execute(AddAnnotations(document, one_of_each(document, tmp_path)))
    first = saved(document, tmp_path / "added.pdf")
    document = opened(first)
    document.execute(DeleteAnnotations(document, document.annotations[::2]))
    second = saved(document, tmp_path / "deleted.pdf")
    for target in (path, first, second):
        said = run("pdfsig", "-nocert", target).stdout
        # Its lines end as those of the system: on Windows, in \r\n.
        assert re.findall(rb"Signature Validation: (.*?)\r?\n", said) == [b"Signature is Valid."] * 2
        checked = run("qpdf", "--check", target)
        assert (checked.returncode, checked.stderr) == (0, b"")
    # The test sees a signature that is broken: the last PDF written again whole.
    with pikepdf.open(second) as pdf:
        pdf.save(tmp_path / "again.pdf")
    assert b"Signature is Valid" not in run("pdfsig", "-nocert", tmp_path / "again.pdf").stdout
