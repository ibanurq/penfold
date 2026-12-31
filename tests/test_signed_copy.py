"""Signing a document: a copy with a signature behind, that leaves all else as it was, judged by other programs too."""

import re
import shutil
import subprocess
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any

import gi
import pikepdf
import pytest

gi.require_foreign("cairo")

from penfold.document.annotations import Kind, new_annotation  # noqa: E402
from penfold.document.appending import append_changes  # noqa: E402
from penfold.document.commands.annotations import AddAnnotations  # noqa: E402
from penfold.document.commands.pages import RotatePages  # noqa: E402
from penfold.document.commands.protection import ChangeProtectionAndView  # noqa: E402
from penfold.document.document import OpenDocument  # noqa: E402
from penfold.document.forms import is_dynamic_form  # noqa: E402
from penfold.document.pdf_values import numbers  # noqa: E402
from penfold.document.protection import Allowed, Protection  # noqa: E402
from penfold.document.saving import save  # noqa: E402
from penfold.document.signature_limits import allowed_changes, signing_limit  # noqa: E402
from penfold.document.signatures import read_signatures  # noqa: E402
from penfold.document.signed_file import signed_length  # noqa: E402
from penfold.errors import InvalidTimestampError, NoTimestampAnswerError, SigningError  # noqa: E402
from penfold.signing import signed_copy  # noqa: E402
from penfold.signing.checks import check_only_signed  # noqa: E402
from penfold.signing.signature_field import Blank, add_signature  # noqa: E402
from penfold.signing.signed_copy import SigningPlan, sign_document  # noqa: E402
from penfold.signing.signer import Signer, open_certificate_file  # noqa: E402
from tests.sample_certificates import HOLDER, authority, certificate, plain_file  # noqa: E402
from tests.sample_pdfs import (  # noqa: E402
    OWNER_PASSWORD,
    USER_PASSWORD,
    declare_pdf_a,
    make_pdf,
    make_pdf_with_password,
    make_pdf_with_permissions,
    syntax_problems,
)
from tests.sample_signatures import sign_pdf  # noqa: E402
from tests.test_appending import KINDS, damaged_inside, something_after_the_end, something_before_the_start  # noqa: E402
from tests.test_encryption import ENCRYPTIONS, make_encrypted_pdf  # noqa: E402
from tests.timestamp_server import HAS_OPENSSL, TimestampAuthority  # noqa: E402

MOMENT = datetime(2026, 12, 28, 10, 30, tzinfo=timezone(timedelta(hours=1)))
LIMITS = (None, 3, 2, 1)
Opener = Callable[..., OpenDocument]


@pytest.fixture(scope="module")
def signer(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Signer]:
    """Ana Pérez's certificate, opened."""
    with open_certificate_file(plain_file(tmp_path_factory.mktemp("certificate") / "ana.p12")) as opened:
        yield opened


@pytest.fixture
def opened() -> Iterator[Opener]:
    """What opens documents, closed when the test ends."""
    documents: list[OpenDocument] = []

    def open_document(path: Path, password: str = "") -> OpenDocument:
        documents.append(OpenDocument.open(path, password))
        return documents[-1]

    yield open_document
    for document in documents:
        document.close()


class _Stopped(datetime):
    """A clock that is always at the same moment."""

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> "_Stopped":
        """The moment, whenever it is asked."""
        return cls.fromtimestamp(MOMENT.timestamp(), tz)


def signed(document: OpenDocument, target: Path, signer: Signer, limit: int | None = None) -> Path:
    """Sign a document to a file, in which nothing must be wrong."""
    source = document.sources.spans[0]
    with pikepdf.open(source.path, password=source.password) as pdf:
        had = signing_limit(pdf)
    sign_document(SigningPlan.take(document, target, limit), signer)
    with pikepdf.open(target) as pdf:
        _ = list(pdf.objects)
        assert pdf.get_warnings() == []
        assert syntax_problems(pdf) == []
        assert signing_limit(pdf) == (limit if limit is not None else had)
        assert HOLDER in {each.certificate.holder for each in read_signatures(pdf) if each.certificate}
    return target


def edited(path: Path, change: Callable[[pikepdf.Pdf], None]) -> Path:
    """A PDF with something changed, written whole again."""
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        change(pdf)
        pdf.save(path)
    return path


def rectangle() -> Any:
    return new_annotation(Kind.RECTANGLE, 0, (50, 60, 170, 180), (0.8, 0.0, 0.0), "Alex")


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("limit", LIMITS)
def test_the_signature_goes_behind_what_the_file_had(
    kind: str, limit: int | None, tmp_path: Path, opened: Opener, signer: Signer
) -> None:
    path = KINDS[kind](tmp_path)
    before = path.read_bytes()
    target = signed(opened(path), tmp_path / "signed.pdf", signer, limit)
    assert target.read_bytes().startswith(before)
    assert path.read_bytes() == before
    with pikepdf.open(target) as pdf:
        [signature] = read_signatures(pdf)
        assert signed_length(target, signature.covered) == target.stat().st_size
        [field] = pdf.Root.AcroForm.Fields.as_list()
        assert pdf.Root.AcroForm.SigFlags == 3
        assert pdf.pages[0].obj.Annots[-1].objgen == field.objgen
        assert (str(field.T), numbers(field.Rect), int(field.F)) == ("Signature1", [0, 0, 0, 0], 132)
        assert field.V.SubFilter == "/ETSI.CAdES.detached"
        assert pdf.Root.Extensions.ESIC.ExtensionLevel == 2
        assert ("/Perms" in pdf.Root, "/Reference" in field.V) == (limit is not None, limit is not None)


def test_the_signature_says_when_it_was_made(tmp_path: Path, opened: Opener, signer: Signer) -> None:
    """In the time of the computer, with its difference from UTC."""
    before = datetime.now(UTC).replace(microsecond=0)
    target = signed(opened(make_pdf(tmp_path / "contract.pdf")), tmp_path / "signed.pdf", signer)
    with pikepdf.open(target) as pdf:
        [signature] = read_signatures(pdf)
        assert re.fullmatch(r"D:\d{14}[+-]\d\d'\d\d'", str(pdf.Root.AcroForm.Fields[0].V.M))
    assert signature.signed_at is not None
    assert before <= signature.signed_at <= datetime.now(UTC)


@pytest.mark.parametrize("limits", [{}, {"certification": 2}, {"certification": 3}])
def test_a_second_signature_leaves_the_first_as_it_was(
    limits: dict[str, Any], tmp_path: Path, opened: Opener, signer: Signer
) -> None:
    path = sign_pdf(make_pdf(tmp_path / "contract.pdf"), rect=(50, 50, 150, 100), **limits)
    before = path.read_bytes()
    target = signed(opened(path), tmp_path / "signed.pdf", signer)
    assert target.read_bytes().startswith(before)
    with pikepdf.open(path) as old, pikepdf.open(target) as new:
        had, has = read_signatures(old), read_signatures(new)
        assert [each for each in has if each in had] == had
        assert len(has) == 2
        assert [str(field.T) for field in new.Root.AcroForm.Fields.as_list()] == ["Signature1", "Signature2"]
    with pytest.raises(ValueError, match="first signature"):
        SigningPlan.take(opened(path), tmp_path / "other.pdf", 2)


def test_the_same_person_signs_again_over_the_same_file(
    tmp_path: Path, opened: Opener, signer: Signer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At the same moment, so that the signatures say the same: each is told apart by what it covers."""
    monkeypatch.setattr(signed_copy, "datetime", _Stopped)
    path = make_pdf(tmp_path / "contract.pdf")
    for _turn in range(3):
        before = path.read_bytes()
        document = opened(path)
        signed(document, path, signer)
        assert not document.signed or path.read_bytes().startswith(before)
    with pikepdf.open(path) as pdf:
        signatures = read_signatures(pdf)
    assert signatures == [signatures[0]] * 3
    assert len({signature.covered for signature in signatures}) == 3


def test_what_is_signed_has_the_changes(tmp_path: Path, opened: Opener, signer: Signer) -> None:
    """Of a document not signed, any; of a signed one, its annotations, behind what was signed."""
    plain, once = make_pdf(tmp_path / "plain.pdf"), sign_pdf(make_pdf(tmp_path / "once.pdf"))
    document = opened(plain)
    document.execute(RotatePages(document, [0], 90))
    document.execute(AddAnnotations(document, [rectangle()]))
    assert not document.is_as_opened
    target = signed(document, tmp_path / "signed.pdf", signer, 3)
    assert document.is_modified
    with pikepdf.open(target) as pdf:
        assert pdf.pages[0].obj.Rotate == 90
        assert [str(each.Subtype) for each in pdf.pages[0].obj.Annots.as_list()] == ["/Square", "/Widget"]
    document = opened(once)
    document.execute(AddAnnotations(document, [rectangle()]))
    target = signed(document, tmp_path / "again.pdf", signer)
    assert target.read_bytes().startswith(once.read_bytes())
    with pikepdf.open(target) as pdf:
        assert [str(each.Subtype) for each in pdf.pages[0].obj.Annots.as_list()] == ["/Widget", "/Square", "/Widget"]


@pytest.mark.parametrize("make", [something_after_the_end, something_before_the_start])
def test_a_file_that_cannot_be_added_to_is_written_again(
    make: Callable[[Path], Path], tmp_path: Path, opened: Opener, signer: Signer
) -> None:
    path = make(tmp_path)
    target = signed(opened(path), tmp_path / "signed.pdf", signer)
    assert not target.read_bytes().startswith(path.read_bytes())


@pytest.mark.parametrize("behind", [b"", b"\nsomething else\n"])
def test_a_pdf_a_goes_on_being_it_once_signed(behind: bytes, tmp_path: Path, opened: Opener, signer: Signer) -> None:
    """Its standard takes signatures; also if nothing can be added to its file, which is then written again."""
    path = declare_pdf_a(make_pdf(tmp_path / "report.pdf"))
    path.write_bytes(path.read_bytes() + behind)
    document = opened(path)
    target = signed(document, tmp_path / "signed.pdf", signer)
    assert target.read_bytes().startswith(path.read_bytes()) is not bool(behind)
    assert (opened(target).pdf_a, document.pdf_a) == ("PDF/A-2b", "PDF/A-2b")
    # Signed again, and with a note in between.
    again = opened(target)
    again.execute(AddAnnotations(again, [rectangle()]))
    assert opened(signed(again, tmp_path / "again.pdf", signer)).pdf_a == "PDF/A-2b"


def test_a_pdf_a_with_changes_is_signed_without_declaring_it(tmp_path: Path, opened: Opener, signer: Signer) -> None:
    """Changes not saved yet, or saved in a copy and then undone: the document is that copy."""
    document = opened(declare_pdf_a(make_pdf(tmp_path / "report.pdf")))
    document.execute(RotatePages(document, [0], 90))
    assert opened(signed(document, tmp_path / "signed.pdf", signer)).pdf_a is None
    plan = document.save_plan(tmp_path / "copy.pdf")
    save(plan)
    document.mark_saved(plan)
    document.undo()
    assert opened(signed(document, tmp_path / "undone.pdf", signer)).pdf_a is None


def test_what_the_form_and_the_catalog_had_stays(tmp_path: Path, opened: Opener, signer: Signer) -> None:
    def fill(pdf: pikepdf.Pdf) -> None:
        texts = [
            pdf.make_indirect(pikepdf.Dictionary(FT=pikepdf.Name.Tx, T=pikepdf.String(name), V=pikepdf.String("x")))
            for name in ("Signature1", "Signature2")
        ]
        pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array(texts), DA=pikepdf.String("/Helv 0 Tf"), SigFlags=4)
        pdf.Root.Extensions = pikepdf.Dictionary(ADBE=pikepdf.Dictionary(ExtensionLevel=3))
        pdf.Root.Perms = pikepdf.Dictionary(UR3=pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Sig)))

    path = edited(make_pdf(tmp_path / "form.pdf"), fill)
    with pikepdf.open(signed(opened(path), tmp_path / "signed.pdf", signer, 2)) as pdf:
        form = pdf.Root.AcroForm
        assert [str(field.T) for field in form.Fields.as_list()] == ["Signature1", "Signature2", "Signature3"]
        assert (str(form.DA), int(form.SigFlags)) == ("/Helv 0 Tf", 7)
        assert set(pdf.Root.Extensions.keys()) == {"/ADBE", "/ESIC"}
        assert set(pdf.Root.Perms.keys()) == {"/UR3", "/DocMDP"}


@pytest.mark.parametrize("how", ["header", "catalog"])
def test_pdf_2_does_not_need_to_say_that_it_uses_pades(
    how: str, tmp_path: Path, opened: Opener, signer: Signer
) -> None:
    path = make_pdf(tmp_path / "contract.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        if how == "catalog":
            pdf.Root.Version = pikepdf.Name("/2.0")
        pdf.save(path, min_version="2.0" if how == "header" else "1.7")
    with pikepdf.open(signed(opened(path), tmp_path / "signed.pdf", signer)) as pdf:
        assert "/Extensions" not in pdf.Root


@pytest.mark.parametrize(
    ("action", "allowed"), [("/All", False), ("/Exclude", False), ("/Include", True), (None, True), ("/Other", True)]
)
@pytest.mark.parametrize("place", ["lock", "reference"])
def test_who_locks_the_fields_does_not_let_sign_in_a_new_one(
    place: str, action: str | None, allowed: bool, tmp_path: Path
) -> None:
    def lock(pdf: pikepdf.Pdf) -> None:
        parameters = pikepdf.Dictionary(Fields=pikepdf.Array([pikepdf.String("Name")]))
        if action is not None:
            parameters.Action = pikepdf.Name(action)
        field = pdf.Root.AcroForm.Fields[0]
        if place == "lock":
            field.Lock = parameters
        else:
            reference = pikepdf.Dictionary(TransformMethod=pikepdf.Name.FieldMDP, TransformParams=parameters)
            field.V.Reference = pikepdf.Array([reference])

    path = edited(sign_pdf(make_pdf(tmp_path / "locked.pdf")), lock)
    with pikepdf.open(path) as pdf:
        assert allowed_changes(pdf).sign == allowed


@pytest.mark.parametrize(
    ("make", "can_be_signed"),
    [
        (make_pdf, True),
        (lambda path: sign_pdf(make_pdf(path)), True),
        (lambda path: sign_pdf(make_pdf(path), certification=2), True),
        (lambda path: sign_pdf(make_pdf(path), certification=1), False),
        (lambda path: sign_pdf(make_pdf(path), lock=3), False),
        (lambda path: damaged_inside(path.parent), False),
        (make_pdf_with_permissions, False),
    ],
)
def test_the_documents_that_cannot_be_signed(
    make: Callable[[Path], Path], can_be_signed: bool, tmp_path: Path, opened: Opener
) -> None:
    document = opened(make(tmp_path / "document.pdf"))
    assert document.can_be_signed == can_be_signed
    if not can_be_signed:
        with pytest.raises(ValueError, match="cannot be signed"):
            SigningPlan.take(document, tmp_path / "signed.pdf")


def test_an_old_version_cannot_be_signed(tmp_path: Path, opened: Opener) -> None:
    document = opened(sign_pdf(make_pdf(tmp_path / "contract.pdf")))
    version = document.open_signed_file(document.signatures[0])
    assert (document.can_be_signed, version.can_be_signed) == (True, False)
    version.close()


@pytest.mark.parametrize(("has_xfa", "needs_drawing"), [(True, True), (True, False), (False, True)])
def test_a_form_that_another_program_draws_cannot_be_signed(
    has_xfa: bool, needs_drawing: bool, tmp_path: Path, opened: Opener
) -> None:
    def change(pdf: pikepdf.Pdf) -> None:
        pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array())
        if has_xfa:
            pdf.Root.AcroForm.XFA = pdf.make_stream(b"<xdp/>")
        pdf.Root.NeedsRendering = needs_drawing

    path = edited(make_pdf(tmp_path / "form.pdf"), change)
    with pikepdf.open(path) as pdf:
        assert is_dynamic_form(pdf) == (has_xfa and needs_drawing)
    assert opened(path).can_be_signed != (has_xfa and needs_drawing)


def adding_a_page_entry(pdf: pikepdf.Pdf) -> None:
    pdf.pages[0].obj.Rotate = 90


def adding_to_another_page(pdf: pikepdf.Pdf) -> None:
    pdf.pages[1].obj.Rotate = 90


def adding_to_the_catalog(pdf: pikepdf.Pdf) -> None:
    pdf.Root.PageMode = pikepdf.Name.UseOutlines


def adding_another_permission(pdf: pikepdf.Pdf) -> None:
    pdf.Root.Perms = pikepdf.Dictionary(UR3=pikepdf.Dictionary())


def adding_another_field(pdf: pikepdf.Pdf) -> None:
    pdf.Root.AcroForm.Fields.append(pikepdf.Dictionary(T=pikepdf.String("Other")))


def taking_the_limit_away(pdf: pikepdf.Pdf) -> None:
    del pdf.Root.AcroForm.Fields[-1].V.Reference
    del pdf.Root.Perms


@pytest.mark.parametrize(
    "more",
    [
        adding_a_page_entry,
        adding_to_another_page,
        adding_to_the_catalog,
        adding_another_permission,
        adding_another_field,
        taking_the_limit_away,
    ],
)
def test_any_other_change_is_seen(more: Callable[[pikepdf.Pdf], None], tmp_path: Path) -> None:
    unsigned, written = make_pdf(tmp_path / "unsigned.pdf"), tmp_path / "written.pdf"

    def change(pdf: pikepdf.Pdf) -> None:
        add_signature(pdf, Blank(), MOMENT, 2)
        more(pdf)

    rewritten = append_changes(unsigned, written, change)
    with pytest.raises(SigningError):
        check_only_signed(unsigned, written, rewritten, 2)


class FakeSigner(Signer):
    """One that signs badly, or too long, or fails."""

    def __init__(self, signature: bytes = b"\x30\x00", *, is_good: bool = True) -> None:
        """Say what it signs with, and whether it says that it is good."""
        self._signature, self._is_good = signature, is_good

    def sign(self, _room: object, _ask: object = None) -> bytes:
        """Give always the same signature."""
        return self._signature

    def is_signed(self, _room: object) -> bool:
        """Say always the same."""
        return self._is_good


@pytest.mark.parametrize("wrong", [FakeSigner(is_good=False), FakeSigner(b"\x30" * 20_000)])
def test_a_signature_that_is_not_good_leaves_nothing(wrong: Signer, tmp_path: Path, opened: Opener) -> None:
    target = tmp_path / "signed.pdf"
    target.write_bytes(b"what it had")
    document = opened(make_pdf(tmp_path / "contract.pdf"))
    with pytest.raises(SigningError):
        sign_document(SigningPlan.take(document, target), wrong)
    assert target.read_bytes() == b"what it had"
    assert {path.name for path in tmp_path.iterdir()} == {"contract.pdf", "signed.pdf"}


def test_a_field_that_cannot_be_written_is_not_signed_without(
    tmp_path: Path, opened: Opener, signer: Signer, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = opened(make_pdf(tmp_path / "contract.pdf"))
    document.execute(RotatePages(document, [0], 90))
    monkeypatch.setattr(signed_copy, "save", lambda _plan, _aes: 2)
    with pytest.raises(SigningError, match="2 form fields"):
        sign_document(SigningPlan.take(document, tmp_path / "signed.pdf"), signer)
    assert not (tmp_path / "signed.pdf").exists()


def test_a_file_that_cannot_be_written_is_told(tmp_path: Path, opened: Opener, signer: Signer) -> None:
    document = opened(make_pdf(tmp_path / "contract.pdf"))
    with pytest.raises(SigningError):
        sign_document(SigningPlan.take(document, tmp_path / "missing" / "signed.pdf"), signer)


@pytest.mark.skipif(not HAS_OPENSSL, reason="openssl is not installed")
def test_the_timestamp_goes_with_the_signature(tmp_path: Path, opened: Opener, signer: Signer) -> None:
    before = datetime.now(UTC).replace(microsecond=0)
    path, target = make_pdf(tmp_path / "contract.pdf"), tmp_path / "signed.pdf"
    ask = TimestampAuthority(tmp_path / "authority").answer
    sign_document(SigningPlan.take(opened(path), target, 2), signer, ask)
    with pikepdf.open(target) as pdf:
        assert syntax_problems(pdf) == []
        [signature] = read_signatures(pdf)
    assert signature.timestamp is not None
    assert signature.timestamp.issuer == "Sellos de prueba"
    assert before <= signature.timestamp.time <= datetime.now(UTC)
    assert target.read_bytes().startswith(path.read_bytes())
    if shutil.which("pdfsig"):
        assert run("pdfsig", "-nocert", target).stdout.count(b"Signature is Valid.") == 1


def test_without_the_timestamp_there_is_no_copy(tmp_path: Path, opened: Opener, signer: Signer) -> None:
    """It is told, so that the user decides."""

    def no_answer(_query: bytes) -> bytes:
        raise NoTimestampAnswerError

    document = opened(make_pdf(tmp_path / "contract.pdf"))
    with pytest.raises(NoTimestampAnswerError):
        sign_document(SigningPlan.take(document, tmp_path / "signed.pdf"), signer, no_answer)
    assert [path.name for path in tmp_path.iterdir()] == ["contract.pdf"]


def test_a_timestamp_that_does_not_fit_is_told_apart(tmp_path: Path, opened: Opener) -> None:
    """Without it, the signature may fit."""
    document = opened(make_pdf(tmp_path / "contract.pdf"))
    plan = SigningPlan.take(document, tmp_path / "signed.pdf")
    with pytest.raises(InvalidTimestampError):
        sign_document(plan, FakeSigner(b"\x30" * 20_000), lambda query: query)
    assert [path.name for path in tmp_path.iterdir()] == ["contract.pdf"]


HAS_JUDGES = all(shutil.which(program) for program in ("openssl", "pdfsig", "qpdf"))


def run(*command: str | Path) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(command, capture_output=True, check=False)


@pytest.mark.skipif(not HAS_JUDGES, reason="openssl, pdfsig (Poppler) or qpdf is not installed")
@pytest.mark.parametrize("kind", KINDS)
def test_other_programs_say_both_signatures_are_good(kind: str, tmp_path: Path, opened: Opener, signer: Signer) -> None:
    """Signed twice, with a note between; and once a byte changes, they say that it is not."""
    once = signed(opened(KINDS[kind](tmp_path)), tmp_path / "once.pdf", signer, 3)
    document = opened(once)
    document.execute(AddAnnotations(document, [rectangle()]))
    with open_certificate_file(plain_file(tmp_path / "rsa.p12", certificate("rsa"))) as another:
        twice = signed(document, tmp_path / "twice.pdf", another)
    said = run("pdfsig", "-nocert", twice).stdout.decode()
    assert said.count("Signature is Valid.") == 2
    assert said.count("ETSI.CAdES.detached") == 2
    assert run("qpdf", "--check", twice).returncode == 0
    root, signature, covered = tmp_path / "root.der", tmp_path / "signature", tmp_path / "covered"
    root.write_bytes(authority().authorities[0].encoded())
    pem = tmp_path / "root.pem"
    assert run("openssl", "x509", "-inform", "DER", "-in", root, "-out", pem).returncode == 0
    data = twice.read_bytes()
    with pikepdf.open(twice) as pdf:
        places = [each.covered for each in read_signatures(pdf)]
    for each in places:
        start, length, behind, rest = each.ranges
        signature.write_bytes(each.contents)
        covered.write_bytes(data[start:length] + data[behind : behind + rest])
        judge = ("openssl", "cms", "-verify", "-cades", "-binary", "-inform", "DER", "-purpose", "any", "-CAfile", pem)
        assert run(*judge, "-in", signature, "-content", covered).returncode == 0
    changed = bytearray(data)
    changed[data.index(b"/MediaBox") if b"/MediaBox" in data else 12] ^= 1
    twice.write_bytes(changed)
    assert run("pdfsig", "-nocert", twice).stdout.count(b"Signature is Valid.") == 0


# With a password, or with permissions.


@pytest.mark.parametrize("password", [USER_PASSWORD, OWNER_PASSWORD])
@pytest.mark.parametrize("mode", ["table", "streams"])
@pytest.mark.parametrize("kind", ENCRYPTIONS)
@pytest.mark.filterwarnings("ignore:Encryption R=5 is deprecated")
def test_a_document_with_a_password_is_signed_twice(  # noqa: PLR0913 (what it is, and what signs it)
    kind: str, mode: str, password: str, *, tmp_path: Path, opened: Opener, signer: Signer
) -> None:
    """It keeps its passwords, and all it had; the second signature leaves the first as it was."""
    path = make_encrypted_pdf(tmp_path / "secret.pdf", kind, mode)
    once, twice = tmp_path / "once.pdf", tmp_path / "twice.pdf"
    sign_document(SigningPlan.take(opened(path, password), once, 3), signer)
    copy = opened(once, password)
    assert (copy.signed, copy.can_be_signed, copy.permissions.annotate) == (True, True, True)
    copy.execute(AddAnnotations(copy, [rectangle()]))
    sign_document(SigningPlan.take(copy, twice), signer)
    assert once.read_bytes().startswith(path.read_bytes())
    assert twice.read_bytes().startswith(once.read_bytes())
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(twice)
    for each in (USER_PASSWORD, OWNER_PASSWORD):
        with pikepdf.open(twice, password=each) as pdf:
            assert (len(read_signatures(pdf)), signing_limit(pdf)) == (2, 3)
            assert "/Square" in [str(item.Subtype) for item in pdf.pages[0].obj.Annots.as_list()]
            assert [str(field.T) for field in pdf.Root.AcroForm.Fields.as_list()] == ["Signature1", "Signature2"]
            assert (str(pdf.docinfo["/Title"]), str(pdf.Root.Lang)) == ("Contrato", "es-ES")
    if HAS_JUDGES:
        assert run("pdfsig", "-nocert", "-upw", USER_PASSWORD, twice).stdout.count(b"Signature is Valid.") == 2
        assert run("qpdf", f"--password={USER_PASSWORD}", "--check", twice).returncode == 0
        data = bytearray(twice.read_bytes())
        data[path.stat().st_size + 20] ^= 1
        twice.write_bytes(data)
        assert run("pdfsig", "-nocert", "-upw", USER_PASSWORD, twice).stdout.count(b"Signature is Valid.") == 0


@pytest.mark.parametrize("password", ["", OWNER_PASSWORD])
def test_what_changed_in_a_document_with_permissions_is_signed(
    password: str, tmp_path: Path, opened: Opener, signer: Signer
) -> None:
    path = make_pdf_with_permissions(tmp_path / "contract.pdf", "modify_annotation", "modify_other", "extract")
    document = opened(path, password)
    document.execute(AddAnnotations(document, [rectangle()]))
    target = tmp_path / "signed.pdf"
    sign_document(SigningPlan.take(document, target), signer)
    with pikepdf.open(target) as pdf:
        assert pdf.pages[0].obj.Annots[0].Subtype == "/Square"
        assert len(read_signatures(pdf)) == 1
        assert (pdf.allow.modify_other, pdf.allow.extract, pdf.allow.print_highres) == (True, True, False)
        assert pdf.user_password_matched
        assert not pdf.owner_password_matched


def test_signing_takes_the_permissions_to_annotate_and_to_change_the_rest(tmp_path: Path, opened: Opener) -> None:
    """Or to be its owner, or not to respect them, as for all the rest."""
    for permissions, allowed in (
        (("modify_annotation", "modify_other"), True),
        (("modify_annotation", "modify_form", "extract"), False),
        (("modify_other", "modify_form", "extract"), False),
    ):
        path = make_pdf_with_permissions(tmp_path / "locked.pdf", *permissions)
        document = opened(path)
        assert document.can_be_signed == allowed
        document.respect_permissions(False)
        assert document.can_be_signed
        document.respect_permissions(True)
        assert document.unlock_protection(OWNER_PASSWORD)
        assert document.can_be_signed
        assert opened(path, OWNER_PASSWORD).can_be_signed


@pytest.mark.parametrize(
    "protection",
    [
        Protection("to open", ""),
        Protection("", "of the owner", Allowed(modify=False)),
        Protection("to open", "of the owner"),
    ],
)
def test_a_password_just_set_is_that_of_the_signed_copy(
    protection: Protection, tmp_path: Path, opened: Opener, signer: Signer
) -> None:
    document = opened(make_pdf(tmp_path / "contract.pdf"))
    document.execute(ChangeProtectionAndView(document, protection=protection))
    plan = SigningPlan.take(document, tmp_path / "signed.pdf")
    assert "to open" not in repr(plan)
    assert "of the owner" not in repr(plan)
    sign_document(plan, signer)
    copy = opened(tmp_path / "signed.pdf", protection.opening_password)
    assert (len(copy.signatures), copy.protection.opening_password) == (1, protection.opening_password)
    assert copy.protection.allowed == protection.allowed
    assert copy.unlock_protection(protection.permissions_password or "to open")


def test_a_password_just_taken_away_is_not_in_the_signed_copy(tmp_path: Path, opened: Opener, signer: Signer) -> None:
    document = opened(make_pdf_with_password(tmp_path / "secret.pdf"), OWNER_PASSWORD)
    document.execute(ChangeProtectionAndView(document, protection=Protection()))
    assert not signed(document, tmp_path / "signed.pdf", signer).read_bytes().count(b"/Encrypt")


def test_a_document_with_a_password_that_cannot_be_added_to_is_written_again(
    tmp_path: Path, opened: Opener, signer: Signer
) -> None:
    path = make_encrypted_pdf(tmp_path / "secret.pdf", "AES, 256 bits")
    path.write_bytes(path.read_bytes() + b"\nsomething else\n")
    target = tmp_path / "signed.pdf"
    sign_document(SigningPlan.take(opened(path, USER_PASSWORD), target), signer)
    with pikepdf.open(target, password=OWNER_PASSWORD) as pdf:
        assert (len(read_signatures(pdf)), pdf.owner_password_matched) == (1, True)
