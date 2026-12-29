"""The certificates the browsers keep on Linux: signing with those of made-up stores, never the user's.

The stores are made with NSS's own programs, and OpenSSL, with the certificates of tests/sample_certificates.py.
"""

import hashlib
import shutil
import subprocess
import sys
from collections.abc import Callable
from ctypes import c_void_p
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from penfold.errors import (
    CertificatePasswordError,
    CertificateStoreError,
    ExpiredCertificateError,
    FutureCertificateError,
    SigningError,
)
from penfold.signing import signer
from penfold.signing.signer import find_certificates, open_found_certificate
from penfold.system.linux import certificate_stores
from penfold.system.shared.stored_certificates import Scheme
from tests.sample_certificates import (
    AUTHORITY,
    HOLDER,
    KEY_ENCIPHERMENT,
    PASSWORD,
    MadeCertificate,
    authority,
    certificate,
    make_certificate,
)
from tests.test_signer import SIGNING_KINDS, file_to_sign, put

# Only for Linux (tests/conftest.py leaves this folder out on Windows): checking the types for Windows skips the rest
# of this file.
assert sys.platform != "win32"

pytestmark = pytest.mark.skipif(
    not all(shutil.which(program) for program in ("certutil", "pk12util", "openssl")),
    reason="certutil, pk12util (libnss3-tools) or openssl are not installed",
)

STORE_PASSWORD = "clavé 1"

type MakeStore = Callable[..., Path]


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home folder of the test's, where the stores are looked for."""
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setattr(certificate_stores.Path, "home", lambda: folder)
    monkeypatch.setattr(signer, "certificate_stores", certificate_stores.certificate_stores)
    return folder


@pytest.fixture
def make_store(home: Path, tmp_path: Path) -> MakeStore:
    """Make a store in a folder of the home, with certificates and, if it is said, a password."""

    def make(folder: str, *made: MadeCertificate, password: str = "") -> Path:
        store = home / folder
        store.mkdir(parents=True)
        (secret := tmp_path / "secret").write_text(password + "\n", encoding="utf-8")
        subprocess.run(["certutil", "-N", "-d", f"sql:{store}", "-f", secret], check=True, capture_output=True)
        for each in made:
            # The file, by OpenSSL: it is faster than GnuTLS, which makes its password hard to try.
            file = tmp_path / "each.p12"
            packed = ("openssl", "pkcs12", "-export", "-iter", "1", "-passout", "pass:x", "-out", file)
            subprocess.run(packed, input=each.as_text(), check=True, capture_output=True)
            command = ("pk12util", "-i", file, "-W", "x", "-d", f"sql:{store}", "-k", secret)
            subprocess.run(command, check=True, capture_output=True)
        return store

    return make


def test_the_stores_of_the_browsers_are_found(home: Path) -> None:
    """Those of Chrome and of each profile of Firefox, where each version keeps them."""
    assert certificate_stores.certificate_stores() == []
    folders = [
        ".pki/nssdb",
        ".local/share/pki/nssdb",
        ".mozilla/firefox/a.default",
        ".mozilla/firefox/b.work",
        ".config/mozilla/firefox/c.default",
    ]
    for folder in folders:
        (home / folder).mkdir(parents=True)
        (home / folder / "cert9.db").touch()
    (home / ".mozilla/firefox/Crash Reports").mkdir()
    (home / ".mozilla/firefox/profiles.ini").touch()
    assert certificate_stores.certificate_stores() == [str(home / folder) for folder in folders]


@pytest.mark.parametrize("kind", SIGNING_KINDS)
def test_each_kind_of_key_signs(kind: str, make_store: MakeStore, tmp_path: Path) -> None:
    make_store(".pki/nssdb", certificate(kind))
    room = file_to_sign(tmp_path / "file")
    [found] = find_certificates()
    assert (found.certificate.holder, found.is_locked, found.problem) == (HOLDER, False, None)
    with open_found_certificate(found) as opened:
        assert opened.certificate == found.certificate
        signature = opened.sign(room)
        put(room, signature)
        assert opened.is_signed(room)
    # With the certificate of its authority, but not the one above, which signs itself.
    assert authority().encoded() in signature
    assert authority().authorities[0].encoded() not in signature


def test_a_store_is_only_read(make_store: MakeStore, tmp_path: Path) -> None:
    store = make_store(".pki/nssdb", certificate("rsa"))

    def contents() -> dict[str, bytes]:
        return {file.name: hashlib.sha256(file.read_bytes()).digest() for file in store.iterdir()}

    before = contents()
    [found] = find_certificates()
    with open_found_certificate(found) as opened:
        opened.sign(file_to_sign(tmp_path / "file"))
    assert contents() == before


def test_a_store_with_a_password(make_store: MakeStore, tmp_path: Path) -> None:
    """Its certificates are seen without it, but it has to be given to sign; also with a strange name of its folder."""
    make_store('.mozilla/firefox/lo\'c "k" ñ \\x', certificate(), password=STORE_PASSWORD)
    room = file_to_sign(tmp_path / "file")
    [found] = find_certificates()
    assert (found.certificate.holder, found.is_locked, found.problem) == (HOLDER, True, None)
    for password in ("", PASSWORD, STORE_PASSWORD.upper()):
        with pytest.raises(CertificatePasswordError):
            open_found_certificate(found, password)
    with open_found_certificate(found, STORE_PASSWORD) as opened:
        put(room, opened.sign(room))
        assert opened.is_signed(room)


def test_only_those_for_signing_are_listed_and_why_one_cannot(make_store: MakeStore) -> None:
    """First those that can sign, the longest before; one for encrypting is not there, nor is one of an authority."""

    def made(name: str, starts: int = -30, ends: int = 365, **more: object) -> MadeCertificate:
        days = {"starts": timedelta(days=starts), "ends": timedelta(days=ends)}
        return make_certificate(f"CN={name}", authority=authority(), **days, **more)  # type: ignore[arg-type]

    make_store(
        ".pki/nssdb",
        made("Ended", ends=-2),
        made("Short", ends=10),
        made("Encrypts", usage=KEY_ENCIPHERMENT),
        made("Not yet", starts=5),
        made("Long"),
        made("Says nothing", ends=100, usage=None),
    )
    found = find_certificates()
    assert [(each.certificate.holder, type(each.problem)) for each in found] == [
        ("Long", type(None)),
        ("Says nothing", type(None)),
        ("Short", type(None)),
        ("Not yet", FutureCertificateError),
        ("Ended", ExpiredCertificateError),
    ]
    assert AUTHORITY not in {each.certificate.holder for each in found}
    with pytest.raises(ExpiredCertificateError):
        open_found_certificate(found[-1])


def test_a_certificate_in_several_stores_is_listed_once(make_store: MakeStore) -> None:
    """The one that needs no password, whichever comes first."""
    make_store(".pki/nssdb", certificate(), password=STORE_PASSWORD)
    open_one = make_store(".mozilla/firefox/a.default", certificate())
    make_store(".mozilla/firefox/b.default", certificate(), password=STORE_PASSWORD)
    [found] = find_certificates()
    assert (found.store, found.is_locked) == (str(open_one), False)


def test_a_damaged_store_does_not_hide_the_others(
    home: Path, make_store: MakeStore, caplog: pytest.LogCaptureFixture
) -> None:
    damaged = home / ".mozilla/firefox/a.default"
    damaged.mkdir(parents=True)
    (damaged / "cert9.db").write_bytes(b"SQLite format 3\0 and nothing more" * 100)
    make_store(".mozilla/firefox/b.default", certificate())
    [found] = find_certificates()
    assert found.certificate.holder == HOLDER
    assert "The certificates of a store could not be read" in caplog.text


def test_a_certificate_no_longer_there(make_store: MakeStore) -> None:
    """Neither if another took its place, nor if there is no store."""
    store = make_store(".pki/nssdb", certificate())
    [found] = find_certificates()
    shutil.rmtree(store)
    with pytest.raises(SigningError):
        open_found_certificate(found)
    make_store(".pki/nssdb", certificate("rsa"))
    with pytest.raises(SigningError, match="no longer in its store"):
        open_found_certificate(found)


@pytest.mark.parametrize("length", [-1, 0])
def test_a_key_that_does_not_know_what_its_signature_takes(length: int) -> None:
    """It says why, as when it cannot sign."""

    class FakeNss:
        library = SimpleNamespace(PK11_SignatureLen=lambda _key: length)

        def get(self, _function: str, *_arguments: object) -> c_void_p:
            return c_void_p(1)

        def now(self) -> int:
            return 0

        def certificates(self, _listed: c_void_p) -> list[c_void_p]:
            return []

        def error(self) -> str:
            return "SEC_ERROR_INVALID_KEY"

    key = certificate_stores.NssKey(FakeNss(), c_void_p(1), c_void_p(1))  # type: ignore[arg-type]
    with pytest.raises(CertificateStoreError, match="SEC_ERROR_INVALID_KEY"):
        key.sign(b"h" * 32, Scheme.ECDSA)
