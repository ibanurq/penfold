"""Signing with a certificate the system keeps, whichever the system is: with a store made up here."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from penfold.document.signatures import Certificate
from penfold.errors import CertificateStoreError, KeyCancelledError, UnknownKeyError
from penfold.signing import signer, stored, worker
from penfold.signing.cms import CmsSignature, is_good
from penfold.signing.gnutls import PK_ECDSA, Gnutls, datum
from penfold.signing.opened import Problem, Unusable
from penfold.signing.signer import find_certificates
from penfold.signing.stored import HASH_NAME, certificates_in, open_stored
from penfold.system.shared.stored_certificates import Scheme
from tests.sample_certificates import (
    KEY_ENCIPHERMENT,
    PASSWORD,
    MadeCertificate,
    authority,
    certificate,
    gnutls,
    make_certificate,
)

COVERED = b"what is signed"
CURVE = 32


@dataclass
class FakeKey:
    """A key that answers with the signature the test says."""

    chain: list[bytes]
    signature: bytes | CertificateStoreError
    asked: tuple[bytes, Scheme] | None = None

    def sign(self, hashed: bytes, scheme: Scheme) -> bytes:
        """That signature, or fail, if it is an error."""
        self.asked = hashed, scheme
        if isinstance(self.signature, CertificateStoreError):
            raise self.signature
        return self.signature


class FakeStore:
    """A store with certificates and, if it is said, a password."""

    def __init__(
        self, *made: MadeCertificate, password: str = "", signature: bytes | CertificateStoreError = b""
    ) -> None:
        """Take the certificates, and what the key of each answers. No window has been given yet."""
        self.window = 0
        self.made = made
        self.password = password
        self.is_locked = bool(password)
        self.given = FakeKey([], signature)

    def unlock(self, password: str) -> bool:
        """Whether it is the password."""
        return password == self.password

    def certificates(self) -> list[bytes]:
        """Those given."""
        return [each.encoded() for each in self.made]

    def key(self, encoded: bytes, window: int) -> FakeKey:
        """The key of one of them."""
        self.window = window
        [made] = [each for each in self.made if each.encoded() == encoded]
        self.given.chain = [each.encoded() for each in (made, *made.authorities)]
        return self.given


type UseStore = Callable[[FakeStore], FakeStore]


@pytest.fixture
def use_store(monkeypatch: pytest.MonkeyPatch) -> UseStore:
    """Have a store be the one that is opened."""

    def use(store: FakeStore) -> FakeStore:
        monkeypatch.setattr(stored, "open_store", lambda _place: store)
        return store

    return use


def test_only_those_for_signing_are_given(use_store: UseStore) -> None:
    known, unknown = certificate(), certificate("ed25519")
    use_store(FakeStore(known, make_certificate(usage=KEY_ENCIPHERMENT), unknown, password=PASSWORD))
    assert certificates_in(gnutls(), "") == ([(known.encoded(), True), (unknown.encoded(), False)], True)


def test_one_that_cannot_be_read_is_left_out(use_store: UseStore, monkeypatch: pytest.MonkeyPatch) -> None:
    store = use_store(FakeStore())
    monkeypatch.setattr(store, "certificates", lambda: [b"\x30\x03abc", certificate().encoded()])
    assert certificates_in(gnutls(), "") == ([(certificate().encoded(), True)], False)


def test_why_one_cannot_be_used(use_store: UseStore) -> None:
    use_store(FakeStore(certificate(), certificate("ed25519"), password=PASSWORD))
    for made, password, problem in (
        (certificate(), "another", Problem.PASSWORD),
        (certificate("ed25519"), PASSWORD, Problem.UNKNOWN_KEY),
    ):
        with pytest.raises(Unusable) as raised:
            open_stored(gnutls(), "", made.encoded(), password, 0)
        assert raised.value.problem == problem


@pytest.mark.parametrize(
    ("first", "second", "written"),
    [
        (b"\x01" * CURVE, b"\x02" * CURVE, b"\x30\x44\x02\x20" + b"\x01" * CURVE + b"\x02\x20" + b"\x02" * CURVE),
        # A number that would seem negative has a zero before, and one that starts with zeros is written without them.
        (b"\x80" * CURVE, b"\x01" * CURVE, b"\x30\x45\x02\x21\0" + b"\x80" * CURVE + b"\x02\x20" + b"\x01" * CURVE),
        (b"\0" * 30 + b"\x7f\x01", b"\0" * 31 + b"\x80", b"\x30\x08\x02\x02\x7f\x01\x02\x02\0\x80"),
    ],
)
def test_the_two_numbers_of_a_curve(use_store: UseStore, first: bytes, second: bytes, written: bytes) -> None:
    store = use_store(FakeStore(certificate(), signature=first + second))
    opened = open_stored(gnutls(), "", certificate().encoded(), "", 0)
    assert opened.algorithm == PK_ECDSA
    assert opened.sign_hash(0, b"h" * 32) == written
    assert store.given.asked == (b"h" * 32, Scheme.ECDSA)


def test_only_the_hash_expected_is_signed(use_store: UseStore) -> None:
    """Another would be signed as if it were that, and the signature would be of nothing."""
    store = use_store(FakeStore(certificate(), certificate("rsa"), signature=b"\x01" * CURVE * 2))
    curve, rsa = (open_stored(gnutls(), "", made.encoded(), "", 0) for made in store.made)
    rsa.sign_hash(0, HASH_NAME + b"h" * 32)
    assert store.given.asked == (b"h" * 32, Scheme.RSA)
    store.given.asked = None
    for opened, hashed in ((curve, b"h" * 48), (curve, b"h" * 20), (rsa, b"h" * 32), (rsa, HASH_NAME[:-1] + b"h" * 33)):
        with pytest.raises(CertificateStoreError, match="SHA-256"):
            opened.sign_hash(0, hashed)
    assert store.given.asked is None


def test_the_authority_above_all_does_not_go_with_the_signature(use_store: UseStore) -> None:
    use_store(FakeStore(certificate()))
    chain = open_stored(gnutls(), "", certificate().encoded(), "", 0).chain
    assert [gnutls().encoded(each) for each in chain] == [certificate().encoded(), authority().encoded()]


def test_one_that_signs_itself_goes_alone(use_store: UseStore) -> None:
    own = make_certificate()
    use_store(FakeStore(own))
    assert [gnutls().encoded(each) for each in open_stored(gnutls(), "", own.encoded(), "", 0).chain] == [own.encoded()]


@pytest.mark.parametrize(
    ("error", "told"),
    [
        (CertificateStoreError("SEC_ERROR_TEST"), {"error": "CertificateStoreError: SEC_ERROR_TEST"}),
        (KeyCancelledError("SEC_ERROR_TEST"), {"cancelled": "SEC_ERROR_TEST"}),
    ],
)
def test_a_key_that_fails_says_why(
    use_store: UseStore, tmp_path: Path, error: CertificateStoreError, told: dict[str, str]
) -> None:
    """Though it is GnuTLS that asks it, and the process goes on."""
    store = use_store(FakeStore(certificate(), signature=error))
    opened = open_stored(gnutls(), "", certificate().encoded(), "", 0)
    with pytest.raises(type(error), match="SEC_ERROR_TEST"):
        CmsSignature(gnutls(), opened, datum(COVERED))
    (file := tmp_path / "file").write_bytes(COVERED)
    asked = worker.Worker(Gnutls())
    found = {"store": "", "certificate": certificate().encoded().hex(), "password": "", "window": 1234}
    assert "certificates" in asked.answer({"action": "open-found", **found})
    assert store.window == 1234
    assert asked.answer({"action": "sign", "path": str(file), "start": 2, "end": 4}) == told


def test_a_signature_of_another_key_is_seen(use_store: UseStore) -> None:
    """A signature that is not that of the certificate is not taken for good."""
    use_store(FakeStore(certificate(), signature=b"\x01" * CURVE * 2))
    opened = open_stored(gnutls(), "", certificate().encoded(), "", 0)
    signature = CmsSignature(gnutls(), opened, datum(COVERED))
    assert not is_good(gnutls(), signature.encoded, opened.chain[0], datum(COVERED))


def test_a_key_of_another_kind_is_listed_with_why(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeProcess:
        def __enter__(self) -> "FakeProcess":
            return self

        def __exit__(self, *_error: object) -> None:
            return

        def ask(self, _request: dict[str, object], _wait: float) -> dict[str, object]:
            certificates = [(certificate("ed25519").encoded().hex(), False), (b"unreadable".hex(), True)]
            return {"certificates": certificates, "locked": False}

    monkeypatch.setattr(signer, "certificate_stores", lambda: ["a store"])
    monkeypatch.setattr(signer, "SigningProcess", FakeProcess)
    [found] = find_certificates()
    assert isinstance(found.certificate, Certificate)
    assert isinstance(found.problem, UnknownKeyError)


def test_no_test_sees_the_certificates_of_the_user() -> None:
    assert find_certificates() == []
