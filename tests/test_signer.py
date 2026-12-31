"""Signing with a certificate file: opened in a process apart, which has its key, with made-up certificates."""

import contextlib
import logging
import shutil
import subprocess
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from penfold.errors import (
    CertificateFileError,
    CertificatePasswordError,
    ExpiredCertificateError,
    FutureCertificateError,
    MissingKeyError,
    NotForSigningError,
    SigningError,
    UnknownKeyError,
)
from penfold.signing import aes_process, process, signer
from penfold.signing.aes_process import AesProcess
from penfold.signing.cms import CmsSignature, is_good
from penfold.signing.gnutls import Gnutls, GnutlsError, datum
from penfold.signing.pkcs12 import open_certificate
from penfold.signing.process import SigningProcess
from penfold.signing.signer import Room, Signer, open_certificate_file
from penfold.system import own_processes
from tests.sample_certificates import (
    AUTHORITY,
    HOLDER,
    KEY_ENCIPHERMENT,
    KEYS,
    OLD_ENCRYPTION,
    OLDER_ENCRYPTION,
    PASSWORD,
    authority,
    certificate,
    certificate_file,
    file_without_password,
    gnutls,
    make_certificate,
    plain_file,
)
from tests.sample_signatures import timestamp_token, utc_time

SIGNING_KINDS = [kind for kind in KEYS if kind != "ed25519"]
BEFORE, BEHIND = b"%PDF-1.7 what is before", b"what is behind %%EOF"
PLACE = 20_000


def file_to_sign(path: Path, before: bytes = BEFORE, behind: bytes = BEHIND) -> Room:
    """Write a file with room for a signature between two pieces."""
    path.write_bytes(before + b"<" + b"0" * PLACE + b">" + behind)
    return Room(path, len(before), len(before) + PLACE + 2)


def put(room: Room, signature: bytes) -> None:
    """Write a signature in its place."""
    with room.path.open("r+b") as file:
        file.seek(room.start + 1)
        file.write(signature.hex().encode())


def swap_byte(path: Path, place: int) -> None:
    """Change a byte of a file."""
    data = bytearray(path.read_bytes())
    data[place] ^= 1
    path.write_bytes(data)


@pytest.fixture
def ana(tmp_path: Path) -> Iterator[Signer]:
    """Ana Pérez's certificate, opened."""
    with open_certificate_file(plain_file(tmp_path / "ana.p12")) as opened:
        yield opened


@pytest.mark.parametrize("kind", SIGNING_KINDS)
def test_each_kind_of_key_signs(kind: str, tmp_path: Path) -> None:
    room = file_to_sign(tmp_path / "file")
    unsigned = room.path.read_bytes()
    with open_certificate_file(plain_file(tmp_path / "ana.p12", certificate(kind))) as opened:
        signature = opened.sign(room)
        assert room.path.read_bytes() == unsigned
        put(room, signature)
        assert opened.is_signed(room)


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl is not installed")
@pytest.mark.parametrize("kind", SIGNING_KINDS)
def test_another_program_says_the_signature_is_good(kind: str, tmp_path: Path) -> None:
    """OpenSSL, trusting only the authority above the one that gave the certificate, which comes with the signature."""
    room = file_to_sign(tmp_path / "file")
    with open_certificate_file(plain_file(tmp_path / "ana.p12", certificate(kind))) as opened:
        (tmp_path / "signature").write_bytes(opened.sign(room))
    top = authority().authorities[0].encoded()
    trusted = tmp_path / "trusted.pem"
    trusted.write_bytes(subprocess.run(["openssl", "x509"], input=top, capture_output=True, check=True).stdout)

    def verified(covered: bytes) -> bool:
        (tmp_path / "covered").write_bytes(covered)
        files = ("-in", "signature", "-content", "covered", "-CAfile", trusted, "-out", "read")
        # -cades: with the certificate that signs said in the signature (signing-certificate-v2), and that one.
        command = ("openssl", "cms", "-verify", "-cades", "-binary", "-inform", "DER", "-purpose", "any", *files)
        return subprocess.run(command, cwd=tmp_path, capture_output=True, check=False).returncode == 0

    assert verified(BEFORE + BEHIND)
    assert not verified(BEFORE + BEHIND + b" ")


@pytest.mark.parametrize("place", [0, len(BEFORE) - 1, len(BEFORE) + PLACE + 2, -1])
def test_a_byte_changed_is_seen(ana: Signer, tmp_path: Path, place: int) -> None:
    room = file_to_sign(tmp_path / "file")
    put(room, ana.sign(room))
    assert ana.is_signed(room)
    swap_byte(room.path, place)
    assert not ana.is_signed(room)


def test_a_signature_that_is_not_there_or_is_another_is_seen(ana: Signer, tmp_path: Path) -> None:
    room = file_to_sign(tmp_path / "file")
    assert not ana.is_signed(room)
    with open_certificate_file(plain_file(tmp_path / "other.p12", certificate("p-384"))) as other:
        put(room, other.sign(room))
        assert other.is_signed(room)
    assert not ana.is_signed(room)
    room.path.write_bytes(room.path.read_bytes().replace(b"<3", b"<z"))
    with pytest.raises(SigningError):
        ana.is_signed(room)


def test_the_certificate_says_whose_it_is(ana: Signer) -> None:
    assert (ana.certificate.holder, ana.certificate.authority) == (HOLDER, AUTHORITY)
    assert ana.certificate.valid_until is not None
    assert timedelta(days=364) < ana.certificate.valid_until - datetime.now(UTC) < timedelta(days=366)


def test_the_password_is_needed(tmp_path: Path) -> None:
    path = certificate_file(tmp_path / "ana.p12")
    for wrong in ("", "wrong", PASSWORD.upper()):
        with pytest.raises(CertificatePasswordError):
            open_certificate_file(path, wrong)
    with open_certificate_file(path, PASSWORD) as opened:
        assert opened.certificate.holder == HOLDER


@pytest.mark.parametrize("encryption", [OLD_ENCRYPTION, OLDER_ENCRYPTION])
def test_a_file_encrypted_as_long_ago_is_opened(tmp_path: Path, encryption: int) -> None:
    path = certificate_file(tmp_path / "ana.p12", encryption=encryption)
    with open_certificate_file(path, PASSWORD) as opened:
        assert opened.certificate.holder == HOLDER


def test_a_file_without_what_its_password_is_checked_with(tmp_path: Path) -> None:
    path = certificate_file(tmp_path / "ana.p12", has_mac=False)
    with pytest.raises(CertificatePasswordError):
        open_certificate_file(path, "wrong")
    with open_certificate_file(path, PASSWORD) as opened:
        assert opened.certificate.holder == HOLDER


def test_a_file_without_a_password_is_opened_without_asking(tmp_path: Path) -> None:
    """With an empty password, and with none at all, which is written otherwise."""
    empty = certificate_file(tmp_path / "empty.p12", password="")
    for path in (empty, file_without_password(tmp_path / "none.p12")):
        with open_certificate_file(path) as opened:
            assert opened.certificate.holder == HOLDER


def write_bytes(data: bytes) -> Callable[[Path], Path]:
    def write(path: Path) -> Path:
        path.write_bytes(data)
        return path

    return write


def folder(path: Path) -> Path:
    path.mkdir()
    return path


def cut_short(path: Path) -> Path:
    whole = plain_file(path).read_bytes()
    path.write_bytes(whole[: len(whole) // 2])
    return path


@pytest.mark.parametrize(
    ("write", "error"),
    [
        (lambda path: path, CertificateFileError),  # It is not there.
        (folder, CertificateFileError),  # It is there, but cannot be read.
        (write_bytes(b""), CertificateFileError),
        (write_bytes(b"%PDF-1.7"), CertificateFileError),
        (cut_short, CertificateFileError),
        (lambda path: certificate_file(path, certificates=()), CertificateFileError),
        (lambda path: certificate_file(path, has_key=False), MissingKeyError),
        (lambda path: certificate_file(path, certificates=[certificate("p-384")]), MissingKeyError),
        (lambda path: certificate_file(path, certificate("ed25519")), UnknownKeyError),
        (lambda path: plain_file(path, make_certificate(usage=KEY_ENCIPHERMENT)), NotForSigningError),
        (lambda path: plain_file(path, make_certificate(ends=timedelta(minutes=-1))), ExpiredCertificateError),
        (lambda path: plain_file(path, make_certificate(starts=timedelta(minutes=1))), FutureCertificateError),
    ],
)
def test_why_a_file_does_not_sign(
    tmp_path: Path, write: Callable[[Path], Path], error: type[CertificateFileError]
) -> None:
    path = write(tmp_path / "ana.p12")
    with pytest.raises(CertificateFileError) as raised:
        open_certificate_file(path, PASSWORD)
    assert type(raised.value) is error


def test_a_file_too_large_to_be_a_certificate_is_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = plain_file(tmp_path / "ana.p12")
    monkeypatch.setattr(signer, "LARGEST_CERTIFICATE_FILE", path.stat().st_size - 1)
    with pytest.raises(CertificateFileError):
        open_certificate_file(path)


def test_a_certificate_that_does_not_say_what_it_is_for_signs(tmp_path: Path) -> None:
    with open_certificate_file(plain_file(tmp_path / "ana.p12", make_certificate(usage=None))) as opened:
        assert opened.certificate.holder == HOLDER


def test_when_an_expired_certificate_did(tmp_path: Path) -> None:
    ended = make_certificate(starts=timedelta(days=-3), ends=timedelta(days=-2))
    with pytest.raises(ExpiredCertificateError) as raised:
        open_certificate_file(plain_file(tmp_path / "ana.p12", ended))
    since = datetime.now(UTC) - raised.value.valid_until
    assert timedelta(days=2) <= since < timedelta(days=2, minutes=5)


def test_the_password_goes_nowhere_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Neither to the arguments of the process, nor to a file, nor to the log, also when something fails."""
    arguments: list[object] = []
    start = own_processes.start_own_module

    def started(module: str) -> "subprocess.Popen[bytes]":
        made = start(module)
        arguments.append(made.args)
        return made

    monkeypatch.setattr(process, "start_own_module", started)
    caplog.set_level(logging.DEBUG)
    path = certificate_file(tmp_path / "ana.p12")
    with open_certificate_file(path, PASSWORD) as opened, pytest.raises(SigningError) as failed:
        opened.sign(Room(tmp_path / "missing", 1, 2))
    with pytest.raises(CertificatePasswordError) as refused:
        open_certificate_file(path, "wrong password")
    said = f"{arguments} {caplog.text} {failed.value} {refused.value}"
    assert len(arguments) == 2
    assert PASSWORD not in said
    assert "wrong password" not in said
    assert [file.name for file in tmp_path.iterdir()] == ["ana.p12"]


def test_only_the_process_apart_reads_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its key is never in the memory of Penfold itself, not even encrypted."""
    path = plain_file(tmp_path / "ana.p12")
    monkeypatch.setattr(Path, "read_bytes", lambda read: pytest.fail(f"{read} was read"))
    with open_certificate_file(path) as opened:
        assert opened.certificate.holder == HOLDER


def test_the_signature_does_not_go_where_it_is_said(ana: Signer, tmp_path: Path) -> None:
    room = file_to_sign(tmp_path / "file")
    size = room.path.stat().st_size
    for start, end in ((0, 10), (10, 10), (20, 10), (10, size), (10, size + 1)):
        with pytest.raises(SigningError):
            ana.sign(Room(room.path, start, end))
    # It goes on after a request it could not do.
    put(room, ana.sign(room))
    assert ana.is_signed(room)


def test_it_encrypts_what_goes_in_a_pdf_with_a_password(ana: Signer) -> None:
    """As GnuTLS does (see test_encryption.py); with what is not a key, it only says so."""
    key, first, data = bytes(range(16)), bytes(16), b"sixteen bytes..." * 2
    assert ana.encrypt(key, first, data) == Gnutls().encrypted(key, first, data)
    for wrong in ((key[1:], first, data), (key, first[1:], data), (key, first, data[1:])):
        with pytest.raises(SigningError, match="GNUTLS_E_"):
            ana.encrypt(*wrong)
    assert not ana.is_closed


def test_without_a_certificate_the_process_only_starts_when_it_is_asked_to_encrypt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As saving does: most of what is saved needs none."""
    started: list[SigningProcess] = []

    def start() -> SigningProcess:
        started.append(SigningProcess())
        return started[-1]

    monkeypatch.setattr(aes_process, "SigningProcess", start)
    with AesProcess():
        pass
    assert started == []
    key, first, data = bytes(range(32)), bytes(16), b"sixteen bytes..." * 2
    with AesProcess() as aes:
        assert [aes(key, first, data) for _time in range(2)] == [Gnutls().encrypted(key, first, data)] * 2
        assert not started[0].has_ended
    assert (len(started), started[0].has_ended) == (1, True)


def test_once_closed_it_does_not_sign(ana: Signer, tmp_path: Path) -> None:
    room = file_to_sign(tmp_path / "file")
    ana.close()
    ana.close()
    with pytest.raises(SigningError, match="closed"):
        ana.sign(room)


def test_if_the_process_ends_penfold_does_not(ana: Signer, tmp_path: Path) -> None:
    room = file_to_sign(tmp_path / "file")
    ana._process._process.kill()
    with pytest.raises(SigningError, match="ended"):
        ana.sign(room)


def test_a_process_that_takes_too_long_is_stopped(ana: Signer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(SigningProcess, "_exchange", lambda asked, _request: asked._process.stdout.readline())
    with pytest.raises(SigningError, match="ended"):
        ana._process.ask({}, 0.1)


def test_it_can_be_closed_from_another_thread_meanwhile(ana: Signer, monkeypatch: pytest.MonkeyPatch) -> None:
    waiting = threading.Event()

    def exchange(asked: SigningProcess, _request: bytes) -> bytes:
        waiting.set()
        assert asked._process.stdout is not None
        return asked._process.stdout.readline()

    monkeypatch.setattr(SigningProcess, "_exchange", exchange)
    errors: list[SigningError] = []

    def ask() -> None:
        try:
            ana._process.ask({}, 60)
        except SigningError as error:
            errors.append(error)

    asking = threading.Thread(target=ask)
    asking.start()
    assert waiting.wait(10)
    ana.close()
    asking.join(10)
    assert len(errors) == 1


def test_the_process_ends_when_penfold_does(ana: Signer) -> None:
    """Also if it ends without warning: the system closes what it was writing to."""
    started = ana._process._process
    assert started.stdin is not None
    started.stdin.close()
    assert started.wait(10) == 0
    started.stdin = None


def test_without_the_process_it_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_module: str) -> None:
        raise OSError

    monkeypatch.setattr(process, "start_own_module", fail)
    with pytest.raises(SigningError, match="started"):
        open_certificate_file(plain_file(tmp_path / "ana.p12"))


@pytest.mark.parametrize("kind", ["rsa", "p-256"])
def test_the_timestamp_goes_in_the_same_signature(kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Built again, without the key: an elliptic curve would give another value, which would not be the one stamped."""
    library = gnutls()
    opened = open_certificate(library, plain_file(tmp_path / "ana.p12", certificate(kind)).read_bytes(), "")
    covered = datum(BEFORE + BEHIND)
    used: list[str] = []
    call = library.call

    def counted(function: str, *arguments: object) -> int:
        used.append(function)
        return call(function, *arguments)

    monkeypatch.setattr(library, "call", counted)
    signature = CmsSignature(library, opened, covered)
    token = timestamp_token(utc_time("261211090500Z"))
    stamped = signature.with_timestamp(covered, token)
    assert used.count("privkey_sign_hash2") == 1
    assert signature.value in signature.encoded
    assert signature.value in stamped
    assert token in stamped
    assert token not in signature.encoded
    assert is_good(library, stamped, opened.chain[0], covered)
    with contextlib.suppress(GnutlsError):
        signature.with_timestamp(datum(BEHIND), token)
        pytest.fail("another content was signed with the same value")
