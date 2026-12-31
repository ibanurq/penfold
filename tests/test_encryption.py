"""Adding to a PDF with a password: what is added is encrypted as the rest, and read by Penfold and by others."""

import hashlib
import shutil
import subprocess
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import gi
import pikepdf
import pytest

gi.require_version("Poppler", "0.18")
from gi.repository import Poppler  # noqa: E402

from penfold.document.appending import append_changes, can_append, check_appended  # noqa: E402
from penfold.document.encryption import AesCbc, rc4  # noqa: E402
from penfold.errors import AppendError  # noqa: E402
from penfold.signing.gnutls import Gnutls  # noqa: E402
from tests.sample_pdfs import (  # noqa: E402
    OWNER_PASSWORD,
    USER_PASSWORD,
    make_pdf,
    make_pdf_with_encrypted_attachment,
    make_pdf_with_permissions,
)

# Each way a PDF is encrypted: its revision, whether with AES, and whether its metadata is encrypted too.
ENCRYPTIONS: dict[str, tuple[Literal[2, 3, 4, 5, 6], bool, bool]] = {
    "RC4, 40 bits": (2, False, False),
    "RC4, 128 bits": (3, False, False),
    "RC4, said by its name": (4, False, False),
    "AES, 128 bits": (4, True, True),
    "AES, without the metadata": (4, True, False),
    "AES, 256 bits, the first": (5, True, True),
    "AES, 256 bits": (6, True, True),
}
MODES = {"table": pikepdf.ObjectStreamMode.disable, "streams": pikepdf.ObjectStreamMode.generate}
# The first encryption with 256 bits had a flaw, and pikepdf warns of it; there are PDFs with it.
pytestmark = pytest.mark.filterwarnings("ignore:Encryption R=5 is deprecated")

SECRET = "Ana's own words, señora"


def make_encrypted_pdf(path: Path, kind: str, mode: str = "table", *, user: str = USER_PASSWORD) -> Path:
    """Write a PDF encrypted in one of the ENCRYPTIONS, that allows everything, with texts of its own in its catalog."""
    revision, aes, metadata = ENCRYPTIONS[kind]
    make_pdf(path)
    everything = pikepdf.Permissions(*(True for _permission in pikepdf.Permissions._fields))
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.docinfo["/Title"] = "Contrato"
        pdf.Root.Lang = pikepdf.String("es-ES")
        pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array(), DA=pikepdf.String("/Helv 0 Tf 0 g"))
        encryption = pikepdf.Encryption(
            owner=OWNER_PASSWORD, user=user, R=revision, aes=aes, metadata=metadata, allow=everything
        )
        pdf.save(path, encryption=encryption, object_stream_mode=MODES[mode])
    return path


@pytest.fixture(scope="module")
def aes() -> AesCbc:
    """What encrypts with AES: GnuTLS, here in the same process."""
    return Gnutls().encrypted


@pytest.fixture(params=[(kind, mode) for kind in ENCRYPTIONS for mode in MODES], ids=" ".join)
def encrypted(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    """A PDF encrypted in each way, with its objects apart or compressed together."""
    return make_encrypted_pdf(tmp_path / "encrypted.pdf", *request.param)


def add_note(pdf: pikepdf.Pdf) -> None:
    """Add a note to the first page, with a drawing, and texts at every depth."""
    drawing = pdf.make_stream(b"0 0 20 20 re f", Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Form)
    drawing.BBox = pikepdf.Array([0, 0, 20, 20])
    drawing.Author = pikepdf.String(SECRET)
    note = pikepdf.Dictionary(
        Type=pikepdf.Name.Annot,
        Subtype=pikepdf.Name.Text,
        Rect=pikepdf.Array([50, 50, 70, 70]),
        Contents=pikepdf.String(SECRET),
        T=pdf.make_indirect(pikepdf.String(SECRET)),
        AP=pikepdf.Dictionary(N=drawing),
        Inside=pikepdf.Array([1, pikepdf.String(SECRET), pikepdf.Dictionary(Deeper=pikepdf.String(SECRET))]),
        Empty=pikepdf.String(""),
    )
    pdf.pages[0].obj.Annots = pikepdf.Array([pdf.make_indirect(note)])
    pdf.Root.Own = pikepdf.String(SECRET)


@pytest.mark.parametrize("password", [USER_PASSWORD, OWNER_PASSWORD])
def test_what_is_added_is_read_with_either_password(
    encrypted: Path, tmp_path: Path, aes: AesCbc, password: str
) -> None:
    target = tmp_path / "noted.pdf"
    before = encrypted.read_bytes()
    append_changes(encrypted, target, add_note, password, aes)
    check_appended(encrypted, target, password)
    assert target.read_bytes().startswith(before)
    assert can_append(target, password)
    for each in (USER_PASSWORD, OWNER_PASSWORD):
        with pikepdf.open(target, password=each) as pdf:
            note = pdf.pages[0].obj.Annots[0]
            assert [str(note.Contents), str(note.T), str(note.Inside[1]), str(note.Inside[2].Deeper)] == [SECRET] * 4
            assert (str(note.Empty), int(note.Inside[0])) == ("", 1)
            assert note.AP.N.read_bytes() == b"0 0 20 20 re f"
            assert (str(note.AP.N.Author), str(pdf.Root.Own)) == (SECRET, SECRET)
            # What the objects written again had is read as before.
            assert (str(pdf.Root.Lang), str(pdf.Root.AcroForm.DA)) == ("es-ES", "/Helv 0 Tf 0 g")
            assert str(pdf.docinfo["/Title"]) == "Contrato"
            assert pdf.get_warnings() == []
        read = Poppler.Document.new_from_file(target.as_uri(), each).get_page(0).get_annot_mapping()
        assert [found.annot.get_contents() for found in read] == [SECRET]


def test_nothing_added_can_be_read_without_the_password(encrypted: Path, tmp_path: Path, aes: AesCbc) -> None:
    target = tmp_path / "noted.pdf"
    append_changes(encrypted, target, add_note, USER_PASSWORD, aes)
    added = target.read_bytes()[encrypted.stat().st_size :]
    written = SECRET.encode("latin-1")
    for shown in (written, written.hex().encode(), b"es-ES", b"Helv", b"20 20 re"):
        assert shown not in added
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(target)


@pytest.mark.skipif(shutil.which("qpdf") is None, reason="qpdf is not installed")
def test_another_program_finds_nothing_wrong(encrypted: Path, tmp_path: Path, aes: AesCbc) -> None:
    target = tmp_path / "noted.pdf"
    append_changes(encrypted, target, add_note, USER_PASSWORD, aes)
    done = subprocess.run(
        ["qpdf", f"--password={USER_PASSWORD}", "--check", target], capture_output=True, text=True, check=False
    )
    assert (done.returncode, done.stderr) == (0, "")


@pytest.mark.parametrize("kind", ENCRYPTIONS)
def test_a_signature_is_the_only_text_left_as_it_is(kind: str, tmp_path: Path, aes: AesCbc) -> None:
    """In a dictionary of a signature, and only there: the rest of what it says is encrypted."""
    path, target = make_encrypted_pdf(tmp_path / "encrypted.pdf", kind), tmp_path / "signed.pdf"

    def sign(pdf: pikepdf.Pdf) -> None:
        signature = pikepdf.Dictionary(Type=pikepdf.Name.Sig, ByteRange=pikepdf.Array([0, 1, 2, 3]))
        signature.Contents, signature.Reason = pikepdf.String(b"\xab" * 40), pikepdf.String("\xcd" * 40)
        another = pikepdf.Dictionary(Type=pikepdf.Name.Sig, Contents=pikepdf.String(b"\xef" * 40))
        pdf.Root.Signatures = pikepdf.Array([signature, another])

    append_changes(path, target, sign, USER_PASSWORD, aes)
    added = target.read_bytes()[path.stat().st_size :]
    assert [mark * 40 in added for mark in (b"ab", b"cd", b"ef")] == [True, False, False]
    with pikepdf.open(target, password=USER_PASSWORD) as pdf:
        signature, another = pdf.Root.Signatures.as_list()
        assert (bytes(signature.Contents), str(signature.Reason)) == (b"\xab" * 40, "\xcd" * 40)
        assert bytes(another.Contents) == b"\xef" * 40


def test_without_who_encrypts_it_is_not_changed(tmp_path: Path, aes: AesCbc) -> None:
    path = make_pdf_with_permissions(tmp_path / "permissions.pdf", "modify_annotation")
    assert can_append(path)
    with pytest.raises(AppendError, match="is encrypted"):
        append_changes(path, tmp_path / "noted.pdf", add_note)
    assert not (tmp_path / "noted.pdf").exists()
    append_changes(path, tmp_path / "noted.pdf", add_note, aes=aes)
    check_appended(path, tmp_path / "noted.pdf")


def test_a_pdf_that_only_encrypts_its_attached_files(tmp_path: Path, aes: AesCbc) -> None:
    """What is added goes plain, as the rest of its texts and streams."""
    path = make_pdf_with_encrypted_attachment(tmp_path / "files.pdf", "notes.txt", b"Hello", USER_PASSWORD)
    target = tmp_path / "noted.pdf"
    append_changes(path, target, add_note, USER_PASSWORD, aes)
    assert SECRET.encode("latin-1") in target.read_bytes()
    with pikepdf.open(target, password=USER_PASSWORD) as pdf:
        assert str(pdf.pages[0].obj.Annots[0].Contents) == SECRET


def test_a_file_attached_to_one_is_encrypted_as_the_others(tmp_path: Path, aes: AesCbc) -> None:
    """What is added goes plain, but not another file: whoever reads it takes it for encrypted."""
    path = make_pdf_with_encrypted_attachment(tmp_path / "files.pdf", "notes.txt", b"Hello", USER_PASSWORD)
    secret = b"What only the file says"

    def attach(pdf: pikepdf.Pdf) -> None:
        pdf.Root.Added = pdf.make_stream(secret, Type=pikepdf.Name.EmbeddedFile, Kept=pikepdf.String("Plain"))

    target = tmp_path / "attached.pdf"
    append_changes(path, target, attach, USER_PASSWORD, aes)
    added = target.read_bytes()[path.stat().st_size :]
    assert (zlib.compress(secret) in added, b"(Plain)" in added) == (False, True)
    with pikepdf.open(target, password=USER_PASSWORD) as pdf:
        number, generation = pdf.Root.Added.objgen
        own = number.to_bytes(3, "little") + generation.to_bytes(2, "little")
        key = hashlib.md5(pdf.encryption.encryption_key + own).digest()
        assert zlib.decompress(rc4(key, pdf.Root.Added.read_raw_bytes())) == secret


@pytest.mark.parametrize("what", [b"/StmF", b"/StrF"])
def test_a_pdf_encrypted_in_an_unknown_way_is_not_changed(what: bytes, tmp_path: Path, aes: AesCbc) -> None:
    path = make_pdf_with_encrypted_attachment(tmp_path / "odd.pdf", "notes.txt", b"Hello", USER_PASSWORD)
    path.write_bytes(path.read_bytes().replace(what + b" /Identity", what + b" /Whatever"))
    assert not can_append(path, USER_PASSWORD)
    with pytest.raises(AppendError, match="not known"):
        append_changes(path, tmp_path / "noted.pdf", add_note, USER_PASSWORD, aes)


def test_the_streams_it_had_are_not_changed(tmp_path: Path, aes: AesCbc) -> None:
    """Each may be encrypted in its own way, and nothing Penfold adds changes one."""
    path = make_encrypted_pdf(tmp_path / "encrypted.pdf", "AES, 256 bits")

    def change(pdf: pikepdf.Pdf) -> None:
        contents = next(item for item in pdf.objects if isinstance(item, pikepdf.Stream))
        contents.Extra = 1

    with pytest.raises(AppendError, match="would change"):
        append_changes(path, tmp_path / "changed.pdf", change, USER_PASSWORD, aes)
    assert not (tmp_path / "changed.pdf").exists()


@pytest.mark.parametrize(
    ("key", "plain", "encrypted"),
    [(b"Key", b"Plaintext", "bbf316e8d940af0ad3"), (b"Wiki", b"pedia", "1021bf0420")],
)
def test_rc4_gives_what_others_do(key: bytes, plain: bytes, encrypted: str) -> None:
    assert rc4(key, plain).hex() == encrypted
    assert rc4(key, rc4(key, plain)) == plain


@pytest.mark.parametrize(
    ("key", "encrypted"),
    [
        ("2b7e151628aed2a6abf7158809cf4f3c", "7649abac8119b246cee98e9b12e9197d5086cb9b507219ee95db113a917678b2"),
        (
            "603deb1015ca71be2b73aef0857d77811f352c073b6108d72d9810a30914dff4",
            "f58c4c04d6e5f1ba779eabfb5f7bfbd69cfc4e967edb808d679f777bc6702c7d",
        ),
    ],
)
def test_aes_is_that_of_its_standard(key: str, encrypted: str, aes: Callable[[bytes, bytes, bytes], bytes]) -> None:
    """The two first blocks of the examples it is published with (NIST SP 800-38A, F.2.1 and F.2.5)."""
    plain = "6bc1bee22e409f96e93d7e117393172aae2d8a571e03ac9c9eb76fac45af8e51"
    assert aes(bytes.fromhex(key), bytes(range(16)), bytes.fromhex(plain)).hex() == encrypted
